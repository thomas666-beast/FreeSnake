"""
"Me" tab: your profile and the link that others use to follow you.
"""

import tkinter as tk
from tkinter import ttk

from Hsocial.Base.DataBase import MeModel, PostModel
from Hsocial.Base.Protocol import MAX_BIO_CHARS, MAX_NAME_CHARS, ProfileLink

from .Common import FormDialog


class MeTab(ttk.Frame):
    def __init__(self, parent, app):
        super().__init__(parent, padding=12)
        self.app = app
        self.link = ''
        self._build()
        app.add_listener(self.update_buttons)

    def _build(self):
        self.lbl_name = ttk.Label(self, text='', font=('TkDefaultFont', 14, 'bold'))
        self.lbl_name.pack(anchor='w')
        self.lbl_bio = ttk.Label(self, text='', wraplength=860, justify='left')
        self.lbl_bio.pack(anchor='w', pady=(4, 10))
        self.lbl_stats = ttk.Label(self, text='', foreground='#555')
        self.lbl_stats.pack(anchor='w')

        buttons = ttk.Frame(self)
        buttons.pack(anchor='w', pady=10)
        self.btn_create = ttk.Button(buttons, text='Create my profile...', command=self._create)
        self.btn_edit = ttk.Button(buttons, text='Edit profile...', command=self._edit)
        self.btn_publish = ttk.Button(buttons, text='Publish profile again', command=lambda: self.app.republish_profile())
        for button in (self.btn_create, self.btn_edit, self.btn_publish):
            button.pack(side='left', padx=2)

        box = ttk.LabelFrame(self, text='My profile link', padding=8)
        box.pack(fill='x', pady=(6, 0))
        ttk.Label(box, wraplength=860, justify='left', foreground='#555', text=(
            'Give this line to the people who may follow you. It holds no secret, so you may publish it. '
            'Everything you post is public: anybody who has the link can read it.')).pack(anchor='w')
        self.link_text = tk.Text(box, height=4, wrap='char', state='disabled')
        self.link_text.pack(fill='x', pady=6)
        self.btn_copy = ttk.Button(box, text='Copy link', command=self._copy)
        self.btn_copy.pack(anchor='e')
        self.update_buttons()

    def update_buttons(self):
        app = self.app
        ready = app.social is not None and not app.busy
        self.btn_create.config(state='normal' if ready and app.connected and not app.has_profile else 'disabled')
        self.btn_edit.config(state='normal' if ready and app.connected and app.has_profile else 'disabled')
        self.btn_publish.config(state='normal' if ready and app.connected and app.has_profile else 'disabled')
        self.btn_copy.config(state='normal' if self.link else 'disabled')

    def reload(self):
        if self.app.db is None:
            return
        me = MeModel(self.app.db)
        name, pub = me.get('name'), me.get('pub')
        has = bool(name and pub and me.get('prv'))
        self.lbl_name.config(text=name if has else 'No profile yet')
        self.lbl_bio.config(text=(me.get('bio', '') or 'No text about you yet.') if has else
                            'Connect to the node, then create your profile: a name and a few lines about you.')
        counts = PostModel(self.app.db).counts().get(0, (0, 0))
        revision = int(me.get('profile_rev', -1))
        self.lbl_stats.config(text='{0} post{1} published   \u00B7   profile revision {2}'.format(
            counts[0], '' if counts[0] == 1 else 's', revision if revision >= 0 else 'not published yet') if has else '')
        self.link = ProfileLink(name, pub).encode() if has else ''
        self.link_text.config(state='normal')
        self.link_text.delete('1.0', 'end')
        self.link_text.insert('1.0', self.link)
        self.link_text.config(state='disabled')
        self.update_buttons()

    def _create(self):
        dialog = FormDialog(self.app.root, 'Create my profile', [
            ('name', 'Your name ({0} characters at most)'.format(MAX_NAME_CHARS), True),
            ('bio', 'A few lines about you', False, 'long')], None, 'Create',
            intro='People who follow you see this. Use a name that you are happy to be known by: everything '
                  'under this profile is linked together.')
        if dialog.result:
            self.app.create_profile(dialog.result['name'], dialog.result['bio'])

    def _edit(self):
        me = MeModel(self.app.db)
        dialog = FormDialog(self.app.root, 'Edit my profile', [
            ('name', 'Your name', True), ('bio', 'A few lines about you ({0} characters at most)'.format(MAX_BIO_CHARS),
                                          False, 'long')],
            {'name': me.get('name', ''), 'bio': me.get('bio', '')}, 'Save')
        if dialog.result:
            self.app.edit_profile(dialog.result['name'], dialog.result['bio'])

    def _copy(self):
        self.app.root.clipboard_clear()
        self.app.root.clipboard_append(self.link)
        self.app.log('your profile link was copied')
