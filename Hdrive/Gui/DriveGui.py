"""
Hyphae Drive GUI (Tkinter): a vault of files in Hyphanet, with folders, search, sharing, checks and repair.

Run it from the folder that contains Hdrive/ :

    python -m Hdrive.Gui.DriveGui

How it works
------------
* Tkinter is single threaded. Two worker threads talk to the node, each with its own Drive object (and so its
  own SQLite connection): "ops" does the quick things (folders, names, the list), "transfers" does everything
  that waits for the network, one job after the other: uploads, downloads, checks, repairs, backups.
* The workers never touch a widget. They put messages on a queue, and the window empties that queue every
  100 ms (root.after). The window reads the database itself (fast) to show folders, files and the vault.
* The Transfers tab shows every job; "Stop selected" stops one. A job that fails does not stop the others.
* An upload that was running when the program ended shows as "interrupted": select it and press Upload / Retry.
* When the connection to the node is lost it is made again at once and after that with growing pauses.
* Once in a while (Vault tab, on by default) files that were not checked for 14 days get a quick check.
"""

import logging
import queue
import threading
import time
import tkinter as tk
from datetime import timedelta
from importlib import import_module
from tkinter import messagebox, ttk

from Hdrive.Base.DataBase import ItemModel, init_db_con
from Hdrive.Base.Drive import Cancelled, Drive
from Hdrive.Base.Logger import LOGGER
from Hdrive.Base.Protocol import HEALTH_TEXT, ConnectionLost, now_utc

from .Common import FormDialog, GuiSettings, QueueLogHandler, TextDialog, Worker
from .FilesTab import FilesTab
from .ShareDialog import ShareDialog
from .TransfersTab import TransfersTab
from .VaultTab import VaultTab

BRAND = 'Hyphae Drive'
POLL_MS = 100
KEEPALIVE_MS = 2000
AUTO_CHECK_MS = 10 * 60 * 1000
LIST_REFRESH_MS = 3000
MAX_BACKOFF = 60
MAX_LOG_LINES = 500
MAX_AUTO_CHECKS = 20


def open_drive():
    """The Drive of the first worker. Only this one recovers uploads that were left unfinished."""
    drive = Drive(connect=False)
    drive.recover()
    return drive


def _optional(*names):
    """The first of these modules that can be imported (the menu's XGuard and Icon), or None."""
    for name in names:
        try:
            return import_module(name)
        except Exception:
            continue
    return None


class App(object):
    def __init__(self, root):
        self.root = root
        self.root.title(BRAND)
        self.root.geometry('1100x780')
        self.root.minsize(900, 600)

        self.settings = GuiSettings()
        self.ui_queue = queue.Queue()
        self.ops = Worker(self.ui_queue, 'HdriveOps')                       # the list, folders, sharing
        self.xfer = Worker(self.ui_queue, 'HdriveTransfers', track=False)   # everything that waits for the network
        self.drive = None
        self.drive_x = None
        self.xfer_ready = False
        self.db = None                  # the window's own connection (reading)
        self.busy = 0
        self.jobs = {}                  # id -> job (a dict), in the order they were made
        self._job_seq = 0
        self.want_connection = False    # True from Connect until Disconnect: a lost connection is made again
        self._attempts = 0
        self._next_reconnect = 0.0
        self._listeners = []

        self._build()
        self._attach_logging()
        self.ops.start()
        self.xfer.start()

        self.root.protocol('WM_DELETE_WINDOW', self.on_close)
        self.submit(open_drive, self._on_opened)
        self.root.after(POLL_MS, self._poll)
        self.root.after(KEEPALIVE_MS, self._keepalive)
        self.root.after(60 * 1000, self._auto_check)
        self.root.after(LIST_REFRESH_MS, self._refresh_list)

    # ---- window -----------------------------------------------------------
    def _build(self):
        header = ttk.Frame(self.root, padding=(8, 8, 8, 0))
        header.pack(fill='x')
        ttk.Label(header, text=BRAND, font=('TkDefaultFont', 13, 'bold')).pack(side='left')
        self.btn_settings = ttk.Button(header, text='Settings', command=self.open_settings)
        self.btn_settings.pack(side='right', padx=2)
        self.btn_connect = ttk.Button(header, text='Connect', command=self.toggle_connection)
        self.btn_connect.pack(side='right', padx=2)
        self.lbl_connection = ttk.Label(header, text='not connected', foreground='#a33')
        self.lbl_connection.pack(side='right', padx=10)

        self.notebook = ttk.Notebook(self.root)
        self.notebook.pack(fill='both', expand=True, padx=8, pady=6)
        self.files_tab = FilesTab(self.notebook, self)
        self.transfers_tab = TransfersTab(self.notebook, self)
        self.vault_tab = VaultTab(self.notebook, self)
        self.notebook.add(self.files_tab, text='  Files  ')
        self.notebook.add(self.transfers_tab, text='  Transfers  ')
        self.notebook.add(self.vault_tab, text='  Vault  ')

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
        self.progress = ttk.Progressbar(status, mode='indeterminate', length=140)
        self.progress.pack(side='right', padx=10)
        self.update_state()

    def _attach_logging(self):
        self._log_handler = QueueLogHandler(self.ui_queue)
        self._loggers = [LOGGER, logging.getLogger('FreeSnake'), logging.getLogger('Hyphae')]
        for logger in self._loggers:
            logger.addHandler(self._log_handler)

    # ---- state ------------------------------------------------------------
    @property
    def connected(self):
        return self.drive is not None and self.drive.core.is_connected

    def is_active(self):
        return self.root.focus_displayof() is not None

    def add_listener(self, callback):
        self._listeners.append(callback)

    def active_jobs(self):
        return [job for job in self.jobs.values() if job['status'] in ('queued', 'running')]

    def update_state(self):
        busy = self.busy > 0
        self.btn_connect.config(state='normal' if self.drive is not None and not busy else 'disabled',
                                text='Disconnect' if self.connected else 'Connect')
        self.btn_settings.config(state='normal' if self.drive is not None else 'disabled')
        self.lbl_connection.config(text='connected' if self.connected else 'not connected',
                                   foreground='#2a7' if self.connected else '#a33')
        if busy or self.active_jobs():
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
                if kind == 'job':
                    self._apply_job(*message[1:])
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

    def warn(self, text):
        messagebox.showwarning(BRAND, text, parent=self.root)

    def reload_all(self):
        self.files_tab.reload_folders()
        self.files_tab.reload()
        self.vault_tab.reload()
        self.transfers_tab.reload()

    def _refresh_list(self):
        """While something is running the list shows its progress (it is read from the database)."""
        try:
            if self.db is not None and self.active_jobs():
                self.files_tab.reload()
        finally:
            self.root.after(LIST_REFRESH_MS, self._refresh_list)

    # ---- start ------------------------------------------------------------
    def _on_opened(self, drive):
        self.drive = drive
        self.db = init_db_con()
        self.xfer.submit(lambda: Drive(core=drive.core, connect=False), self._on_xfer_ready)
        self.reload_all()
        self.update_state()

    def _on_xfer_ready(self, drive):
        self.drive_x = drive
        self.xfer_ready = True
        self.update_state()

    # ---- connection -------------------------------------------------------
    def toggle_connection(self):
        core = self.drive.core
        if self.connected:
            self.want_connection = False
            self.submit(core.disconnect_from_node, None, status='disconnecting')
        else:
            self.want_connection = True
            self._attempts, self._next_reconnect = 0, 0.0
            self.submit(core.reconnect_to_node, lambda _r: self._connected_now(), self._connect_failed, status='connecting')

    def _connected_now(self):
        self._attempts = 0
        self.log('connected to the node')

    def _connect_failed(self, error):
        self._attempts += 1
        self._next_reconnect = time.monotonic() + min(5 * 2 ** (self._attempts - 1), MAX_BACKOFF)
        self.log('could not connect ({0}); trying again in {1} s'.format(error, int(self._next_reconnect - time.monotonic())))

    def _keepalive(self):
        """Every 2 seconds: when the connection to the node was lost, make it again."""
        try:
            if (self.want_connection and self.drive is not None and not self.connected and not self.busy
                    and time.monotonic() >= self._next_reconnect):
                core = self.drive.core
                self.lbl_connection.config(text='reconnecting...', foreground='#c80')
                self.submit(core.reconnect_to_node, lambda _r: self._connected_now(), self._connect_failed,
                            status='connecting again')
        finally:
            self.root.after(KEEPALIVE_MS, self._keepalive)

    # ---- jobs (everything that waits for the network) ---------------------
    def queue_job(self, kind, name, func, item_id=None, describe=None, after=None, on_fail=None):
        """func(progress, cancel) runs on the transfers worker. describe(result) -> text for the list;
        after(result) runs in the window when it worked, on_fail(error) when it did not."""
        if not self.xfer_ready:
            raise RuntimeError('not ready yet')
        self._job_seq += 1
        job_id = self._job_seq
        job = {'id': job_id, 'kind': kind, 'name': name, 'status': 'queued', 'percent': 0.0, 'text': 'waiting',
               'cancel': threading.Event(), 'item_id': item_id}
        self.jobs[job_id] = job

        def progress(percent, text):
            self.ui_queue.put(('job', job_id, None, percent, text))

        def task():
            if job['cancel'].is_set():
                raise Cancelled('stopped before it started')
            self.ui_queue.put(('job', job_id, 'running', 0.0, ''))
            return func(progress, job['cancel'])

        def done(result):
            job.update(status='done', percent=100.0, text=describe(result) if describe else 'done')
            if after is not None:
                after(result)
            self._job_changed()

        def failed(error):
            if isinstance(error, Cancelled):
                job.update(status='cancelled', text=str(error))
            else:
                job.update(status='failed', text=str(error)[:300])
                self.log('{0} of {1} failed: {2}'.format(kind, name, error))
                if isinstance(error, ConnectionLost):
                    self._next_reconnect = 0.0
            if on_fail is not None:
                on_fail(error)
            self._job_changed()

        self.xfer.submit(task, done, failed)
        self.transfers_tab.reload()
        self.update_state()
        return job_id

    def _apply_job(self, job_id, status, percent, text):
        job = self.jobs.get(job_id)
        if job is None or job['status'] in ('done', 'failed', 'cancelled'):
            return
        if status:
            job['status'] = status
            self.files_tab.reload()
        job['percent'] = percent
        if text:
            job['text'] = text
        self.transfers_tab.reload()

    def _job_changed(self):
        self.files_tab.reload()
        self.vault_tab.reload()
        self.transfers_tab.reload()
        self.update_state()

    def cancel_job(self, job_id):
        job = self.jobs.get(job_id)
        if job and job['status'] in ('queued', 'running'):
            job['cancel'].set()
            if job['status'] == 'queued':
                job.update(status='cancelled', text='stopped before it started')
            self.transfers_tab.reload()

    def clear_jobs(self):
        for job_id in [i for i, job in self.jobs.items() if job['status'] in ('done', 'failed', 'cancelled')]:
            del self.jobs[job_id]
        self.transfers_tab.reload()
        self.update_state()

    def _has_job_for(self, item_id):
        return any(job['item_id'] == item_id for job in self.active_jobs())

    # ---- files ------------------------------------------------------------
    def add_files(self, paths, folder_id, upload):
        drive = self.drive
        self.submit(lambda: drive.add_files(paths, folder_id), lambda ids: self._added(ids, 0, upload), status='adding files')

    def add_folder(self, path, folder_id, upload):
        drive = self.drive
        self.submit(lambda: drive.add_folder(path, folder_id), lambda result: self._added(result[0], result[1], upload),
                    status='reading the folder')

    def _added(self, ids, skipped, upload):
        self.log('{0} file{1} added to the list{2}'.format(len(ids), '' if len(ids) == 1 else 's',
                                                          ' ({0} skipped: links or unreadable)'.format(skipped) if skipped else ''))
        self.reload_all()
        if ids and upload and self.connected and self.xfer_ready:
            self.upload_items(ids)
        elif ids and upload:
            self.log('not connected: connect, then select the files and press Upload / Retry')

    def upload_items(self, item_ids):
        drive = self.drive_x
        for item_id in item_ids:
            row = ItemModel(self.db).get(item_id)
            if row is None or self._has_job_for(item_id):
                continue
            self.queue_job('upload', row['name'], lambda progress, cancel, i=item_id: drive.upload(i, progress, cancel),
                           item_id=item_id, describe=lambda _r: 'inserted')

    def download_items(self, item_ids, directory):
        drive = self.drive_x
        for item_id in item_ids:
            row = ItemModel(self.db).get(item_id)
            if row is None or not row['uri']:
                continue
            self.queue_job('download', row['name'], lambda progress, cancel, i=item_id: drive.download(i, directory, progress, cancel),
                           describe=lambda result: 'saved as {0}{1}'.format(
                               result[0].name, ' (fingerprint matches)' if result[1] else ''))

    def check_items(self, item_ids, mode):
        drive = self.drive_x
        for item_id in item_ids:
            row = ItemModel(self.db).get(item_id)
            if row is None or self._has_job_for(item_id):
                continue
            self.queue_job('{0} check'.format(mode), row['name'], lambda progress, cancel, i=item_id: drive.check(i, mode, progress, cancel),
                           item_id=item_id, describe=lambda result: '{0}: {1}'.format(HEALTH_TEXT.get(result['health'], result['health']),
                                                                                       result['health_note']))

    def repair_items(self, item_ids):
        drive = self.drive_x
        for item_id in item_ids:
            row = ItemModel(self.db).get(item_id)
            if row is None or self._has_job_for(item_id):
                continue
            self.queue_job('repair', row['name'], lambda progress, cancel, i=item_id: drive.repair(i, progress, cancel),
                           item_id=item_id, describe=lambda result: result['health_note'])

    def rename_item(self, item_id, name):
        drive = self.drive
        self.submit(lambda: drive.rename_item(item_id, name), lambda _r: self.reload_all())

    def set_note(self, item_id, note):
        drive = self.drive
        self.submit(lambda: drive.set_note(item_id, note), lambda _r: self.reload_all())

    def move_items(self, item_ids, folder_id):
        drive = self.drive
        self.submit(lambda: drive.move_items(item_ids, folder_id), lambda _r: self.reload_all())

    def remove_items(self, item_ids):
        drive = self.drive
        self.submit(lambda: drive.remove_items(item_ids), lambda _r: self.reload_all())

    # ---- folders ----------------------------------------------------------
    def create_folder(self, parent_id, name):
        drive = self.drive
        self.submit(lambda: drive.create_folder(parent_id, name), lambda row: self._folder_made(row))

    def _folder_made(self, row):
        self.files_tab.folder_id = row['id']
        self.reload_all()

    def rename_folder(self, folder_id, name):
        drive = self.drive
        self.submit(lambda: drive.rename_folder(folder_id, name), lambda _r: self.reload_all())

    def delete_folder(self, folder_id):
        drive = self.drive
        self.submit(lambda: drive.delete_folder(folder_id), lambda _r: self._folder_deleted())

    def _folder_deleted(self):
        self.files_tab.folder_id = 0
        self.reload_all()

    # ---- sharing ----------------------------------------------------------
    def share(self, item_ids, folder_id):
        drive = self.drive

        def make():
            code, count, skipped = drive.make_share_code(item_ids, folder_id)
            links, _skipped = drive.links_text(item_ids, folder_id)
            name = drive.folders.get(folder_id)['name'] if folder_id else 'selected files'
            return code, links, count, skipped, name

        self.submit(make, lambda result: ShareDialog(self.root, self, result[0], result[1], result[2], result[3], result[4]),
                    status='preparing the share')

    def publish_share(self, code, callback):
        drive = self.drive_x
        self.queue_job('share', 'short code', lambda progress, cancel: drive.publish_share(code),
                       describe=lambda short: 'short code made', after=callback, on_fail=lambda _error: callback(None))

    def import_share(self, text):
        drive = self.drive_x
        self.queue_job('import', 'share', lambda progress, cancel: drive.import_share(text),
                       describe=lambda result: '{0} added, {1} were there already'.format(result[1], result[2]),
                       after=self._imported)

    def _imported(self, result):
        self.files_tab.folder_id = result[0]
        self.reload_all()
        self.log('share imported: {0} files added; nothing was downloaded'.format(result[1]))

    # ---- backup -----------------------------------------------------------
    def backup(self, passphrase):
        drive = self.drive_x
        self.queue_job('backup', 'the list', lambda progress, cancel: drive.backup_index(passphrase),
                       describe=lambda _r: 'saved', after=self._backed_up)

    def _backed_up(self, code):
        self.vault_tab.reload()
        TextDialog(self.root, 'Restore code', code, width=70, height=6,
                   intro='The list is saved. THIS IS THE RESTORE CODE: keep it secret and keep it safe (a password '
                         'manager). With it and your passphrase you can restore the list on another computer.')

    def restore(self, code, passphrase):
        drive = self.drive_x
        self.queue_job('restore', 'the list', lambda progress, cancel: drive.restore_index(code, passphrase),
                       describe=lambda result: '{0} files added, {1} were there already'.format(result[0], result[1]),
                       after=lambda result: (self.reload_all(), messagebox.showinfo(
                           BRAND, '{0} files were added to your list, {1} were there already.\n\nNothing was downloaded.'.format(
                               result[0], result[1]), parent=self.root)))

    # ---- automatic checks -------------------------------------------------
    def _auto_check(self):
        try:
            if (self.settings.get('auto_check') == 'yes' and self.db is not None and self.connected and self.xfer_ready
                    and not self.active_jobs()):
                due = ItemModel(self.db).due_for_check(
                    (now_utc() - timedelta(days=self.settings.check_days)).isoformat(), MAX_AUTO_CHECKS)
                if due:
                    self.log('automatic check of {0} file{1}'.format(len(due), '' if len(due) == 1 else 's'))
                    self.check_items([row['id'] for row in due], 'quick')
        finally:
            self.root.after(AUTO_CHECK_MS, self._auto_check)

    # ---- settings, closing ------------------------------------------------
    def open_settings(self):
        core = self.drive.core
        config = core.get_config()
        dialog = FormDialog(self.root, 'Settings', [('host', 'Node host (FCP)', True), ('port', 'Node port (FCP)', True)],
                            {'host': config['host'], 'port': str(config['port'])}, 'Save')
        values = dialog.result
        if not values:
            return
        try:
            port = int(values['port'])
        except ValueError:
            messagebox.showwarning('Invalid value', 'The port must be a number.', parent=self.root)
            return
        if core.is_connected:
            self.log('node host and port can only be changed while disconnected')
        else:
            core.set_config(host=values['host'], port=port)
            core.node.peer_addr, core.node.peer_port = values['host'], port
            self.log('settings saved: node {0}:{1}'.format(values['host'], port))

    def on_close(self):
        self.want_connection = False
        active = self.active_jobs()
        if (active or self.busy) and not messagebox.askyesno(
                'Jobs are running', '{0} job{1} still running or waiting. Quit anyway?\n\nUploads that were running show as '
                '"interrupted" next time: press Upload / Retry.'.format(len(active), '' if len(active) == 1 else 's'), parent=self.root):
            return
        for logger in self._loggers:
            logger.removeHandler(self._log_handler)
        self.settings.save()
        if self.drive is not None and not self.busy and self.drive.core.is_connected:
            try:
                self.drive.core.disconnect_from_node()
            except Exception:
                pass
        if self.db:
            self.db.close()
        self.root.destroy()


def main():
    root = tk.Tk(className='hyphae-drive')                  # the window class (Linux, BSD): the icon in the task bar
    guard = _optional('Hdrive.Gui.XGuard', 'Hyphae.XGuard', 'Fhub.XGuard')
    if guard is not None:
        guard.install()                                           # a closed window must not end the program
        guard.watch_windows(root)                                 # ... and an error says which window it was
    icon = _optional('Hyphae.Icon', 'Fhub.Icon')
    if icon is not None:
        icon.apply_icon(root, 'drive')
    App(root)
    root.mainloop()


if __name__ == '__main__':
    main()
