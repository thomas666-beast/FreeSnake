"""
Hyphae Movie GUI (Tkinter) for the Hmovie backend: publish movies and series, watch them.

Run it from the folder that contains Hmovie/ :

    python -m Hmovie.Gui.MovieGui

How it works
------------
* Tkinter is single threaded. Two worker threads talk to the node, each with its own Cinema object (and so its
  own SQLite connection): one for everything you do (create, add episodes, publish, add to the library) and one
  that looks for new episodes, so a long upload never blocks that.
* The workers, the loggers and mpv never touch a widget. They put messages on a queue, and the window empties
  that queue every 100 ms (root.after).
* The window reads the database itself (fast) to show lists, and writes what you have seen.
"""

import logging
import os
import queue
import tkinter as tk
from tkinter import messagebox, ttk

from Hmovie.Base.Cinema import Cinema, build_local_title
from Hmovie.Base.DataBase import LibraryModel, MediaModel, WorkModel, init_db_con
from Hmovie.Base.Index import Title
from Hmovie.Base.Logger import LOGGER

from .Common import GuiSettings, QueueLogHandler, Worker
from .Dialogs import FormDialog
from . import XGuard
from .LibraryTab import LibraryTab
from .PublishTab import PublishTab
from .WatchTab import WatchTab

POLL_MS = 100
REFRESH_MS = 2000
MAX_LOG_LINES = 1000


class App(object):
    def __init__(self, root):
        self.root = root
        self.root.title('Hyphae Movie')
        self.root.geometry('1180x860')
        self.root.minsize(960, 640)

        self.settings = GuiSettings()
        self.ui_queue = queue.Queue()
        self.ops = Worker(self.ui_queue, 'FmovieOps')                        # what you do
        self.checker = Worker(self.ui_queue, 'FmovieChecker', track=False)   # looks for new episodes
        self.cinema = None
        self.checker_cinema = None
        self.db = None                  # the window's own connection (lists, what you have seen)
        self.busy = 0
        self.checking = False
        self._listeners = []

        self._build()
        self._attach_logging()
        self.ops.start()
        self.checker.start()

        self.root.protocol('WM_DELETE_WINDOW', self.on_close)
        self.submit(lambda: Cinema(connect=False), self._on_opened)
        self.root.after(POLL_MS, self._poll)
        self.root.after(REFRESH_MS, self._refresh)

    # ---- window -----------------------------------------------------------
    def _build(self):
        header = ttk.Frame(self.root, padding=(8, 8, 8, 0))
        header.pack(fill='x')
        ttk.Label(header, text='Hyphae Movie', font=('TkDefaultFont', 13, 'bold')).pack(side='left')
        self.btn_settings = ttk.Button(header, text='Settings', command=self.open_settings)
        self.btn_settings.pack(side='right', padx=2)
        self.btn_connect = ttk.Button(header, text='Connect', command=self.toggle_connection)
        self.btn_connect.pack(side='right', padx=2)
        self.lbl_connection = ttk.Label(header, text='not connected', foreground='#a33')
        self.lbl_connection.pack(side='right', padx=10)

        self.notebook = ttk.Notebook(self.root)
        self.notebook.pack(fill='both', expand=True, padx=8, pady=6)
        self.publish_tab = PublishTab(self.notebook, self)
        self.library_tab = LibraryTab(self.notebook, self)
        self.watch_tab = WatchTab(self.notebook, self)
        self.notebook.add(self.library_tab, text='  Library  ')
        self.notebook.add(self.watch_tab, text='  Watch  ')
        self.notebook.add(self.publish_tab, text='  My titles  ')

        log_frame = ttk.LabelFrame(self.root, text='Log', padding=4)
        log_frame.pack(fill='x', padx=8, pady=(0, 4))
        self.log_text = tk.Text(log_frame, height=5, wrap='none', state='disabled', font=('TkFixedFont', 9))
        log_scroll = ttk.Scrollbar(log_frame, orient='vertical', command=self.log_text.yview)
        self.log_text.configure(yscrollcommand=log_scroll.set)
        self.log_text.pack(side='left', fill='x', expand=True)
        log_scroll.pack(side='right', fill='y')

        status = ttk.Frame(self.root, padding=(8, 0, 8, 6))
        status.pack(fill='x')
        self.lbl_status = ttk.Label(status, text='starting...')
        self.lbl_status.pack(side='left')
        self.progress = ttk.Progressbar(status, mode='indeterminate', length=200)
        self.progress.pack(side='right')
        self._percent = None
        self.update_state()

    def _attach_logging(self):
        self._log_handler = QueueLogHandler(self.ui_queue)
        self._loggers = [LOGGER, logging.getLogger('Hyphae')]
        for logger in self._loggers:
            logger.addHandler(self._log_handler)

    # ---- state ------------------------------------------------------------
    @property
    def connected(self):
        return self.cinema is not None and self.cinema.core.is_connected

    def add_listener(self, callback):
        self._listeners.append(callback)

    def update_state(self):
        busy = self.busy > 0
        ready = self.cinema is not None and not busy
        self.btn_connect.config(state='normal' if ready else 'disabled',
                                text='Disconnect' if self.connected else 'Connect')
        self.btn_settings.config(state='normal' if self.cinema is not None else 'disabled')
        self.lbl_connection.config(text='connected' if self.connected else 'not connected',
                                   foreground='#2a7' if self.connected else '#a33')
        if busy or self.checking:
            if self._percent is None:
                self.progress.config(mode='indeterminate')
                self.progress.start(12)
        else:
            self.progress.stop()
            self.progress.config(mode='indeterminate', value=0)
            self._percent = None
        for callback in self._listeners:
            callback()

    def set_progress(self, text, percent):
        """Called through the UI queue while a video uploads: text and percent (None = unknown)."""
        self._percent = percent
        if percent is None:
            self.progress.config(mode='indeterminate')
            self.progress.start(12)
        else:
            self.progress.stop()
            self.progress.config(mode='determinate', value=percent)
        if text:
            self.lbl_status.config(text='{0}{1}'.format(text, '' if percent is None else '   {0}%'.format(percent)))

    def _refresh(self):
        """The connection can end without a click: keep the label and the buttons right."""
        try:
            self.update_state()
        finally:
            self.root.after(REFRESH_MS, self._refresh)

    # ---- tasks and queue --------------------------------------------------
    def submit(self, func, on_done=None, on_error=None, status=''):
        self.busy += 1
        if status:
            self.lbl_status.config(text=status)
        self.update_state()
        self.ops.submit(func, on_done, on_error)

    def _poll(self):
        try:
            while True:
                message = self.ui_queue.get_nowait()
                kind = message[0]
                if kind == 'log':
                    self._append_log(message[1])
                    continue
                if kind == 'call':
                    message[1](*message[2])
                    continue
                if message[3]:                                   # a task of the ops worker ended
                    self.busy = max(self.busy - 1, 0)
                    if not self.busy:
                        self.lbl_status.config(text='ready')
                if kind == 'error':
                    self._append_log('ERROR {0}: {1}'.format(type(message[2]).__name__, message[2]))
                    (message[1] or self.show_error)(message[2])
                elif message[1]:
                    message[1](message[2])
                self.update_state()
        except queue.Empty:
            pass
        self.root.after(POLL_MS, self._poll)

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
    def _on_opened(self, cinema):
        self.cinema = cinema
        self.db = init_db_con()
        self.checker.submit(lambda: Cinema(core=cinema.core, connect=False), self._on_checker_ready)
        self.update_state()
        self.publish_tab.reload()
        self.library_tab.reload()

    def _on_checker_ready(self, cinema):
        self.checker_cinema = cinema
        self.update_state()

    def toggle_connection(self):
        core = self.cinema.core
        if core.is_connected:
            self.submit(core.disconnect_from_node, lambda _r: self.update_state(), status='disconnecting')
        else:
            self.submit(core.reconnect_to_node, lambda _r: self._connected_now(), status='connecting')

    def _connected_now(self):
        self.update_state()
        self.check_updates()                                 # new episodes of what is in the library?

    def check_updates(self):
        if not self.connected or self.checker_cinema is None or self.checking:
            return
        if not LibraryModel(self.db).select_all():
            return
        self.checking = True
        self.lbl_status.config(text='looking for new episodes...')
        self.update_state()
        self.checker.submit(self.checker_cinema.check_updates, self._updates_done, self._updates_failed)

    def _updates_done(self, found):
        self.checking = False
        self.library_tab.reload()
        if found:
            self.root.bell()
            names = ', '.join('{0} (revision {1})'.format(title.title, new) for _base, title, _old, new in found)
            self.lbl_status.config(text='news: ' + names)
            self.log('news: ' + names)
        else:
            self.lbl_status.config(text='no news in the library')
        self.update_state()

    def _updates_failed(self, error):
        self.checking = False
        self.log('update check failed: {0}: {1}'.format(type(error).__name__, error))
        self.update_state()

    def open_settings(self):
        core, settings = self.cinema.core, self.settings
        config = core.get_config()
        dialog = FormDialog(self.root, 'Settings', [
            ('host', 'Node host (FCP)', True), ('port', 'Node port (FCP)', True),
            ('fproxy_host', 'fproxy host', True), ('fproxy_port', 'fproxy port', True),
            ('embed', 'Video inside the window (yes / no)', True),
            ('vo', 'Video output (x11 | gpu,x11 | auto)', True),
            ('hwdec', 'Hardware decoding (no | auto-safe)', True)],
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

    # ---- opening a title in the Watch tab ---------------------------------
    def watch_work(self, name):
        """One of your own works: the local files are used while they exist."""
        work = WorkModel(self.db).get(name)
        if not work:
            return
        title, paths = build_local_title(work, MediaModel(self.db).select_work(work['id']))
        self.notebook.select(self.watch_tab)
        self.watch_tab.open(work['pub'], title, paths)

    def watch_library(self, base):
        row = LibraryModel(self.db).get(base)
        if not row:
            return
        try:
            title = Title.from_json(row['content'])
        except Exception as error:
            self.show_error(error)
            return
        self.notebook.select(self.watch_tab)
        self.watch_tab.open(base, title)

    def on_close(self):
        if self.busy and not messagebox.askyesno(
                'Task running', 'A task is still running. Quit anyway?\n'
                                'An interrupted upload can be resumed later: finished videos are kept.',
                parent=self.root):
            return
        for logger in self._loggers:
            logger.removeHandler(self._log_handler)
        self.watch_tab.shutdown()
        self.settings.save()
        if self.cinema is not None and not self.busy and self.cinema.core.is_connected:
            try:
                self.cinema.core.disconnect_from_node()
            except Exception:
                pass
        if self.db:
            self.db.close()
        self.root.destroy()



def _apply_icon(root):
    """The icon of the window (Hyphae/assets/icons/movie). The app works the same without the menu's package."""
    try:
        from Hyphae import Icon
    except ImportError:
        return
    Icon.apply_icon(root, 'movie')


def main():
    if os.environ.get('FMOVIE_NOIM'):                             # FMOVIE_NOIM=1: no input method (ibus / fcitx) for Tk
        os.environ['XMODIFIERS'] = '@im=none'
    root = tk.Tk(className='hyphae-movie',                       # the window class (Linux, BSD): the icon in the task bar
                 sync=bool(os.environ.get('FMOVIE_XSYNC')))      # FMOVIE_XSYNC=1: X errors show up at the call that caused them
    _apply_icon(root)
    XGuard.install()                                              # a closed window must not end the program
    XGuard.watch_windows(root)                                    # ... and an error says which window it was
    App(root)
    root.mainloop()


if __name__ == '__main__':
    main()
