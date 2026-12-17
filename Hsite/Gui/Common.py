"""
Shared helpers of the Hyphae Site GUI: worker thread, log handler, dialogs, settings.
"""

import configparser
import logging
import queue
import sqlite3
import threading
import tkinter as tk
import traceback
from pathlib import Path
from urllib.parse import quote
from tkinter import filedialog, messagebox, ttk

from Hsite.Base.Core import CONFIG_DIR
from Hsite.Base.Logger import LOGGER

GUI_CONFIG_FILE = '{0}/gui.conf'.format(CONFIG_DIR)


def human_size(num_bytes):
    if num_bytes is None:
        return '?'
    size = float(num_bytes)
    for unit in ('B', 'KB', 'MB', 'GB'):
        if size < 1000 or unit == 'GB':
            return '{0:.0f} B'.format(size) if unit == 'B' else '{0:.1f} {1}'.format(size, unit)
        size /= 1000


def human_time(seconds):
    if seconds is None:
        return '--:--'
    seconds = int(max(seconds, 0))
    hours, rest = divmod(seconds, 3600)
    minutes, secs = divmod(rest, 60)
    return '{0}:{1:02d}:{2:02d}'.format(hours, minutes, secs) if hours else '{0}:{1:02d}'.format(minutes, secs)


class GuiSettings(object):
    """Settings of the GUI only (the node connection stays in Core's config)."""

    DEFAULTS = {'fproxy_host': '127.0.0.1', 'fproxy_port': '8888',
                'manifest_max_mb': '2'}             # size of the manifest (the site itself)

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
    def manifest_max_size(self):
        return int(float(self.get('manifest_max_mb')) * 1024 * 1024)

    def fproxy_url(self, uri):
        """http://127.0.0.1:8888/freenet:SSK@.../name-0/  for a Freenet URI."""
        return 'http://{0}:{1}/freenet:{2}'.format(self.fproxy_host, self.fproxy_port,
                                                   quote(uri, safe='@,~-_.%/'))


def open_readonly(db_filename):
    """Own read-only connection, so lists can be shown while an upload keeps the worker busy."""
    path = Path(db_filename)
    if not path.exists():
        return None
    con = sqlite3.connect(path.as_uri() + '?mode=ro', uri=True, timeout=5, check_same_thread=False)
    con.row_factory = sqlite3.Row
    return con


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
        super().__init__(name='FsiteWorker', daemon=True)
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


class FormDialog(tk.Toplevel):
    """Small modal form. fields = [(key, label, kind, required)], kind: text | folder | readonly."""

    def __init__(self, parent, title, fields, initial=None, ok_text='OK'):
        super().__init__(parent)
        self.title(title)
        self.resizable(False, False)
        self.transient(parent)
        self.result = None
        self._fields = fields
        self._vars = {}
        initial = initial or {}

        body = ttk.Frame(self, padding=12)
        body.grid(sticky='nsew')
        for row, (key, label, kind, required) in enumerate(fields):
            ttk.Label(body, text=label + (' *' if required and kind != 'readonly' else '')).grid(
                row=row, column=0, sticky='w', pady=3, padx=(0, 8))
            var = tk.StringVar(value=initial.get(key, ''))
            self._vars[key] = var
            entry = ttk.Entry(body, textvariable=var, width=48,
                              state='readonly' if kind == 'readonly' else 'normal')
            entry.grid(row=row, column=1, sticky='ew', pady=3)
            if kind == 'folder':
                ttk.Button(body, text='Browse...', command=lambda v=var: self._browse(v)).grid(
                    row=row, column=2, padx=(6, 0))

        buttons = ttk.Frame(body)
        buttons.grid(row=len(fields), column=0, columnspan=3, sticky='e', pady=(12, 0))
        ttk.Button(buttons, text='Cancel', command=self.destroy).pack(side='right')
        ttk.Button(buttons, text=ok_text, command=self._ok).pack(side='right', padx=(0, 6))

        self.bind('<Return>', lambda _event: self._ok())
        self.bind('<Escape>', lambda _event: self.destroy())
        self.grab_set()
        self.wait_window(self)

    def _browse(self, var):
        folder = filedialog.askdirectory(parent=self, initialdir=var.get() or str(Path.home()))
        if folder:
            var.set(folder)

    def _ok(self):
        values = {key: var.get().strip() for key, var in self._vars.items()}
        missing = [label for key, label, kind, required in self._fields if required and not values[key]]
        if missing:
            messagebox.showwarning('Missing value', 'Please fill in: ' + ', '.join(missing), parent=self)
            return
        self.result = values
        self.destroy()
