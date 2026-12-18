"""
Hyphae Social GUI (Tkinter) for the Hsocial backend: public posts, and the people you follow, over Hyphanet.

Run it from the folder that contains Hsocial/ :

    python -m Hsocial.Gui.SocialGui

How it works
------------
* Tkinter is single threaded. Two worker threads talk to the node, each with its own Social object
  (and so its own SQLite connection): one posts and manages profile and followed people, the other
  checks for new posts, so a slow check never delays a post you send.
* The workers and the loggers never touch a widget. They put messages on a queue, and the window
  empties that queue every 100 ms (root.after).
* The window reads the database itself (fast) to show the feed, the people and your profile.
* A check runs every 2 minutes (Settings) and right after you connect or follow somebody.
* When the connection to the node is lost, it is made again at once and after that with growing
  pauses, until you press Disconnect.
* A post that could not be sent stays in the list as "NOT SENT": Retry sends it again (a post
  that did arrive is recognised, so it is never published twice), Discard removes it.
"""

import logging
import queue
import time
import tkinter as tk
from datetime import datetime
from tkinter import messagebox, ttk

from Hsocial.Base.DataBase import MeModel, PostModel, init_db_con
from Hsocial.Base.Logger import LOGGER
from Hsocial.Base.Protocol import ConnectionLost
from Hsocial.Base.Social import Social

from . import XGuard
from .Common import FormDialog, GuiSettings, QueueLogHandler, Worker
from .FeedTab import FeedTab
from .FollowingTab import FollowingTab
from .MeTab import MeTab

POLL_MS = 100
KEEPALIVE_MS = 2000
MAX_BACKOFF = 60                # seconds between two reconnects, at most
MAX_LOG_LINES = 500


def open_social():
    """The Social of the first worker. Only this one recovers posts that were left unfinished."""
    social = Social(connect=False)
    social.recover()
    return social


class App(object):
    def __init__(self, root):
        self.root = root
        self.root.title('Hyphae Social')
        self.root.geometry('1060x760')
        self.root.minsize(820, 560)

        self.settings = GuiSettings()
        self.ui_queue = queue.Queue()
        self.ops = Worker(self.ui_queue, 'FsocialOps')                      # posts, profile, following
        self.poller = Worker(self.ui_queue, 'FsocialPoller', track=False)   # checks for new posts
        self.social = None
        self.poll_social = None
        self.db = None                  # the window's own connection (reading, marking as read)
        self.busy = 0
        self.checking = False
        self.want_connection = False    # True from Connect until Disconnect: a lost connection is made again
        self._attempts = 0              # failed reconnects in a row
        self._next_reconnect = 0.0
        self._listeners = []

        self._build()
        self._attach_logging()
        self.ops.start()
        self.poller.start()

        self.root.protocol('WM_DELETE_WINDOW', self.on_close)
        self.root.bind('<FocusIn>', lambda _event: self._focused())
        self.submit(open_social, self._on_opened)
        self.root.after(POLL_MS, self._poll)
        self.root.after(self.settings.check_interval * 1000, self._auto_check)
        self.root.after(KEEPALIVE_MS, self._keepalive)

    # ---- window -----------------------------------------------------------
    def _build(self):
        header = ttk.Frame(self.root, padding=(8, 8, 8, 0))
        header.pack(fill='x')
        ttk.Label(header, text='Hyphae Social', font=('TkDefaultFont', 13, 'bold')).pack(side='left')
        self.lbl_me = ttk.Label(header, text='', foreground='#555')
        self.lbl_me.pack(side='left', padx=12)
        self.btn_settings = ttk.Button(header, text='Settings', command=self.open_settings)
        self.btn_settings.pack(side='right', padx=2)
        self.btn_connect = ttk.Button(header, text='Connect', command=self.toggle_connection)
        self.btn_connect.pack(side='right', padx=2)
        self.btn_check = ttk.Button(header, text='Check now', command=self.check_now)
        self.btn_check.pack(side='right', padx=2)
        self.lbl_connection = ttk.Label(header, text='not connected', foreground='#a33')
        self.lbl_connection.pack(side='right', padx=10)

        self.notebook = ttk.Notebook(self.root)
        self.notebook.pack(fill='both', expand=True, padx=8, pady=6)
        self.feed_tab = FeedTab(self.notebook, self)
        self.following_tab = FollowingTab(self.notebook, self)
        self.me_tab = MeTab(self.notebook, self)
        self.notebook.add(self.feed_tab, text='  Feed  ')
        self.notebook.add(self.following_tab, text='  Following  ')
        self.notebook.add(self.me_tab, text='  Me  ')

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
        self.lbl_checked = ttk.Label(status, text='', foreground='#777')
        self.lbl_checked.pack(side='right')
        self.progress = ttk.Progressbar(status, mode='indeterminate', length=140)
        self.progress.pack(side='right', padx=10)
        self.update_state()

    def _attach_logging(self):
        self._log_handler = QueueLogHandler(self.ui_queue)
        self._loggers = [LOGGER, logging.getLogger('Hyphae')]
        for logger in self._loggers:
            logger.addHandler(self._log_handler)

    # ---- state ------------------------------------------------------------
    @property
    def connected(self):
        return self.social is not None and self.social.core.is_connected

    @property
    def has_profile(self):
        return self.db is not None and bool(MeModel(self.db).get('pub')) and bool(MeModel(self.db).get('prv'))

    def is_active(self):
        """True while one of our windows has the keyboard focus."""
        return self.root.focus_displayof() is not None

    def add_listener(self, callback):
        self._listeners.append(callback)

    def update_state(self):
        busy = self.busy > 0
        ready = self.social is not None and not busy
        self.btn_connect.config(state='normal' if ready else 'disabled',
                                text='Disconnect' if self.connected else 'Connect')
        self.btn_settings.config(state='normal' if self.social is not None else 'disabled')
        self.btn_check.config(state='normal' if self.connected and not self.checking else 'disabled')
        self.lbl_connection.config(text='connected' if self.connected else 'not connected',
                                   foreground='#2a7' if self.connected else '#a33')
        if busy or self.checking:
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
        self.ops.submit(func, on_done, on_error)

    def _poll(self):
        try:
            while True:
                message = self.ui_queue.get_nowait()
                kind = message[0]
                if kind == 'log':
                    self._append_log(message[1])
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

    def reload_all(self):
        self.following_tab.reload()         # also fills the author list of the feed
        self.feed_tab.reload()
        self.me_tab.reload()
        self.unread_changed()

    # ---- start ------------------------------------------------------------
    def _on_opened(self, social):
        self.social = social
        self.db = init_db_con()
        self.poller.submit(lambda: Social(core=social.core, connect=False), self._on_poller_ready)
        self.reload_all()
        self.update_state()
        self._show_me()

    def _on_poller_ready(self, social):
        self.poll_social = social

    def _show_me(self):
        name = MeModel(self.db).get('name') if self.db else None
        self.lbl_me.config(text='you are {0}'.format(name) if name else 'no profile yet: see the Me tab')
        if not name:
            self.notebook.select(self.me_tab)

    # ---- connection and checking ------------------------------------------
    def toggle_connection(self):
        core = self.social.core
        if self.connected:
            self.want_connection = False
            self.submit(core.disconnect_from_node, None, status='disconnecting')
        else:
            self.want_connection = True
            self._attempts, self._next_reconnect = 0, 0.0
            self.submit(core.reconnect_to_node, lambda _r: self._connected_now(), self._connect_failed,
                        status='connecting')

    def _connected_now(self):
        self._attempts = 0
        self.log('connected to the node')
        self.check_now()

    def _connect_failed(self, error):
        self._attempts += 1
        self._next_reconnect = time.monotonic() + min(5 * 2 ** (self._attempts - 1), MAX_BACKOFF)
        self.log('could not connect ({0}); trying again in {1} s'.format(
            error, int(self._next_reconnect - time.monotonic())))

    def _keepalive(self):
        """Every 2 seconds: when the connection to the node was lost (the reactor stopped), make it
        again. Checking for posts never stays off."""
        try:
            if (self.want_connection and self.social is not None and not self.connected and not self.busy
                    and time.monotonic() >= self._next_reconnect):
                core = self.social.core
                self.lbl_connection.config(text='reconnecting...', foreground='#c80')
                self.submit(core.reconnect_to_node, lambda _r: self._connected_now(), self._connect_failed,
                            status='connecting again')
        finally:
            self.root.after(KEEPALIVE_MS, self._keepalive)

    def check_now(self):
        if self.poll_social is None or self.checking:
            return
        if not self.connected:
            self._next_reconnect = 0.0                       # the keepalive reconnects at once
            return
        self.checking = True
        self.lbl_checked.config(text='checking...')
        self.update_state()
        self.poller.submit(self.poll_social.check, self._checked, self._check_failed)

    def _auto_check(self):
        try:
            self.check_now()
        finally:
            self.root.after(self.settings.check_interval * 1000, self._auto_check)

    def _checked(self, new):
        self.checking = False
        self.lbl_checked.config(text='last check {0}'.format(datetime.now().strftime('%H:%M:%S')))
        self.following_tab.reload()
        if new:
            self.feed_tab.reload()
            who = sorted({row['author_name'] for row in new})
            self.lbl_status.config(text='{0} new post{1} from {2}'.format(
                len(new), '' if len(new) == 1 else 's', ', '.join(who)))
        self.unread_changed()
        self.update_state()

    def _check_failed(self, error):
        """A failed check is only logged: no window in the way, and the next check comes anyway."""
        self.checking = False
        self.lbl_checked.config(text='check failed, retrying')
        self.log('check failed: {0}: {1}'.format(type(error).__name__, error))
        if isinstance(error, ConnectionLost):
            self._next_reconnect = 0.0
        self.update_state()

    def _focused(self):
        pass

    def unread_changed(self):
        """The window title follows the number of unread posts."""
        total = PostModel(self.db).unread_total() if self.db else 0
        self.root.title('({0}) Hyphae Social'.format(total) if total else 'Hyphae Social')

    # ---- profile ----------------------------------------------------------
    def _profile_done(self, _result=None):
        self._show_me()
        self.reload_all()

    def create_profile(self, name, bio):
        social = self.social
        self.submit(lambda: social.create_profile(name, bio), self._profile_done, self._profile_failed,
                    status='creating your profile')

    def edit_profile(self, name, bio):
        social = self.social
        self.submit(lambda: social.update_profile(name, bio), self._profile_done, self._profile_failed,
                    status='publishing your profile')

    def republish_profile(self):
        social = self.social
        self.submit(social.publish_profile, self._profile_done, self._profile_failed, status='publishing your profile')

    def _profile_failed(self, error):
        self._profile_done()                                 # what was saved is shown
        self.show_error(error)

    # ---- posts ------------------------------------------------------------
    def publish_post(self, text, ref_uri, ref_title, saved):
        """Save the post at once (it shows as "sending..."), then send it. `saved` is called when it is saved."""
        social = self.social

        def added(post_id):
            saved()
            self.feed_tab.reload()
            self.submit(lambda: social.send(post_id), self._post_done, self._post_failed, status='publishing the post')

        self.submit(lambda: social.add_pending(text, ref_uri, ref_title), added, status='saving the post')

    def retry_post(self, post_id):
        social = self.social
        self.feed_tab.reload()
        self.submit(lambda: social.send(post_id), self._post_done, self._post_failed, status='publishing the post')

    def discard_post(self, post_id):
        social = self.social
        self.submit(lambda: social.discard(post_id), lambda _r: self._post_done(None), status='removing the post')

    def _post_done(self, _result):
        self.feed_tab.reload()
        self.me_tab.reload()

    def _post_failed(self, error):
        self.feed_tab.reload()                               # the post shows as "NOT SENT"
        self.show_error(error)

    # ---- people -----------------------------------------------------------
    def follow(self, link, alias):
        social = self.social
        self.submit(lambda: social.follow(link, alias), self._followed, status='following')

    def _followed(self, row):
        self.log('now following {0}'.format(row['name']))
        self.reload_all()
        self.check_now()

    def unfollow(self, follow_id):
        social = self.social
        self.submit(lambda: social.unfollow(follow_id), lambda _r: self.reload_all(), status='unfollowing')

    # ---- settings, closing ------------------------------------------------
    def open_settings(self):
        core, settings = self.social.core, self.settings
        config = core.get_config()
        dialog = FormDialog(self.root, 'Settings', [
            ('host', 'Node host (FCP)', True), ('port', 'Node port (FCP)', True),
            ('interval', 'Check for new posts every (seconds, at least 30)', True)],
            {'host': config['host'], 'port': str(config['port']), 'interval': str(settings.check_interval)}, 'Save')
        values = dialog.result
        if not values:
            return
        try:
            port, interval = int(values['port']), int(values['interval'])
        except ValueError:
            messagebox.showwarning('Invalid value', 'The port and the interval must be numbers.', parent=self.root)
            return

        settings.set('check_interval', max(interval, 30))
        settings.save()
        if core.is_connected:
            self.log('settings saved; node host and port can only be changed while disconnected')
        else:
            core.set_config(host=values['host'], port=port)
            core.node.peer_addr, core.node.peer_port = values['host'], port
            self.log('settings saved: node {0}:{1}'.format(values['host'], port))

    def on_close(self):
        self.want_connection = False
        if self.busy and not messagebox.askyesno(
                'Task running', 'A post is still being sent. Quit anyway?\n'
                                'It stays in the list as "NOT SENT" and can be retried.', parent=self.root):
            return
        for logger in self._loggers:
            logger.removeHandler(self._log_handler)
        self.settings.save()
        if self.social is not None and not self.busy and self.social.core.is_connected:
            try:
                self.social.core.disconnect_from_node()
            except Exception:
                pass
        if self.db:
            self.db.close()
        self.root.destroy()



def _apply_icon(root):
    """The icon of the window (Hyphae/assets/icons/social). The app works the same without the menu's package."""
    try:
        from Hyphae import Icon
    except ImportError:
        return
    Icon.apply_icon(root, 'social')


def main():
    root = tk.Tk(className='hyphae-social')                  # the window class (Linux, BSD): the icon in the task bar
    _apply_icon(root)
    XGuard.install()                                              # a closed window must not end the program
    XGuard.watch_windows(root)                                    # ... and an error says which window it was
    App(root)
    root.mainloop()


if __name__ == '__main__':
    main()
