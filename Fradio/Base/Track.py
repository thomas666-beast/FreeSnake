"""
FCP API in Python created by James Axl 2018 (cleaned-up version).

For FCP documentation, see https://wiki.freenetproject.org/FCPv2

Track: uploads the audio files of one radio, one after the other.

Two passes are used, like before:
  1. generate_chks()  - compute the CHK of every file (nothing is sent to the network)
  2. upload()         - insert every file

Both passes block until the node is done (job.wait()), so the caller does not
need to chain callbacks. Run them from a worker thread if the GUI must stay free.
"""

import threading
from dataclasses import dataclass
from typing import Callable, List, Optional

from .Logger import LOGGER

# ad hoc - my node sometimes dies at 500 simultaneous uploads.
# This is half the space in the estimated size of the manifest.
DEFAULT_MAX_NUMBER_TRACK_FILES = 512


class TrackError(Exception):
    """A file could not be generated / uploaded."""

    def __init__(self, name, code=None, description=None, extra=None):
        self.name, self.code, self.description, self.extra = name, code, description, extra
        super().__init__('{0}: code={1} {2} {3}'.format(name, code, description or '', extra or '').strip())


@dataclass
class TrackFile:
    name: str
    size: int
    path: str
    metadata_content_type: str
    chk: Optional[str] = None
    uploaded: bool = False

    @classmethod
    def from_dict(cls, data):
        return cls(name=data['name'], size=data['size'], path=data['path'],
                   metadata_content_type=data['metadata_content_type'],
                   chk=data.get('chk'))


class Track(object):
    def __init__(self, files_to_upload, node_request,
                 max_files=DEFAULT_MAX_NUMBER_TRACK_FILES,
                 largest_first=True,
                 stop_on_error=True,
                 timeout=None,
                 on_event: Optional[Callable] = None):
        """
        files_to_upload : list of dicts (name, size, path, metadata_content_type) or TrackFile
        node_request    : node.node_request of a connected Fcp Node
        on_event        : on_event(track_file, event, payload) for URIGenerated,
                          SimpleProgress, PutSuccessful, PutFailed ...
        """
        files = [f if isinstance(f, TrackFile) else TrackFile.from_dict(f) for f in files_to_upload]
        if len(files) > max_files:
            raise ValueError('{0} files given, the maximum is {1}'.format(len(files), max_files))

        self.files: List[TrackFile] = sorted(files, key=lambda f: f.size, reverse=largest_first)
        self.failed: List[TrackError] = []
        self.node_request = node_request
        self.stop_on_error = stop_on_error
        self.timeout = timeout
        self.on_event = on_event
        self._stop = threading.Event()

    def __len__(self):
        return len(self.files)

    # ---- control ----------------------------------------------------------
    def stop(self):
        """Ask the running pass to stop after the current file."""
        self._stop.set()

    # ---- passes -----------------------------------------------------------
    def generate_chks(self):
        """Pass 1: compute the CHK of every file. Returns the files that got one."""
        LOGGER.info('GENERATE CHK FOR %d FILES', len(self.files))
        return self._run(get_chk_only=True)

    def upload(self):
        """Pass 2: insert every file. Returns the files that were uploaded."""
        LOGGER.info('UPLOAD %d FILES', len(self.files))
        done = self._run(get_chk_only=False)
        for track_file in done:
            track_file.uploaded = True
        return done

    # ---- internals --------------------------------------------------------
    def _run(self, get_chk_only):
        self._stop.clear()
        done = []
        for track_file in self.files:
            if self._stop.is_set():
                LOGGER.info('TRACK STOPPED')
                break
            try:
                track_file.chk = self._put(track_file, get_chk_only)
                done.append(track_file)
            except TrackError as error:
                LOGGER.error('%s', error)
                self.failed.append(error)
                if self.stop_on_error:
                    raise
        return done

    def _put(self, track_file, get_chk_only):
        def callback(event, payload):
            self._emit(track_file, event, payload)

        job = self.node_request.put_file(uri='CHK@',
                                         global_queue=True,
                                         file_path=track_file.path,
                                         get_chk_only=get_chk_only,
                                         callback=callback)
        result = job.wait(self.timeout)

        if not isinstance(result, dict) or result.get('header') != 'PutSuccessful':
            result = result if isinstance(result, dict) else {}
            raise TrackError(track_file.name, result.get('Code'),
                             result.get('CodeDescription'), result.get('ExtraDescription'))
        return result['URI']

    def _emit(self, track_file, event, payload):
        if event == 'SimpleProgress':
            progress = int(payload['Succeeded']) / int(payload['Required']) * 100.0
            LOGGER.info('FILE: %s PROGRESS: %.2f%%', track_file.name, progress)
        elif event == 'URIGenerated':
            LOGGER.info('URL: %s IS GENERATED FOR FILE: %s', payload['URI'], track_file.name)
        elif event == 'PutSuccessful':
            LOGGER.info('FILE: %s DONE WITH URL: %s', track_file.name, payload['URI'])

        if self.on_event:
            self.on_event(track_file, event, payload)
