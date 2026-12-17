"""
"Vault" tab: how your files are doing, the backup of your list, and the settings of the checks.
"""

import tkinter as tk
from tkinter import ttk

from Hdrive.Base.DataBase import ItemModel, SettingModel
from Hdrive.Base.Protocol import human_size

from .Common import FormDialog, TextDialog, human_full


class VaultTab(ttk.Frame):
    def __init__(self, parent, app):
        super().__init__(parent, padding=12)
        self.app = app
        self._build()
        app.add_listener(self.update_buttons)

    def _build(self):
        health = ttk.LabelFrame(self, text='Your files', padding=8)
        health.pack(fill='x')
        self.lbl_stats = ttk.Label(health, text='', justify='left')
        self.lbl_stats.pack(anchor='w')
        ttk.Label(health, wraplength=860, justify='left', foreground='#555', text=(
            'Hyphanet does not promise to keep a file: data that nobody asks for fades away. Checks find out '
            'what is still there, and Repair puts a file there again from your original. Keep your originals '
            'if the files matter, and do not use this as the only copy of anything.')).pack(anchor='w', pady=(6, 0))

        checks = ttk.LabelFrame(self, text='Automatic checks', padding=8)
        checks.pack(fill='x', pady=(10, 0))
        self.auto_var = tk.BooleanVar(value=self.app.settings.get('auto_check') == 'yes')
        ttk.Checkbutton(checks, text='Check files that were not checked for', variable=self.auto_var,
                        command=self._save_checks).grid(row=0, column=0, sticky='w')
        self.days_var = tk.StringVar(value=str(self.app.settings.check_days))
        days = ttk.Spinbox(checks, from_=1, to=365, width=5, textvariable=self.days_var, command=self._save_checks)
        days.grid(row=0, column=1, padx=6)
        days.bind('<FocusOut>', lambda _event: self._save_checks())
        ttk.Label(checks, text='days (a quick check; the program must be open and connected)').grid(row=0, column=2, sticky='w')

        backup = ttk.LabelFrame(self, text='Backup of your list of files', padding=8)
        backup.pack(fill='x', pady=(10, 0))
        ttk.Label(backup, wraplength=860, justify='left', foreground='#555', text=(
            'Only the LIST (names, folders, links) is saved, encrypted with your passphrase, in Hyphanet. With the '
            'restore code and the passphrase you get the list back on another computer. The files themselves '
            'are not copied again: they are in the network as long as it keeps them. Keep the restore code '
            'SECRET (it is the key of your backup) and do not forget the passphrase: nobody can recover it.')).pack(anchor='w')
        buttons = ttk.Frame(backup)
        buttons.pack(anchor='w', pady=6)
        self.btn_backup = ttk.Button(buttons, text='Back up the list now...', command=self._backup)
        self.btn_restore = ttk.Button(buttons, text='Restore a list...', command=self._restore)
        self.btn_code = ttk.Button(buttons, text='Show my restore code', command=self._show_code)
        for button in (self.btn_backup, self.btn_restore, self.btn_code):
            button.pack(side='left', padx=2)
        self.lbl_backup = ttk.Label(backup, text='', foreground='#555')
        self.lbl_backup.pack(anchor='w')

    def _save_checks(self):
        self.app.settings.set('auto_check', 'yes' if self.auto_var.get() else 'no')
        try:
            self.app.settings.set('check_days', max(int(self.days_var.get()), 1))
        except ValueError:
            self.days_var.set(str(self.app.settings.check_days))
        self.app.settings.save()

    def update_buttons(self):
        app = self.app
        online = app.drive is not None and app.connected and app.xfer_ready
        self.btn_backup.config(state='normal' if online else 'disabled')
        self.btn_restore.config(state='normal' if online else 'disabled')
        self.btn_code.config(state='normal' if app.db is not None and self._code() else 'disabled')

    def _code(self):
        if self.app.db is None:
            return ''
        from Hdrive.Base.Protocol import pack_key
        settings = SettingModel(self.app.db)
        if not (settings.get('bk_pub') and settings.get('bk_prv')) or int(settings.get('bk_next', 0)) == 0:
            return ''
        return pack_key(settings.get('bk_pub'), settings.get('bk_prv'), int(settings.get('bk_next')) - 1)

    def reload(self):
        if self.app.db is None:
            return
        stats = ItemModel(self.app.db).stats()
        lines = ['{0} files in the list, {1} in all'.format(stats['n'], human_size(stats['size'])),
                 '{0} inserted into Hyphanet'.format(stats['uploaded'])]
        if stats['failed']:
            lines.append('{0} not uploaded (failed or interrupted): select them in Files and press Upload / Retry'.format(stats['failed']))
        if stats['missing']:
            lines.append('{0} NOT FOUND at the last check: select them in Files and press Repair'.format(stats['missing']))
        if stats['unchecked']:
            lines.append('{0} never checked'.format(stats['unchecked']))
        self.lbl_stats.config(text='\n'.join(lines))
        last = SettingModel(self.app.db).get('bk_last')
        self.lbl_backup.config(text='Last backup: {0}'.format(human_full(last)) if last else 'No backup yet.')
        self.update_buttons()

    def _backup(self):
        dialog = FormDialog(self.app.root, 'Back up the list', [
            ('pass', 'Passphrase (8 characters or more)', True, 'secret'), ('again', 'The same again', True, 'secret')], None, 'Back up',
            intro='The list is encrypted with this passphrase before it leaves your computer.')
        if not dialog.result:
            return
        if dialog.result['pass'] != dialog.result['again']:
            self.app.warn('The two passphrases are not the same.')
            return
        self.app.backup(dialog.result['pass'])

    def _restore(self):
        dialog = FormDialog(self.app.root, 'Restore a list', [
            ('code', 'Restore code', True), ('pass', 'Passphrase', True, 'secret')], None, 'Restore',
            intro='Files and folders of the backup are added to your list. Nothing is overwritten and nothing is '
                  'downloaded. It can take a few minutes: the network is slow.')
        if dialog.result:
            self.app.restore(dialog.result['code'], dialog.result['pass'])

    def _show_code(self):
        code = self._code()
        if code:
            TextDialog(self.app.root, 'Restore code', code, width=70, height=6,
                       intro='KEEP THIS SECRET. With it and your passphrase everybody can read your list of files.')
