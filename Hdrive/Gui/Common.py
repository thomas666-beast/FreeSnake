"""
Shared helpers of the Hyphae Drive GUI: worker thread, log handler, settings, dates, small dialogs.
"""

import configparser
import logging
import queue
import threading
import tkinter as tk
import traceback
from datetime import datetime
from pathlib import Path
from tkinter import messagebox, ttk

from Hdrive.Base.Core import CONFIG_DIR
from Hdrive.Base.Logger import LOGGER

GUI_CONFIG_FILE = '{0}/gui.conf'.format(CONFIG_DIR)


def local(iso):
    """ISO text (UTC) -> aware datetime in the local time zone."""
    return datetime.fromisoformat(iso).astimezone()


def human_short(iso):
    """Today: the time. Otherwise: the date. '' for nothing."""
    if not iso:
        return ''
    moment = local(iso)
    return moment.strftime('%H:%M') if moment.date() == datetime.now().astimezone().date() else moment.strftime('%Y-%m-%d')


def human_full(iso):
    return local(iso).strftime('%A, %d %B %Y, %H:%M') if iso else ''


class GuiSettings(object):
    """Settings of the GUI only (the node connection stays in Core's config)."""

    DEFAULTS = {'auto_check': 'yes', 'check_days': '14', 'upload_now': 'yes', 'download_dir': ''}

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
    def check_days(self):
        try:
            return max(int(self.get('check_days')), 1)
        except ValueError:
            return 14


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

    def __init__(self, ui_queue, name='HdriveWorker', track=True):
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


class FormDialog(tk.Toplevel):
    """Small modal form. fields = [(key, label, required)] or [(key, label, required, kind)] where kind is
    'short' (one line), 'long' (a box of a few lines) or 'secret' (one line, shown as dots)."""

    def __init__(self, parent, title, fields, initial=None, ok_text='OK', intro=''):
        super().__init__(parent)
        self.title(title)
        self.resizable(False, False)
        self.transient(parent)
        self.result = None
        self._fields = [(f[0], f[1], f[2], f[3] if len(f) > 3 else 'short') for f in fields]
        self._widgets = {}
        initial = initial or {}

        body = ttk.Frame(self, padding=12)
        body.grid(sticky='nsew')
        row = 0
        if intro:
            ttk.Label(body, text=intro, foreground='#555', wraplength=500, justify='left').grid(
                row=0, column=0, columnspan=2, sticky='w', pady=(0, 8))
            row = 1
        first = None
        for key, label, required, kind in self._fields:
            ttk.Label(body, text=label + (' *' if required else '')).grid(row=row, column=0, sticky='nw', pady=3, padx=(0, 8))
            if kind == 'long':
                widget = tk.Text(body, width=56, height=6, wrap='char')
                widget.insert('1.0', initial.get(key, ''))
            else:
                widget = ttk.Entry(body, width=56, show='*' if kind == 'secret' else '')
                widget.insert(0, initial.get(key, ''))
            widget.grid(row=row, column=1, sticky='ew', pady=3)
            self._widgets[key] = widget
            first = first or widget
            row += 1

        buttons = ttk.Frame(body)
        buttons.grid(row=row, column=0, columnspan=2, sticky='e', pady=(12, 0))
        ttk.Button(buttons, text='Cancel', command=self._close).pack(side='right')
        ttk.Button(buttons, text=ok_text, command=self._ok).pack(side='right', padx=(0, 6))

        if not any(kind == 'long' for _k, _l, _r, kind in self._fields):
            self.bind('<Return>', lambda _event: self._ok())
        self.bind('<Escape>', lambda _event: self._close())
        self.grab_set()
        if first:
            first.focus_set()
        self.wait_window(self)

    def _read(self, key):
        widget = self._widgets[key]
        return (widget.get('1.0', 'end') if isinstance(widget, tk.Text) else widget.get()).strip()

    def _close(self):
        try:
            self.grab_release()
        except tk.TclError:
            pass
        self.destroy()

    def _ok(self):
        values = {key: self._read(key) for key, _label, _required, _kind in self._fields}
        missing = [label for key, label, required, _kind in self._fields if required and not values[key]]
        if missing:
            messagebox.showwarning('Missing value', 'Please fill in: ' + ', '.join(missing), parent=self)
            return
        self.result = values
        self._close()


class TextDialog(tk.Toplevel):
    """A read-only text with Copy and Close buttons."""

    def __init__(self, parent, title, text, width=90, height=22, intro=''):
        super().__init__(parent)
        self.title(title)
        self.transient(parent)
        self._parent, self._text_value = parent, text
        body = ttk.Frame(self, padding=10)
        body.pack(fill='both', expand=True)
        if intro:
            ttk.Label(body, text=intro, wraplength=640, justify='left', foreground='#555').pack(anchor='w', pady=(0, 6))
        frame = ttk.Frame(body)
        frame.pack(fill='both', expand=True)
        box = tk.Text(frame, width=width, height=height, wrap='char', font=('TkFixedFont', 9))
        scroll = ttk.Scrollbar(frame, orient='vertical', command=box.yview)
        box.configure(yscrollcommand=scroll.set)
        box.insert('1.0', text)
        box.config(state='disabled')
        box.pack(side='left', fill='both', expand=True)
        scroll.pack(side='right', fill='y')
        buttons = ttk.Frame(self, padding=(10, 0, 10, 10))
        buttons.pack(fill='x')
        ttk.Button(buttons, text='Close', command=self.destroy).pack(side='right')
        ttk.Button(buttons, text='Copy', command=self._copy).pack(side='right', padx=6)
        self.bind('<Escape>', lambda _event: self.destroy())

    def _copy(self):
        self._parent.clipboard_clear()
        self._parent.clipboard_append(self._text_value)
