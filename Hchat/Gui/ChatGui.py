"""
Hyphae Chat GUI (Tkinter) for the Hchat backend: private messages between friends over Hyphanet.

Run it from the folder that contains Hchat/ :

    python -m Hchat.Gui.ChatGui

How it works
------------
* Tkinter is single threaded. Two worker threads talk to the node, each with its own Chat object
  (and so its own SQLite connection): one sends and manages contacts, the other checks for new
  messages, so a slow check never delays a message you send.
* The workers and the loggers never touch a widget. They put messages on a queue, and the window
  empties that queue every 100 ms (root.after).
* The window reads the database itself (fast) to show contacts and conversations.
* A check runs every 30 seconds (Settings) and right after you connect or import a card.
* When the connection to the node is lost (the reactor stops), it is made again at once and
  after that with growing pauses; checking never stays off until you press Disconnect.
"""

import logging
import queue
import time
import tkinter as tk
from datetime import datetime
from tkinter import messagebox, ttk

from Hchat.Base.Chat import Chat
from Hchat.Base.DataBase import MessageModel, init_db_con
from Hchat.Base.Logger import LOGGER
from Hchat.Base.Protocol import ConnectionLost, now_utc

from .Common import GuiSettings, QueueLogHandler, Worker
from .ContactList import ContactList
from .Conversation import Conversation
from .Dialogs import FormDialog

POLL_MS = 100
KEEPALIVE_MS = 2000
MAX_BACKOFF = 60                # seconds between two reconnects, at most
MAX_LOG_LINES = 500


class App(object):
    def __init__(self, root):
        self.root = root
        self.root.title('Hyphae Chat')
        self.root.geometry('1060x700')
        self.root.minsize(820, 520)

        self.settings = GuiSettings()
        self.ui_queue = queue.Queue()
        self.ops = Worker(self.ui_queue, 'FchatOps')                      # send, contacts, cards
        self.poller = Worker(self.ui_queue, 'FchatPoller', track=False)   # checks for new messages
        self.chat = None
        self.poll_chat = None
        self.db = None                  # the window's own connection (reading, marking as read)
        self.busy = 0
        self.checking = False
        self.pending = {}               # contact name -> messages that are being sent (shown as "sending...")
        self.drafts = {}                # contact name -> text typed but not sent
        self._token = 0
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
        self.submit(lambda: Chat(connect=False), self._on_opened)
        self.root.after(POLL_MS, self._poll)
        self.root.after(self.settings.check_interval * 1000, self._auto_check)
        self.root.after(KEEPALIVE_MS, self._keepalive)

    # ---- window -----------------------------------------------------------
    def _build(self):
        header = ttk.Frame(self.root, padding=(8, 8, 8, 0))
        header.pack(fill='x')
        ttk.Label(header, text='Hyphae Chat', font=('TkDefaultFont', 13, 'bold')).pack(side='left')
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

        paned = ttk.PanedWindow(self.root, orient='horizontal')
        paned.pack(fill='both', expand=True, padx=8, pady=6)
        self.conversation = Conversation(paned, self)
        self.contact_list = ContactList(paned, self, self._contact_selected)
        paned.add(self.contact_list, weight=0)
        paned.add(self.conversation, weight=1)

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
        return self.chat is not None and self.chat.core.is_connected

    def is_active(self):
        """True while one of our windows has the keyboard focus."""
        return self.root.focus_displayof() is not None

    def add_listener(self, callback):
        self._listeners.append(callback)

    def update_state(self):
        busy = self.busy > 0
        ready = self.chat is not None and not busy
        self.btn_connect.config(state='normal' if ready else 'disabled',
                                text='Disconnect' if self.connected else 'Connect')
        self.btn_settings.config(state='normal' if self.chat is not None else 'disabled')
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

    # ---- start ------------------------------------------------------------
    def _on_opened(self, chat):
        self.chat = chat
        self.db = init_db_con()
        self.poller.submit(lambda: Chat(core=chat.core, connect=False), self._on_poller_ready)
        self.contact_list.reload()
        self.update_state()
        if not chat.name:
            self._ask_name()
        else:
            self.lbl_me.config(text='you are {0}'.format(chat.name))

    def _on_poller_ready(self, chat):
        self.poll_chat = chat

    def _ask_name(self):
        dialog = FormDialog(self.root, 'Your name', [('name', 'Your name', True)], ok_text='Save',
                            intro='This name is shown to your contacts. You can change it in Settings.')
        if dialog.result:
            self._set_name(dialog.result['name'])

    def _set_name(self, name):
        chat = self.chat
        self.submit(lambda: chat.set_name(name), lambda _r: self.lbl_me.config(text='you are {0}'.format(name)),
                    status='saving your name')

    # ---- connection and checking ------------------------------------------
    def toggle_connection(self):
        core = self.chat.core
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
        again. Checking for messages never stays off."""
        try:
            if (self.want_connection and self.chat is not None and not self.connected and not self.busy
                    and time.monotonic() >= self._next_reconnect):
                core = self.chat.core
                self.lbl_connection.config(text='reconnecting...', foreground='#c80')
                self.submit(core.reconnect_to_node, lambda _r: self._connected_now(), self._connect_failed,
                            status='connecting again')
        finally:
            self.root.after(KEEPALIVE_MS, self._keepalive)

    def check_now(self):
        if self.poll_chat is None or self.checking:
            return
        if not self.connected:
            self._next_reconnect = 0.0                       # the keepalive reconnects at once
            return
        self.checking = True
        self.lbl_checked.config(text='checking...')
        self.update_state()
        self.poller.submit(self.poll_chat.check, self._checked, self._check_failed)

    def _auto_check(self):
        try:
            self.check_now()
        finally:
            self.root.after(self.settings.check_interval * 1000, self._auto_check)

    def _checked(self, new):
        self.checking = False
        self.lbl_checked.config(text='last check {0}'.format(datetime.now().strftime('%H:%M:%S')))
        if new:
            self.root.bell()
            current = self.conversation.contact['id'] if self.conversation.contact else None
            self.unread_changed()
            if any(message['contact_id'] == current for message in new):
                self.conversation.reload()
            names = {c['id']: c['name'] for c in self.contact_list.contacts.values()}
            who = sorted({names.get(message['contact_id'], '?') for message in new})
            self.lbl_status.config(text='{0} new message{1} from {2}'.format(
                len(new), '' if len(new) == 1 else 's', ', '.join(who)))
        self.update_state()

    def _check_failed(self, error):
        """A failed check is only logged: no window in the way, and the next check comes anyway."""
        self.checking = False
        self.lbl_checked.config(text='check failed, retrying')
        self.log('check failed: {0}: {1}'.format(type(error).__name__, error))
        if isinstance(error, ConnectionLost):
            self._next_reconnect = 0.0
        self.update_state()

    # ---- contacts, sending ------------------------------------------------
    def _contact_selected(self, contact):
        self.conversation.show(contact)

    def send(self, name, text, shown):
        """shown: the lines that the conversation shows as "sending..." until the send ends."""
        chat = self.chat
        self._token += 1
        token = self._token
        self.pending.setdefault(name, []).append({'token': token, 'texts': shown,
                                                  'started': now_utc().isoformat()})
        self.contact_list.reload()                           # the contact shows "sending..." too
        self.submit(lambda: chat.send(name, text), lambda _r: self._sent(name, token),
                    on_error=lambda error: self._send_failed(name, token, error, text),
                    status='sending to ' + name)

    def _drop_pending(self, name, token):
        entries = [e for e in self.pending.get(name, []) if e['token'] != token]
        if entries:
            self.pending[name] = entries
        else:
            self.pending.pop(name, None)

    def _showing(self, name):
        return self.conversation.contact is not None and self.conversation.contact['name'] == name

    def _sent(self, name, token):
        self._drop_pending(name, token)
        self.contact_list.reload()
        if self._showing(name):
            self.conversation.reload()
            self.conversation.entry.focus_set()

    def _send_failed(self, name, token, error, text):
        self._drop_pending(name, token)
        self.contact_list.reload()
        self.show_error(error)
        if self._showing(name):
            self.conversation.reload()
            self.conversation.restore(text)
        else:                                                # another conversation is open: keep it as draft
            self.drafts[name] = text + ('\n' + self.drafts[name] if name in self.drafts else '')

    def unread_changed(self):
        """Contacts list and window title follow the unread messages."""
        self.contact_list.reload()
        total = sum(MessageModel(self.db).unread_counts().values()) if self.db else 0
        self.root.title('({0}) Hyphae Chat'.format(total) if total else 'Hyphae Chat')

    def _focused(self):
        if self.conversation.contact:
            self.conversation.reload()               # what arrived while you were away is marked now

    # ---- settings, closing ------------------------------------------------
    def open_settings(self):
        core, settings = self.chat.core, self.settings
        config = core.get_config()
        dialog = FormDialog(self.root, 'Settings', [
            ('name', 'Your name', True), ('host', 'Node host (FCP)', True), ('port', 'Node port (FCP)', True),
            ('interval', 'Check for messages every (seconds)', True)],
            {'name': self.chat.name or '', 'host': config['host'], 'port': str(config['port']),
             'interval': str(settings.check_interval)}, 'Save')
        values = dialog.result
        if not values:
            return
        try:
            port, interval = int(values['port']), int(values['interval'])
        except ValueError:
            messagebox.showwarning('Invalid value', 'The port and the interval must be numbers.', parent=self.root)
            return

        settings.set('check_interval', max(interval, 15))
        settings.save()
        if values['name'] != self.chat.name:
            self._set_name(values['name'])
        if core.is_connected:
            self.log('settings saved; node host and port can only be changed while disconnected')
        else:
            core.set_config(host=values['host'], port=port)
            core.node.peer_addr, core.node.peer_port = values['host'], port
            self.log('settings saved: node {0}:{1}'.format(values['host'], port))

    def on_close(self):
        self.want_connection = False
        if self.busy and not messagebox.askyesno(
                'Task running', 'A message is still being sent. Quit anyway?', parent=self.root):
            return
        for logger in self._loggers:
            logger.removeHandler(self._log_handler)
        self.settings.save()
        if self.chat is not None and not self.busy and self.chat.core.is_connected:
            try:
                self.chat.core.disconnect_from_node()
            except Exception:
                pass
        if self.db:
            self.db.close()
        self.root.destroy()



def _apply_icon(root):
    """The icon of the window (Hyphae/assets/icons/chat). The app works the same without the menu's package."""
    try:
        from Hyphae import Icon
    except ImportError:
        return
    Icon.apply_icon(root, 'chat')


def main():
    root = tk.Tk(className='hyphae-chat')                  # the window class (Linux, BSD): the icon in the task bar
    _apply_icon(root)
    App(root)
    root.mainloop()


if __name__ == '__main__':
    main()
