"""
Shared helpers of the Hyphae Chat GUI: worker thread, log handler, settings, date helpers.
"""

import configparser
import logging
import queue
import threading
import traceback
from datetime import datetime, timedelta
from pathlib import Path

from Hchat.Base.Core import CONFIG_DIR
from Hchat.Base.Logger import LOGGER

GUI_CONFIG_FILE = '{0}/gui.conf'.format(CONFIG_DIR)

PRESETS = ('All', 'Today', 'Yesterday', 'Last 7 days', 'Last 30 days', 'Custom')


def local(iso):
    """ISO text (UTC) -> aware datetime in the local time zone."""
    return datetime.fromisoformat(iso).astimezone()


def human_clock(iso):
    return local(iso).strftime('%H:%M')


def human_day(iso):
    return local(iso).strftime('%A, %d %B %Y')


def human_short(iso):
    """Today: the time. Otherwise: the date."""
    if not iso:
        return ''
    moment = local(iso)
    return moment.strftime('%H:%M') if moment.date() == datetime.now().astimezone().date() \
        else moment.strftime('%Y-%m-%d')


def local_range(preset, start_text='', end_text='', now=None):
    """The date filter of the conversation -> (since, until) as aware local datetimes, None = open.
    since is included, until is not. 'Custom' takes YYYY-MM-DD texts (end day included).
    Raises ValueError for a text that is not a date."""
    now = now or datetime.now().astimezone()
    today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    if preset == 'Today':
        return today, None
    if preset == 'Yesterday':
        return today - timedelta(days=1), today
    if preset == 'Last 7 days':
        return today - timedelta(days=6), None
    if preset == 'Last 30 days':
        return today - timedelta(days=29), None
    if preset == 'Custom':
        def day(text):
            return datetime.strptime(text.strip(), '%Y-%m-%d').astimezone() if text.strip() else None
        since, until = day(start_text), day(end_text)
        return since, (until + timedelta(days=1) if until else None)
    return None, None


class GuiSettings(object):
    """Settings of the GUI only (the node connection stays in Core's config)."""

    DEFAULTS = {'check_interval': '60'}             # seconds between two checks for new messages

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
    def check_interval(self):
        return max(int(self.get('check_interval')), 15)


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

    def __init__(self, ui_queue, name='FchatWorker', track=True):
        super().__init__(name=name, daemon=True)
        self.ui_queue = ui_queue
        self.track = track              # True: the window counts the task as "busy" while it runs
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
                self.ui_queue.put(('error', on_error, error, self.track))
            else:
                self.ui_queue.put(('done', on_done, result, self.track))
