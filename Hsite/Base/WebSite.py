# -*- coding: utf-8 -*-

"""
FCP API in Python created by James Axl 2018 (cleaned-up version).

For FCP documentation, see https://wiki.freenetproject.org/FCPv2

WebSite: publish a folder as a freesite.

    site = WebSite()
    site.insert('my_site', '/path/to/site', 'index.html')   # blocks until uploaded
    site.update('my_site', '/path/to/site', 'index.html')   # new version

How it works: small files go into one manifest (the site itself). Bigger files are
inserted on their own as CHK, and the links to them in the html / css are replaced
by the CHK. All methods block until the node has finished; call them from a worker
thread when a GUI must stay responsive.
"""

import os
import re
import shutil
import tempfile
from pathlib import Path

from .Core import Core
from .DataBase import ManifestModel, SeparateModel, WebsiteModel, init_db_con
from .Links import SiteError, SiteFile, order_for_chk, rewrite_links
from .Logger import LOGGER
from .Manifest import Manifest
from .Separate import Separate

VALID_NAME = re.compile(r'^[A-Za-z0-9._-]+$')


# libmagic often calls a stylesheet "text/plain"; a browser then ignores it. For these web files the
# extension decides (fproxy checks that the content fits the type it is given).
WEB_TYPES = {'.html': 'text/html', '.htm': 'text/html', '.css': 'text/css',
             '.txt': 'text/plain', '.m3u': 'audio/x-mpegurl'}


def _mime(path):
    web_type = WEB_TYPES.get(Path(path).suffix.lower())
    if web_type:
        return web_type
    try:
        import magic
    except ModuleNotFoundError:
        raise ModuleNotFoundError('magic module is required')
    return magic.from_file(str(path), mime=True)


class WebSite(object):
    def __init__(self, core=None, connect=True, manifest_max_size=None):
        self.core = core or Core()
        if connect and not self.core.is_connected:
            self.core.connect_to_node()

        self.db_con = init_db_con()
        self.website_model = WebsiteModel(self.db_con)
        self.manifest_model = ManifestModel(self.db_con)
        self.separate_model = SeparateModel(self.db_con)
        self.manifest_max_size = manifest_max_size      # None: default of Manifest.py

    @property
    def node_request(self):
        return self.core.node.node_request

    def close(self):
        if self.core.is_connected:
            self.core.disconnect_from_node()
        self.db_con.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    # ---- public API -------------------------------------------------------
    def insert(self, name_of_site, path_dir, default_index, description=''):
        """Upload a new site, or resume an interrupted upload. Returns the site URI,
        or None when the site is already uploaded."""
        self._check_name(name_of_site)
        existing = self.website_model.check_if_website_exist(name_of_site)

        if existing and existing['is_uploaded']:
            LOGGER.info('WEBSITE %s ALREADY IS UPLOADED', name_of_site)
            return None

        self._scan(path_dir, default_index)             # fail early, before touching the node

        if existing:
            LOGGER.info('RESUME THE UPLOAD OF WEBSITE %s', name_of_site)
            identifier, prv, pub, version = (existing['identifier'], existing['prv'],
                                             existing['pub'], existing['version'])
        else:
            identifier = self.core.get_a_uuid()
            pub, prv = self.node_request.generate_keys(name=name_of_site)
            version = 0
            self.website_model.insert(identifier, name_of_site, default_index, path_dir,
                                      prv, pub, version, description)

        return self._publish(identifier, path_dir, default_index, prv, pub, version, update=False)

    def update(self, name_of_site, path_dir, default_index, description=None):
        """Upload a new version of an uploaded site. Returns the site URI."""
        site = self.website_model.check_if_website_uploaded(name_of_site)
        if not site:
            LOGGER.info('WEBSITE %s DOES NOT EXIST.', name_of_site)
            return None

        self._scan(path_dir, default_index)
        version = site['version'] + 1
        self.website_model.update(path_dir, site['prv'], site['pub'], version,
                                  default_index, name_of_site, description)
        return self._publish(site['identifier'], path_dir, default_index,
                             site['prv'], site['pub'], version, update=True)

    def delete(self, name_of_site):
        return self.website_model.delete(name_of_site)

    def select_website(self, name_of_site):
        return self.website_model.check_if_website_exist(name_of_site)

    def select_all(self, page=1):
        return self.website_model.select_all(page)

    # ---- checks and file list --------------------------------------------
    @staticmethod
    def _check_name(name):
        if not name or not VALID_NAME.match(name):
            raise ValueError('site name may only contain letters, digits, ".", "_" and "-"')

    @staticmethod
    def _scan(path_dir, default_index):
        path = Path(path_dir)
        if not path.is_dir():
            raise FileNotFoundError('{0} does not exist'.format(path_dir))
        if not (path / default_index).is_file():
            raise FileNotFoundError('{0} is not found in {1}'.format(default_index, path_dir))
        for _file in path.glob('*'):
            if _file.is_dir():
                raise SiteError('{0} is a sub-folder'.format(_file))

    @staticmethod
    def sort_files_by_size(directory):
        files = [SiteFile(name=_file.name,
                          size=os.stat(str(_file)).st_size,
                          path=_file.as_posix(),
                          metadata_content_type=_mime(_file))
                 for _file in Path(directory).glob('*')]
        return sorted(files, key=lambda f: f.size)

    # ---- the upload -------------------------------------------------------
    def _publish(self, identifier, path_dir, default_index, prv, pub, version, update):
        # work on a copy: the links in the html are rewritten in place
        temp_path = Path(tempfile.gettempdir()) / identifier
        temp_path.mkdir(parents=True, exist_ok=True)
        try:
            for _file in Path(path_dir).glob('*'):
                shutil.copy(str(_file), str(temp_path))

            options = {'max_size': self.manifest_max_size} if self.manifest_max_size else {}
            manifest = Manifest(self.sort_files_by_size(temp_path), default_index, version, **options)
            separate = Separate(manifest.build(), self.node_request)

            # 1. CHK of the separate files; links to them are rewritten as we go
            separate.files = order_for_chk(separate.files)
            separate.generate_chks(on_chk=lambda f: self._rewrite_links(f, manifest, separate))

            # 2. the separate files themselves
            separate.on_event = self._separate_event(identifier)
            separate.upload()

            # 3. the manifest (the site)
            self._save_manifest_rows(identifier, prv, pub, manifest)
            uri = manifest.upload(self.node_request, prv, identifier, temp_path.as_posix(),
                                  callback=self._manifest_callback(manifest.version))
            self.manifest_model.update_upload(identifier)
            self.website_model.update_upload(identifier)

            if update:
                self._sync_db_with_dir(identifier, manifest, separate)

            LOGGER.info('WEBSITE IS UPLOADED WITH URI: %s', uri)
            return uri
        finally:
            shutil.rmtree(str(temp_path), ignore_errors=True)

    @staticmethod
    def _rewrite_links(uploaded, manifest, separate):
        """`uploaded` got its CHK: point every link to it at that CHK."""
        targets = list(manifest.files) + [f for f in separate.files if f is not uploaded and f.is_linking]
        changed = 0
        for target in targets:
            if target.is_linking:
                changed += rewrite_links(target.path, uploaded.name, uploaded.chk)
        if changed:
            LOGGER.info('%d LINKS TO %s REPLACED BY %s', changed, uploaded.name, uploaded.chk)

    def _save_manifest_rows(self, identifier, prv, pub, manifest):
        for _file in manifest.files:
            if self.manifest_model.check_if_manifest_exist(_file.name, identifier):
                self.manifest_model.update(identifier, _file.name, manifest.version, _file.size,
                                           _file.metadata_content_type)
            else:
                self.manifest_model.insert(_file.name, _file.metadata_content_type, _file.size,
                                           prv, pub, identifier, manifest.version)

    def _separate_event(self, identifier):
        def on_event(site_file, event, payload):
            if event == 'URIGenerated':
                if not self.separate_model.check_if_chk_exist(payload['URI'], identifier):
                    self.separate_model.insert(site_file.name, site_file.metadata_content_type,
                                               site_file.size, payload['URI'], identifier)
            elif event == 'PutSuccessful':
                self.separate_model.update_upload(payload['URI'], identifier)
        return on_event

    @staticmethod
    def _manifest_callback(version):
        def callback(event, result):
            if event == 'URIGenerated':
                LOGGER.info('URL: %s IS GENERATED FOR WEBSITE VERSION %s', result['URI'], version)
            elif event == 'SimpleProgress':
                LOGGER.info('WEBSITE PROGRESS: %.2f%%',
                            int(result['Succeeded']) / int(result['Required']) * 100.0)
        return callback

    def _sync_db_with_dir(self, identifier, manifest, separate):
        LOGGER.info('SYNC DIR AND DATABASE')
        self.manifest_model.delete_missing(identifier, [f.name for f in manifest.files])
        self.separate_model.delete_missing(identifier, [f.chk for f in separate.files])
