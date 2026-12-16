"""
FCP API in Python created by James Axl 2018 (cleaned-up version).

For FCP documentation, see https://wiki.freenetproject.org/FCPv2

Radio: publish a folder of audio files as a radio in Freenet.

    radio = Radio()
    radio.insert('my_radio', '/path/to/ogg/files')      # blocks until uploaded
    radio.update('my_radio', '/path/to/ogg/files')      # new version
    radio.get_radio(pub, '/path/to/save', 'list.txt')   # get the list of CHKs

All methods block until the node has finished; call them from a worker thread
when a GUI must stay responsive.
"""

import os
import re
import shutil
import tempfile
from pathlib import Path

from .Core import Core
from .DataBase import RadioModel, TrackModel, init_db_con
from .Logger import LOGGER
from .Track import Track

SUPPORTED_AUDIO_FORMAT = ('audio/ogg', 'audio/mpeg')
VALID_NAME = re.compile(r'^[A-Za-z0-9._-]+$')


class RadioError(Exception):
    pass


def _mime(path):
    try:
        import magic
    except ModuleNotFoundError:
        raise ModuleNotFoundError('magic module is required')
    return magic.from_file(str(path), mime=True)


class Radio(object):
    def __init__(self, core=None, connect=True):
        self.core = core or Core()
        if connect and not self.core.is_connected:
            self.core.connect_to_node()

        self.db_con = init_db_con()
        self.radio_model = RadioModel(self.db_con)
        self.track_model = TrackModel(self.db_con)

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
    def insert(self, name, path_dir, description=''):
        """Upload a new radio, or resume an interrupted upload. Returns the radio URI,
        or None when the radio is already uploaded."""
        self._check_name(name)
        existing = self.radio_model.check_if_radio_exist(name)

        if existing and existing['is_uploaded']:
            LOGGER.info('RADIO %s ALREADY IS UPLOADED', name)
            return None

        self._scan_audio(path_dir)                  # fail early, before touching the node

        if existing:
            LOGGER.info('RESUME THE UPLOAD OF RADIO %s', name)
            identifier, pub, prv, version = (existing['identifier'], existing['pub'],
                                             existing['prv'], existing['version'])
        else:
            identifier = self.core.get_a_uuid()
            pub, prv = self.node_request.generate_keys(name=name)
            version = 0
            self.radio_model.insert(identifier, name, path_dir, prv, pub, version, description)

        return self._publish(identifier, name, path_dir, prv, version, update=False)

    def update(self, name, path_dir, description=None):
        """Upload a new version of an uploaded radio. Returns the radio URI."""
        radio = self.radio_model.check_if_radio_uploaded(name)
        if not radio:
            LOGGER.info('RADIO %s DOES NOT EXIST.', name)
            return None

        self._scan_audio(path_dir)
        version = radio['version'] + 1
        self.radio_model.update(path_dir, radio['prv'], radio['pub'], version, name, description)
        return self._publish(radio['identifier'], name, path_dir, radio['prv'], version, update=True)

    def get_radio(self, pub, path_dir, file_name, version=None, wait=True):
        """Download the radio list (the text file with the CHKs).

        The list is inserted as '<key>-<version>', so give version=N when `pub`
        has no version suffix. Returns the job (finished when wait=True).
        """
        if not Path(path_dir).is_dir():
            raise FileNotFoundError('{0} does not exist'.format(path_dir))
        target = Path(path_dir) / file_name
        if target.exists() and target.stat().st_size:
            raise FileExistsError('{0} already exists and is not empty'.format(target))

        uri = pub if version is None else '{0}-{1}'.format(pub, version)
        stream = open(str(target), 'ab')
        try:
            job = self.node_request.get_stream(uri=uri, global_queue=True, stream=stream)
            if wait:
                result = job.wait()
                if isinstance(result, dict):         # GetFailed / ProtocolError
                    raise RadioError('{0}: {1}'.format(result.get('header'), result.get('CodeDescription')))
            return job
        except BaseException:
            stream.close()
            if target.exists() and not target.stat().st_size:
                target.unlink()
            raise

    def delete(self, name):
        return self.radio_model.delete(name)

    def select_radio(self, name):
        return self.radio_model.check_if_radio_exist(name)

    def select_all(self, page=1):
        return self.radio_model.select_all(page)

    # ---- internals --------------------------------------------------------
    @staticmethod
    def _check_name(name):
        if not name or not VALID_NAME.match(name):
            raise ValueError('radio name may only contain letters, digits, ".", "_" and "-"')

    @staticmethod
    def _scan_audio(path_dir):
        """Return the audio files of path_dir; sub-folders and other formats are errors."""
        path = Path(path_dir)
        if not path.is_dir():
            raise FileNotFoundError('{0} does not exist'.format(path_dir))

        files = sorted(path.glob('*'))
        if not files:
            raise RadioError('{0} is empty'.format(path_dir))
        for _file in files:
            if _file.is_dir():
                raise RadioError('{0} is a sub-folder'.format(_file))
            if _mime(_file) not in SUPPORTED_AUDIO_FORMAT:
                raise RadioError('{0} is not a supported audio file ({1})'.format(
                    _file, ', '.join(SUPPORTED_AUDIO_FORMAT)))
        return files

    @staticmethod
    def _list_files(directory):
        files = []
        for _file in sorted(Path(directory).glob('*')):
            files.append({'name': _file.name,
                          'size': os.stat(str(_file)).st_size,
                          'path': _file.as_posix(),
                          'metadata_content_type': _mime(_file)})
        return files

    def _publish(self, identifier, name, path_dir, prv, version, update):
        # work on a copy: the node reads the files while they could change on disk
        temp_path = Path(tempfile.gettempdir()) / identifier
        temp_path.mkdir(parents=True, exist_ok=True)
        try:
            for _file in Path(path_dir).glob('*'):
                shutil.copy(str(_file), str(temp_path))

            track = Track(self._list_files(temp_path), self.node_request)

            # pass 1: CHK of every file, written to the radio list
            LOGGER.info('RADIO %s: GENERATE CHKs', name)
            track.generate_chks()
            list_file = temp_path / '{0}.txt'.format(name)
            list_file.write_text(''.join('{0}\n'.format(f.chk)
                                         for f in sorted(track.files, key=lambda f: f.name)),
                                 encoding='utf-8')

            # pass 2: upload the files
            track.on_event = self._track_event(identifier)
            track.upload()

            # last: the list itself, under the radio key
            uri = self._upload_list(identifier, name, prv, version, list_file)

            self.radio_model.update_upload(identifier)
            if update:
                removed = self.track_model.delete_missing(identifier, [f.chk for f in track.files])
                LOGGER.info('SYNC DIR AND DATABASE: %d OLD TRACKS REMOVED', removed)
            LOGGER.info('RADIO: %s IS UPLOADED WITH URI: %s', name, uri)
            return uri
        finally:
            shutil.rmtree(str(temp_path), ignore_errors=True)

    def _track_event(self, identifier):
        def on_event(track_file, event, payload):
            if event == 'URIGenerated':
                if not self.track_model.check_if_chk_exist(payload['URI'], identifier):
                    self.track_model.insert(track_file.name, track_file.metadata_content_type,
                                            track_file.size, payload['URI'], identifier)
            elif event == 'PutSuccessful':
                self.track_model.update_upload(payload['URI'], identifier)
        return on_event

    def _upload_list(self, identifier, name, prv, version, list_file):
        def callback(event, result):
            if event == 'URIGenerated':
                LOGGER.info('URL: %s IS GENERATED FOR RADIO: %s', result['URI'], name)
            elif event == 'SimpleProgress':
                LOGGER.info('RADIO: %s PROGRESS: %.2f%%', name,
                            int(result['Succeeded']) / int(result['Required']) * 100.0)

        job = self.node_request.put_file(uri='{0}-{1}'.format(prv, version),
                                         identifier=identifier,
                                         global_queue=True,
                                         file_path=list_file.as_posix(),
                                         callback=callback)
        result = job.wait()
        if not isinstance(result, dict) or result.get('header') != 'PutSuccessful':
            result = result if isinstance(result, dict) else {}
            raise RadioError('radio list upload failed: code={0} {1} {2}'.format(
                result.get('Code'), result.get('CodeDescription'), result.get('ExtraDescription', '')))
        return result['URI']
