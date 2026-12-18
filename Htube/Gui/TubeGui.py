"""
Hyphae Tube GUI (Tkinter) for the Htube backend: publish videos and watch them.

Run it from the folder that contains Htube/ :

    python -m Htube.Gui.TubeGui

How it works
------------
* Tkinter is single threaded, so every call to the backend (Tube) runs in ONE worker
  thread. The window never blocks, and the SQLite connection of the backend is used by
  one thread only.
* The worker, the loggers and mpv never touch a widget. They put messages on a queue,
  and the window empties that queue every 100 ms (root.after).
* While a backend task runs, the action buttons are disabled. The Library and Watch
  tabs keep working: they read the database on its own read-only connection.
"""

import logging
import queue
import tkinter as tk
from tkinter import messagebox, ttk

from Htube.Base.Logger import LOGGER
from Htube.Base.Tube import Tube

from .Common import GuiSettings, QueueLogHandler, Worker
from .ChannelTab import ChannelTab
from .Dialogs import FormDialog
from . import XGuard
from .LibraryTab import LibraryTab
from .VideoTab import VideoTab
from .WatchTab import WatchTab

POLL_MS = 100
MAX_LOG_LINES = 1000


class App(object):
    def __init__(self, root):
        self.root = root
        self.root.title('Hyphae Tube')
        self.root.geometry('1040x860')
        self.root.minsize(860, 640)

        self.settings = GuiSettings()
        self.ui_queue = queue.Queue()
        self.worker = Worker(self.ui_queue)
        self.tube = None                # created by the worker
        self.busy = 0
        self._listeners = []

        self._build()
        self._attach_logging()
        self.worker.start()

        self.root.protocol('WM_DELETE_WINDOW', self.on_close)
        self.submit(lambda: Tube(connect=False), self._on_opened)
        self.root.after(POLL_MS, self._poll)

    # ---- window -----------------------------------------------------------
    def _build(self):
        header = ttk.Frame(self.root, padding=(8, 8, 8, 0))
        header.pack(fill='x')
        ttk.Label(header, text='Hyphae Tube', font=('TkDefaultFont', 13, 'bold')).pack(side='left')
        self.btn_settings = ttk.Button(header, text='Settings', command=self.open_settings)
        self.btn_settings.pack(side='right', padx=2)
        self.btn_connect = ttk.Button(header, text='Connect', command=self.toggle_connection)
        self.btn_connect.pack(side='right', padx=2)
        self.lbl_connection = ttk.Label(header, text='not connected', foreground='#a33')
        self.lbl_connection.pack(side='right', padx=10)

        self.notebook = ttk.Notebook(self.root)
        self.notebook.pack(fill='both', expand=True, padx=8, pady=6)
        self.video_tab = VideoTab(self.notebook, self)
        self.library_tab = LibraryTab(self.notebook, self)
        self.channel_tab = ChannelTab(self.notebook, self)
        self.watch_tab = WatchTab(self.notebook, self)
        self.notebook.add(self.video_tab, text='  My videos  ')
        self.notebook.add(self.library_tab, text='  Library  ')
        self.notebook.add(self.channel_tab, text='  Website  ')
        self.notebook.add(self.watch_tab, text='  Watch  ')
        self.notebook.bind('<<NotebookTabChanged>>', self._tab_changed)

        log_frame = ttk.LabelFrame(self.root, text='Log', padding=4)
        log_frame.pack(fill='x', padx=8, pady=(0, 4))
        self.log_text = tk.Text(log_frame, height=6, wrap='none', state='disabled', font=('TkFixedFont', 9))
        log_scroll = ttk.Scrollbar(log_frame, orient='vertical', command=self.log_text.yview)
        self.log_text.configure(yscrollcommand=log_scroll.set)
        self.log_text.pack(side='left', fill='x', expand=True)
        log_scroll.pack(side='right', fill='y')

        status = ttk.Frame(self.root, padding=(8, 0, 8, 6))
        status.pack(fill='x')
        self.lbl_status = ttk.Label(status, text='starting...')
        self.lbl_status.pack(side='left')
        self.progress = ttk.Progressbar(status, mode='indeterminate', length=160)
        self.progress.pack(side='right')
        self.update_state()

    def _tab_changed(self, _event):
        if self.notebook.select() == str(self.channel_tab):
            self.channel_tab.refresh()
            self.channel_tab.update_buttons()

    def attach_logger(self, logger):
        """Show the log lines of another logger (for example Hsite's) in the log pane."""
        if logger not in self._loggers:
            logger.addHandler(self._log_handler)
            self._loggers.append(logger)

    def _attach_logging(self):
        self._log_handler = QueueLogHandler(self.ui_queue)
        self._loggers = [LOGGER, logging.getLogger('Hyphae')]
        for logger in self._loggers:
            logger.addHandler(self._log_handler)

    # ---- state ------------------------------------------------------------
    @property
    def connected(self):
        return self.tube is not None and self.tube.core.is_connected

    def add_listener(self, callback):
        self._listeners.append(callback)

    def update_state(self):
        busy = self.busy > 0
        ready = self.tube is not None and not busy
        self.btn_connect.config(state='normal' if ready else 'disabled',
                                text='Disconnect' if self.connected else 'Connect')
        self.btn_settings.config(state='normal' if self.tube is not None else 'disabled')
        self.lbl_connection.config(text='connected' if self.connected else 'not connected',
                                   foreground='#2a7' if self.connected else '#a33')
        if busy:
            self.progress.start(12)
        else:
            self.progress.stop()
        for callback in self._listeners:
            callback()

    # ---- tasks and queue --------------------------------------------------
    def submit(self, func, on_done=None, on_error=None, status=''):
        self.busy += 1
        if status:
            self.lbl_status.config(text=status)
        self.update_state()
        self.worker.submit(func, on_done, on_error)

    def _poll(self):
        try:
            while True:
                message = self.ui_queue.get_nowait()
                kind = message[0]
                if kind == 'log':
                    self._append_log(message[1])
                elif kind == 'call':
                    message[1](*message[2])
                elif kind == 'done':
                    self._task_finished()
                    if message[1]:
                        message[1](message[2])
                elif kind == 'error':
                    self._task_finished()
                    self._append_log('ERROR {0}: {1}'.format(type(message[2]).__name__, message[2]))
                    (message[1] or self.show_error)(message[2])
        except queue.Empty:
            pass
        self.root.after(POLL_MS, self._poll)

    def _task_finished(self):
        self.busy = max(self.busy - 1, 0)
        if not self.busy:
            self.lbl_status.config(text='ready')
        self.update_state()

    def log(self, text):
        self._append_log(text)

    def _append_log(self, text):
        self.log_text.config(state='normal')
        self.log_text.insert('end', text + '\n')
        lines = int(self.log_text.index('end-1c').split('.')[0])
        if lines > MAX_LOG_LINES:
            self.log_text.delete('1.0', '{0}.0'.format(lines - MAX_LOG_LINES))
        self.log_text.see('end')
        self.log_text.config(state='disabled')

    def show_error(self, error):
        messagebox.showerror(type(error).__name__, str(error), parent=self.root)

    # ---- start, connection, settings --------------------------------------
    def _on_opened(self, tube):
        self.tube = tube
        self.update_state()
        self.video_tab.refresh()
        self.library_tab.reload()
        self.channel_tab.refresh()

    def toggle_connection(self):
        core = self.tube.core
        if core.is_connected:
            self.submit(core.disconnect_from_node, lambda _r: self.update_state(), status='disconnecting')
        else:
            self.submit(core.connect_to_node, lambda _r: self.update_state(), status='connecting')

    def open_settings(self):
        core, settings = self.tube.core, self.settings
        config = core.get_config()
        dialog = FormDialog(self.root, 'Settings', [
            ('host', 'Node host (FCP)', 'text', True), ('port', 'Node port (FCP)', 'text', True),
            ('fproxy_host', 'fproxy host', 'text', True), ('fproxy_port', 'fproxy port', 'text', True),
            ('embed', 'Video inside the window (yes / no)', 'text', True),
            ('vo', 'Video output (gpu,x11 | x11 | auto)', 'text', True),
            ('hwdec', 'Hardware decoding (no | auto-safe)', 'text', True)],
            {'host': config['host'], 'port': str(config['port']),
             'fproxy_host': settings.fproxy_host, 'fproxy_port': str(settings.fproxy_port),
             'embed': 'yes' if settings.embed_video else 'no',
             'vo': settings.video_output, 'hwdec': settings.hwdec}, 'Save')
        values = dialog.result
        if not values:
            return
        try:
            port, fproxy_port = int(values['port']), int(values['fproxy_port'])
        except ValueError:
            messagebox.showwarning('Invalid value', 'The ports must be numbers.', parent=self.root)
            return
        if values['embed'].lower() not in ('yes', 'no'):
            messagebox.showwarning('Invalid value', 'Video inside the window: yes or no.', parent=self.root)
            return

        settings.set('fproxy_host', values['fproxy_host'])
        settings.set('fproxy_port', fproxy_port)
        settings.set('embed_video', values['embed'].lower())
        settings.set('video_output', values['vo'])
        settings.set('hwdec', values['hwdec'])
        settings.save()

        if core.is_connected:
            self.log('settings saved; node host and port can only be changed while disconnected')
        else:
            core.set_config(host=values['host'], port=port)
            core.node.peer_addr, core.node.peer_port = values['host'], port
            self.log('settings saved: node {0}:{1}, fproxy {2}:{3}'.format(
                values['host'], port, values['fproxy_host'], fproxy_port))
        self.log('the video settings apply the next time the program starts')

    # ---- helpers for the tabs ---------------------------------------------
    def watch(self, item):
        self.notebook.select(self.watch_tab)
        self.watch_tab.watch(item)

    def on_close(self):
        if self.busy and not messagebox.askyesno(
                'Task running', 'A task is still running. Quit anyway?\n'
                                'An interrupted upload can be resumed later.', parent=self.root):
            return
        for logger in self._loggers:
            logger.removeHandler(self._log_handler)
        self.watch_tab.shutdown()
        self.library_tab.shutdown()
        self.channel_tab.shutdown()
        self.video_tab.shutdown()
        self.settings.save()
        if self.tube is not None and not self.busy and self.tube.core.is_connected:
            try:
                self.tube.core.disconnect_from_node()
            except Exception:
                pass
        self.root.destroy()



def _apply_icon(root):
    """The icon of the window (Hyphae/assets/icons/tube). The app works the same without the menu's package."""
    try:
        from Hyphae import Icon
    except ImportError:
        return
    Icon.apply_icon(root, 'tube')


def main():
    root = tk.Tk(className='hyphae-tube')                  # the window class (Linux, BSD): the icon in the task bar
    _apply_icon(root)
    XGuard.install()                                              # a closed window must not end the program
    XGuard.watch_windows(root)                                    # ... and an error says which window it was
    App(root)
    root.mainloop()


if __name__ == '__main__':
    main()
