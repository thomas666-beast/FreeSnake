# -*- coding: utf-8 -*-

"""
FCP API in Python created by James Axl 2018 (cleaned-up version).

For FCP documentation, see https://wiki.freenetproject.org/FCPv2

Separate: the files that do not fit in the manifest. They are inserted one after
the other as CHK and linked from the site.

  1. generate_chks(on_chk)  - CHK of every file; on_chk(file) is called after each one
  2. upload()               - insert every file
"""

import threading
from typing import Callable, List, Optional

from .Links import SiteError, SiteFile
from .Logger import LOGGER

# ad hoc - my node sometimes dies at 500 simultaneous uploads.
# This is half the space in the estimated size of the manifest.
DEFAULT_MAX_NUMBER_SEPARATE_FILES = 512


class Separate(object):
    def __init__(self, files, node_request,
                 max_files=DEFAULT_MAX_NUMBER_SEPARATE_FILES,
                 stop_on_error=True,
                 timeout=None,
                 on_event: Optional[Callable] = None):
        files = list(files)
        if len(files) > max_files:
            raise ValueError('{0} separate files, the maximum is {1}'.format(len(files), max_files))

        self.files: List[SiteFile] = files        # processed in this order
        self.failed: List[SiteError] = []
        self.node_request = node_request
        self.stop_on_error = stop_on_error
        self.timeout = timeout
        self.on_event = on_event
        self._stop = threading.Event()

    def __len__(self):
        return len(self.files)

    def stop(self):
        """Ask the running pass to stop after the current file."""
        self._stop.set()

    def generate_chks(self, on_chk: Optional[Callable] = None):
        LOGGER.info('GENERATE CHK FOR %d FILES', len(self.files))
        return self._run(True, on_chk)

    def upload(self):
        LOGGER.info('UPLOAD %d FILES', len(self.files))
        done = self._run(False, None)
        for _file in done:
            _file.uploaded = True
        return done

    # ---- internals --------------------------------------------------------
    def _run(self, get_chk_only, after_each):
        self._stop.clear()
        done = []
        for _file in self.files:
            if self._stop.is_set():
                LOGGER.info('SEPARATE STOPPED')
                break
            try:
                _file.chk = self._put(_file, get_chk_only)
                done.append(_file)
            except SiteError as error:
                LOGGER.error('%s', error)
                self.failed.append(error)
                if self.stop_on_error:
                    raise
                continue
            if after_each:
                after_each(_file)
        return done

    def _put(self, site_file, get_chk_only):
        def callback(event, payload):
            self._emit(site_file, event, payload)

        job = self.node_request.put_file(uri='CHK@',
                                         global_queue=True,
                                         file_path=site_file.path,
                                         get_chk_only=get_chk_only,
                                         callback=callback)
        result = job.wait(self.timeout)

        if not isinstance(result, dict) or result.get('header') != 'PutSuccessful':
            result = result if isinstance(result, dict) else {}
            raise SiteError('{0}: code={1} {2} {3}'.format(site_file.name, result.get('Code'),
                                                            result.get('CodeDescription'),
                                                            result.get('ExtraDescription', '')).strip())
        return result['URI']

    def _emit(self, site_file, event, payload):
        if event == 'SimpleProgress':
            LOGGER.info('FILE: %s PROGRESS: %.2f%%', site_file.name,
                        int(payload['Succeeded']) / int(payload['Required']) * 100.0)
        elif event == 'URIGenerated':
            LOGGER.info('URL: %s IS GENERATED FOR FILE: %s', payload['URI'], site_file.name)
        elif event == 'PutSuccessful':
            LOGGER.info('FILE: %s DONE WITH URL: %s', site_file.name, payload['URI'])

        if self.on_event:
            self.on_event(site_file, event, payload)
