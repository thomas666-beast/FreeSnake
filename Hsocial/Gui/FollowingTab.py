"""
"Following" tab: the people you follow.
"""

import tkinter as tk
from tkinter import messagebox, ttk

from Hsocial.Base.DataBase import FollowModel, PostModel
from Hsocial.Base.Protocol import ProfileLink

from .Common import FormDialog, LinkDialog, human_short


class FollowingTab(ttk.Frame):
    COLUMNS = (('name', 'Name', 170), ('peer', 'Calls itself', 150), ('posts', 'Posts', 60), ('unread', 'Unread', 60),
               ('checked', 'Last checked', 130), ('profile', 'Profile', 60))

    def __init__(self, parent, app):
        super().__init__(parent, padding=(0, 6))
        self.app = app
        self.rows = {}
        self._build()
        app.add_listener(self.update_buttons)

    def _build(self):
        toolbar = ttk.Frame(self)
        toolbar.pack(fill='x', pady=(0, 4))
        self.btn_follow = ttk.Button(toolbar, text='Follow...', command=self._follow)
        self.btn_unfollow = ttk.Button(toolbar, text='Unfollow', command=self._unfollow)
        self.btn_link = ttk.Button(toolbar, text='Show link', command=self._show_link)
        self.btn_check = ttk.Button(toolbar, text='Check now', command=lambda: self.app.check_now())
        for button in (self.btn_follow, self.btn_unfollow, self.btn_link):
            button.pack(side='left', padx=2)
        self.btn_check.pack(side='right', padx=2)

        ttk.Label(self, foreground='#555', wraplength=900, justify='left', text=(
            'You only see the people you follow here. Ask a person for the profile link of his Hyphae Social '
            '(Me tab), in a way you trust: a name is not proof of who somebody is.')).pack(fill='x', pady=(0, 6))

        table = ttk.Frame(self)
        table.pack(fill='both', expand=True)
        self.tree = ttk.Treeview(table, columns=[c[0] for c in self.COLUMNS], show='headings', selectmode='browse', height=10)
        for key, title, width in self.COLUMNS:
            self.tree.heading(key, text=title)
            self.tree.column(key, width=width, anchor='w' if key in ('name', 'peer') else 'center')
        scroll = ttk.Scrollbar(table, orient='vertical', command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        self.tree.pack(side='left', fill='both', expand=True)
        scroll.pack(side='right', fill='y')
        self.tree.bind('<<TreeviewSelect>>', lambda _event: self._on_select())

        self.lbl_bio = ttk.Label(self, text='', foreground='#333', wraplength=900, justify='left')
        self.lbl_bio.pack(fill='x', pady=(6, 0))
        self.update_buttons()

    def update_buttons(self):
        app = self.app
        ready = app.social is not None and not app.busy
        has = self._row() is not None
        self.btn_follow.config(state='normal' if ready else 'disabled')
        self.btn_unfollow.config(state='normal' if ready and has else 'disabled')
        self.btn_link.config(state='normal' if has else 'disabled')
        self.btn_check.config(state='normal' if app.connected and not app.checking else 'disabled')

    def reload(self):
        if self.app.db is None:
            return
        selected = self.tree.selection()
        counts = PostModel(self.app.db).counts()
        rows = FollowModel(self.app.db).select_all()
        self.tree.delete(*self.tree.get_children())
        self.rows = {}
        for row in rows:
            iid = str(row['id'])
            self.rows[iid] = row
            total, unread = counts.get(row['id'], (0, 0))
            peer = row['peer_name'] if row['peer_name'] and row['peer_name'] != row['name'] else ''
            self.tree.insert('', 'end', iid=iid, values=(
                row['name'], peer, total, unread or '', human_short(row['last_checked']) or 'not yet',
                'rev {0}'.format(row['profile_rev']) if row['profile_rev'] >= 0 else '-'))
        if selected and selected[0] in self.rows:
            self.tree.selection_set(selected[0])
        self._on_select()
        self.app.feed_tab.set_authors([(row['name'], row['id']) for row in rows])

    def _row(self):
        selection = self.tree.selection()
        return self.rows.get(selection[0]) if selection else None

    def _on_select(self):
        row = self._row()
        self.lbl_bio.config(text=(row['bio'] or 'No text about this person yet.') if row else '')
        self.update_buttons()

    def _follow(self):
        dialog = FormDialog(self.app.root, 'Follow somebody', [
            ('link', 'Profile link', True), ('alias', 'Name to show (optional)', False)], None, 'Follow',
            intro='Paste the profile link that the person gave you (it starts with fsocial1:).')
        if dialog.result:
            self.app.follow(dialog.result['link'], dialog.result['alias'] or None)

    def _unfollow(self):
        row = self._row()
        if row and messagebox.askyesno(
                'Unfollow', 'Stop following {0} and remove the posts that you have received from him?'.format(row['name']),
                parent=self.app.root):
            self.app.unfollow(row['id'])

    def _show_link(self):
        row = self._row()
        if row:
            LinkDialog(self.app.root, 'Profile link of {0}'.format(row['name']),
                       'The profile link of {0}. You may pass it on: it holds no secret.'.format(row['name']),
                       ProfileLink(row['name'], row['pub']).encode())
