"""
FCP API in Python created by James Axl 2018 (cleaned-up version).

For FCP documentation, see https://wiki.freenetproject.org/FCPv2

Tube: publish videos in Freenet and read the videos of other people.

    tube = Tube()
    tube.insert('my_video', '/path/video.mp4', 'Some description', title='My video')
    tube.update('my_video', description='A better description')       # new version
    index = tube.fetch_index('SSK@.../my_video', version=0)            # title, date, CHKs
    tube.add_to_library('SSK@.../my_video-0')                          # keep it in the library

What is inserted for one video:
    1. the video file                 -> CHK@.../my_video.mp4
    2. the description (utf-8 text)   -> CHK@.../description.txt
    3. the index (JSON, see Index.py) -> SSK@.../my_video-<version>   (links 1 and 2, title, date)

All methods block until the node has finished; call them from a worker thread when a GUI
must stay responsive.
"""

import re
from pathlib import Path

from .Core import Core
from .DataBase import LibraryModel, VideoModel, init_db_con
from .Index import (MAX_DESCRIPTION_SIZE, MAX_INDEX_SIZE, FileRef, TubeError, VideoIndex,
                    normalise_uri, now_iso)
from .Logger import LOGGER

VALID_NAME = re.compile(r'^[A-Za-z0-9._-]+$')


def _mime(path):
    try:
        import magic
    except ModuleNotFoundError:
        raise ModuleNotFoundError('magic module is required')
    return magic.from_file(str(path), mime=True)


class _Progress(object):
    """Logs a job's progress only when the whole percent changes."""

    def __init__(self, label):
        self.label, self.last = label, -1

    def __call__(self, event, payload):
        if event == 'SimpleProgress':
            percent = int(int(payload['Succeeded']) / max(int(payload['Required']), 1) * 100)
            if percent != self.last:
                self.last = percent
                LOGGER.info('%s: %d%%', self.label, percent)


class Tube(object):
    def __init__(self, core=None, connect=True):
        self.core = core or Core()
        if connect and not self.core.is_connected:
            self.core.connect_to_node()

        self.db_con = init_db_con()
        self.video_model = VideoModel(self.db_con)
        self.library_model = LibraryModel(self.db_con)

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

    # ---- publish ----------------------------------------------------------
    def insert(self, name, video_path, description='', title=None):
        """Publish a new video, or resume an interrupted upload.
        Returns the URI of the index, or None when the video is already uploaded."""
        self._check_name(name)
        existing = self.video_model.check_if_video_exist(name)
        if existing and existing['is_uploaded']:
            LOGGER.info('VIDEO %s ALREADY IS UPLOADED', name)
            return None

        path, size, mime = self._inspect(video_path)
        title = (title or name).strip()

        if existing:
            LOGGER.info('RESUME THE UPLOAD OF VIDEO %s', name)
            identifier, version = existing['identifier'], existing['version']
            prv, pub = existing['prv'], existing['pub']
            same_file = (existing['video_chk'] and existing['path'] == str(path)
                         and existing['size'] == size)
            video_chk = existing['video_chk'] if same_file else None   # already in Freenet
            self.video_model.update_content(identifier, title, path, size, mime, description)
        else:
            identifier = self.core.get_a_uuid()
            pub, prv = self.node_request.generate_keys(name=name)
            version, video_chk = 0, None
            self.video_model.insert(identifier, name, title, path, size, mime, description,
                                    prv, pub, version)

        return self._publish(identifier, prv, version, title, path, size, mime, description, video_chk)

    def update(self, name, video_path=None, description=None, title=None):
        """Publish a new version. Without video_path the video that is already in Freenet is
        reused (nothing is uploaded again). Returns the URI of the new index."""
        row = self.video_model.check_if_video_uploaded(name)
        if not row:
            LOGGER.info('VIDEO %s DOES NOT EXIST.', name)
            return None

        if video_path is None:
            path, size, mime, video_chk = Path(row['path']), row['size'], row['mime'], row['video_chk']
        else:
            path, size, mime = self._inspect(video_path)
            video_chk = None
        title = (title or row['title']).strip()
        description = row['description'] if description is None else description
        version = row['version'] + 1

        self.video_model.update_content(row['identifier'], title, path, size, mime, description, version)
        return self._publish(row['identifier'], row['prv'], version, title, path, size, mime,
                             description, video_chk)

    def delete(self, name):
        """Remove the local entry (and its keys). The data in Freenet stays there."""
        return self.video_model.delete(name)

    def select_video(self, name):
        return self.video_model.check_if_video_exist(name)

    def select_all(self, page=1, query=''):
        """One page of your videos, optionally only those that match `query` (see VideoModel)."""
        return self.video_model.select_all(page, query)

    # ---- read -------------------------------------------------------------
    def fetch_index(self, uri, version=None, timeout=None):
        """Download the index of a video: title, date and the CHKs of video and description."""
        full_uri = self.full_uri(uri, version)
        data = self._fetch(full_uri, MAX_INDEX_SIZE, timeout)
        return VideoIndex.from_json(data.decode('utf-8', 'replace'))

    def fetch_description(self, index, timeout=None):
        limit = min(max(index.description.size, 1), MAX_DESCRIPTION_SIZE)
        return self._fetch(index.description.uri, limit, timeout).decode('utf-8', 'replace')

    def add_to_library(self, uri, version=None, timeout=None):
        """Fetch index and description of somebody's video and keep them locally."""
        full_uri = self.full_uri(uri, version)
        index = self.fetch_index(full_uri, timeout=timeout)
        self.library_model.upsert(full_uri, index, self.fetch_description(index, timeout))
        LOGGER.info('VIDEO "%s" ADDED TO THE LIBRARY', index.title)
        return index

    def remove_from_library(self, uri):
        return self.library_model.delete(uri)

    @staticmethod
    def full_uri(uri, version=None):
        uri = normalise_uri(uri)
        return uri if version is None else '{0}-{1}'.format(uri, int(version))

    # ---- internals --------------------------------------------------------
    @staticmethod
    def _check_name(name):
        if not name or not VALID_NAME.match(name):
            raise ValueError('video name may only contain letters, digits, ".", "_" and "-"')

    @staticmethod
    def _inspect(video_path):
        path = Path(video_path)
        if not path.is_file():
            raise FileNotFoundError('{0} does not exist'.format(video_path))
        mime = _mime(path)
        if not mime.startswith('video/'):
            raise TubeError('{0} is not a video file ({1})'.format(path.name, mime))
        return path, path.stat().st_size, mime

    def _publish(self, identifier, prv, version, title, path, size, mime, description, video_chk):
        if video_chk is None:                                    # 1. the video
            video_chk = self._put_file(path, 'VIDEO ' + path.name)
            self.video_model.set_video_chk(identifier, video_chk)

        text = description.encode('utf-8')                       # 2. the description
        description_chk = self._put_data('CHK@', text, 'description.txt', 'text/plain; charset=utf-8',
                                         'DESCRIPTION')

        index = VideoIndex(title, now_iso(), FileRef(video_chk, size, mime),   # 3. the index
                           FileRef(description_chk, len(text), 'text/plain'))
        uri = self._put_data('{0}-{1}'.format(prv, version), index.to_json().encode('utf-8'), None,
                             'application/json', 'INDEX')

        self.video_model.update_upload(identifier, video_chk, description_chk, index.date)
        LOGGER.info('VIDEO "%s" IS UPLOADED WITH URI: %s', title, uri)
        return uri

    def _put_file(self, path, label):
        job = self.node_request.put_file(uri='CHK@', global_queue=True, file_path=path.as_posix(),
                                         callback=_Progress(label))
        return self._put_result(job.wait(), label)

    def _put_data(self, uri, data, target_filename, content_type, label):
        options = {'target_filename': target_filename} if target_filename else {}
        job = self.node_request.put_data(uri=uri, data=data, metadata_content_type=content_type,
                                         global_queue=True, callback=_Progress(label), **options)
        return self._put_result(job.wait(), label)

    @staticmethod
    def _put_result(result, label):
        if not isinstance(result, dict) or result.get('header') != 'PutSuccessful':
            result = result if isinstance(result, dict) else {}
            raise TubeError('{0} upload failed: code={1} {2} {3}'.format(
                label, result.get('Code'), result.get('CodeDescription'),
                result.get('ExtraDescription', '')).strip())
        return result['URI']

    def _fetch(self, uri, max_size, timeout):
        job = self.node_request.get_data(uri=uri, max_size=max_size, global_queue=True)
        result = job.wait(timeout)
        if isinstance(result, dict):                             # GetFailed / ProtocolError
            raise TubeError('could not fetch {0}: {1} {2}'.format(
                uri, result.get('CodeDescription') or result.get('header'),
                result.get('ExtraDescription', '')).strip())
        return bytes(result[0])
