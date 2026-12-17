"""
Shared helpers of the Hyphae Tube GUI: worker thread, log handler, settings, formatting.
"""

import configparser
import logging
import queue
import sqlite3
import threading
import traceback
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

from Htube.Base.Core import CONFIG_DIR
from Htube.Base.DataBase import register_functions
from Htube.Base.Logger import LOGGER

GUI_CONFIG_FILE = '{0}/gui.conf'.format(CONFIG_DIR)


def human_size(num_bytes):
    if num_bytes is None:
        return '?'
    size = float(num_bytes)
    for unit in ('B', 'KB', 'MB', 'GB', 'TB'):
        if size < 1000 or unit == 'TB':
            return '{0:.0f} B'.format(size) if unit == 'B' else '{0:.1f} {1}'.format(size, unit)
        size /= 1000


def human_time(seconds):
    if seconds is None:
        return '--:--'
    seconds = int(max(seconds, 0))
    hours, rest = divmod(seconds, 3600)
    minutes, secs = divmod(rest, 60)
    return '{0}:{1:02d}:{2:02d}'.format(hours, minutes, secs) if hours else '{0}:{1:02d}'.format(minutes, secs)


def human_date(iso):
    """'2026-12-15T17:11:00+00:00' -> '2026-12-15 18:11' in the local time zone."""
    if not iso:
        return '-'
    try:
        return datetime.fromisoformat(iso).astimezone().strftime('%Y-%m-%d %H:%M')
    except ValueError:
        return str(iso)


class GuiSettings(object):
    """Settings of the GUI only (the node connection stays in Core's config)."""

    DEFAULTS = {'fproxy_host': '127.0.0.1', 'fproxy_port': '8888',
                'network_timeout': '300',           # seconds mpv waits for fproxy / Freenet
                'embed_video': 'yes',               # video inside the window (needs X11 / XWayland)
                'video_output': 'x11',              # mpv --vo: 'x11' works everywhere; 'gpu,x11' needs a working GL/DRI3
                'hwdec': 'no',                      # hardware decoding: no | auto-safe | vaapi ...
                'volume': '80',
                # the Website tab
                'channel_title': 'My videos', 'channel_tagline': '',
                'channel_folder': str(Path.home() / 'FreeTubeSite'),
                'channel_accent': '#2b6cb0', 'channel_per_page': '50', 'channel_playlists': 'ogg', 'channel_video_tag': 'none',
                'channel_css': '', 'channel_name': 'my_videos', 'channel_uri': ''}

    def __init__(self, path=GUI_CONFIG_FILE):
        self.path = path
        self._parser = configparser.ConfigParser()
        self._parser.read(path)
        if not self._parser.has_section('gui'):
            self._parser.add_section('gui')

    def get(self, key):
        return self._parser.get('gui', key, fallback=self.DEFAULTS[key])

    def set(self, key, value):
        self._parser.set('gui', key, str(value))

    def save(self):
        Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        with open(self.path, 'w') as handle:
            self._parser.write(handle)

    @property
    def fproxy_host(self):
        return self.get('fproxy_host')

    @property
    def fproxy_port(self):
        return int(self.get('fproxy_port'))

    @property
    def network_timeout(self):
        return int(self.get('network_timeout'))

    @property
    def embed_video(self):
        return self.get('embed_video') == 'yes'

    @property
    def video_output(self):
        return self.get('video_output').strip()

    @property
    def hwdec(self):
        return self.get('hwdec').strip()

    @property
    def volume(self):
        return int(self.get('volume'))

    def fproxy_url(self, uri, max_size=None, mime=None, force=None):
        """http://127.0.0.1:8888/freenet:CHK@.../name.mp4?type=video/mp4&max-size=N&force=TOKEN

        type, max-size and force are only added when given (force is made by fproxy, see Fproxy.py)."""
        url = 'http://{0}:{1}/freenet:{2}'.format(self.fproxy_host, self.fproxy_port,
                                                  quote(uri, safe='@,~-_.%/'))
        query = []
        if mime:
            query.append('type=' + quote(mime, safe='/'))
        if max_size:
            query.append('max-size={0}'.format(max_size))
        if force:
            query.append('force=' + force)
        return url + ('?' + '&'.join(query) if query else '')


def open_readonly(db_filename):
    """Own read-only connection, so lists can be shown while an upload keeps the worker busy."""
    path = Path(db_filename)
    if not path.exists():
        return None
    con = sqlite3.connect(path.as_uri() + '?mode=ro', uri=True, timeout=5, check_same_thread=False)
    con.row_factory = sqlite3.Row
    return register_functions(con)


class QueueLogHandler(logging.Handler):
    """Puts formatted log records on the UI queue."""

    def __init__(self, ui_queue):
        super().__init__()
        self.ui_queue = ui_queue
        self.setFormatter(logging.Formatter('%(asctime)s %(levelname)s %(message)s', '%H:%M:%S'))

    def emit(self, record):
        self.ui_queue.put(('log', self.format(record)))


class Worker(threading.Thread):
    """Runs backend tasks one after the other; results go back through the UI queue."""

    def __init__(self, ui_queue):
        super().__init__(name='FtubeWorker', daemon=True)
        self.ui_queue = ui_queue
        self.tasks = queue.Queue()

    def submit(self, func, on_done=None, on_error=None):
        self.tasks.put((func, on_done, on_error))

    def run(self):
        while True:
            func, on_done, on_error = self.tasks.get()
            try:
                result = func()
            except Exception as error:                       # shown to the user, not fatal
                LOGGER.debug(traceback.format_exc())
                self.ui_queue.put(('error', on_error, error))
            else:
                self.ui_queue.put(('done', on_done, result))
