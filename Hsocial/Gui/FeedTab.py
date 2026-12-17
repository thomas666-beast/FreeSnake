"""
"Feed" tab: write a post, and read the posts of the people you follow.
"""

import tkinter as tk
from tkinter import messagebox, ttk

from Hsocial.Base.DataBase import PostModel
from Hsocial.Base.Protocol import SocialError, bytes_left, check_ref

from .Common import FormDialog, excerpt, human_full, human_short

EVERYONE = 'Everyone'
ME = 'Me'


class FeedTab(ttk.Frame):
    def __init__(self, parent, app):
        super().__init__(parent, padding=(0, 6))
        self.app = app
        self.shared = ('', '')           # the title that the post in the editor shares
        self.rows = {}                   # iid -> row of the list
        self.authors = {EVERYONE: None, ME: 0}
        self._search_job = None
        self._build()
        app.add_listener(self.update_buttons)

    # ---- widgets ----------------------------------------------------------
    def _build(self):
        composer = ttk.LabelFrame(self, text='New post', padding=6)
        composer.pack(fill='x')
        self.editor = tk.Text(composer, height=4, wrap='word', undo=True)
        self.editor.pack(fill='x')
        self.editor.bind('<KeyRelease>', lambda _event: self._changed())
        self.editor.bind('<Control-Return>', lambda _event: self._post_now() or 'break')
        line = ttk.Frame(composer)
        line.pack(fill='x', pady=(6, 0))
        self.lbl_left = ttk.Label(line, text='')
        self.lbl_left.pack(side='left')
        self.lbl_shared = ttk.Label(line, text='', foreground='#246')
        self.lbl_shared.pack(side='left', padx=12)
        self.btn_post = ttk.Button(line, text='Post  (Ctrl+Enter)', command=self._post_now)
        self.btn_post.pack(side='right')
        self.btn_unshare = ttk.Button(line, text='Remove title', command=self._unshare)
        self.btn_unshare.pack(side='right', padx=6)
        self.btn_share = ttk.Button(line, text='Share a title...', command=self._share)
        self.btn_share.pack(side='right')

        filters = ttk.Frame(self)
        filters.pack(fill='x', pady=(8, 4))
        ttk.Label(filters, text='Show').pack(side='left')
        self.author_var = tk.StringVar(value=EVERYONE)
        self.author_box = ttk.Combobox(filters, state='readonly', width=22, textvariable=self.author_var,
                                       values=[EVERYONE, ME])
        self.author_box.pack(side='left', padx=6)
        self.author_box.bind('<<ComboboxSelected>>', lambda _event: self.reload())
        ttk.Label(filters, text='Search').pack(side='left', padx=(10, 0))
        self.search_var = tk.StringVar()
        self.search_var.trace_add('write', lambda *_args: self._search_changed())
        ttk.Entry(filters, textvariable=self.search_var, width=26).pack(side='left', padx=6)
        self.unread_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(filters, text='Unread only', variable=self.unread_var, command=self.reload).pack(side='left', padx=8)
        self.btn_read = ttk.Button(filters, text='Mark all as read', command=self._mark_all_read)
        self.btn_read.pack(side='right')

        table = ttk.Frame(self)
        table.pack(fill='both', expand=True)
        self.tree = ttk.Treeview(table, columns=('when', 'author', 'text'), show='headings', selectmode='browse', height=10)
        for key, title, width, stretch in (('when', 'When', 120, False), ('author', 'Who', 130, False),
                                           ('text', 'Post', 560, True)):
            self.tree.heading(key, text=title)
            self.tree.column(key, width=width, stretch=stretch, anchor='w')
        self.tree.tag_configure('unread', font=('TkDefaultFont', 9, 'bold'))
        self.tree.tag_configure('sending', foreground='#c80')
        self.tree.tag_configure('failed', foreground='#a33')
        scroll = ttk.Scrollbar(table, orient='vertical', command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        self.tree.pack(side='left', fill='both', expand=True)
        scroll.pack(side='right', fill='y')
        self.tree.bind('<<TreeviewSelect>>', lambda _event: self._on_select())

        detail = ttk.Frame(self)
        detail.pack(fill='x', pady=(6, 0))
        self.detail = tk.Text(detail, height=7, wrap='word', state='disabled')
        self.detail.pack(fill='x')
        buttons = ttk.Frame(detail)
        buttons.pack(fill='x', pady=(4, 0))
        self.btn_copy_ref = ttk.Button(buttons, text='Copy shared link', command=self._copy_shared)
        self.btn_retry = ttk.Button(buttons, text='Retry', command=self._retry)
        self.btn_discard = ttk.Button(buttons, text='Discard', command=self._discard)
        for button in (self.btn_copy_ref, self.btn_retry, self.btn_discard):
            button.pack(side='left', padx=2)
        self._changed()

    def update_buttons(self):
        app = self.app
        text = self.editor.get('1.0', 'end').strip()
        left = bytes_left(text, *self.shared)
        can_post = (app.connected and app.has_profile and not app.busy and (text or self.shared[0]) and left >= 0)
        self.btn_post.config(state='normal' if can_post else 'disabled')
        self.btn_share.config(state='normal' if app.has_profile else 'disabled')
        self.btn_unshare.config(state='normal' if self.shared[0] else 'disabled')
        row = self._row()
        mine_unsent = bool(row and row['author_id'] == 0 and row['state'] != 'sent')
        self.btn_retry.config(state='normal' if mine_unsent and row['state'] == 'failed' and app.connected and not app.busy
                              else 'disabled')
        self.btn_discard.config(state='normal' if mine_unsent and row['state'] == 'failed' and not app.busy else 'disabled')
        self.btn_copy_ref.config(state='normal' if row and row['ref_uri'] else 'disabled')

    # ---- writing ----------------------------------------------------------
    def _changed(self):
        text = self.editor.get('1.0', 'end').strip()
        left = bytes_left(text, *self.shared)
        self.lbl_left.config(text='{0} bytes left'.format(left) if left >= 0 else '{0} bytes too many'.format(-left),
                             foreground='#555' if left >= 0 else '#a33')
        self.update_buttons()

    def _share(self):
        dialog = FormDialog(self.app.root, 'Share a title', [
            ('uri', 'Link of the title', True), ('title', 'Name of the title', True)],
            {'uri': self.shared[0], 'title': self.shared[1]}, 'Share',
            intro='A link of a Hyphae Tube video, a Hyphae Movie title or a freesite (SSK@... or CHK@...). '
                  'The people who follow you see its name and can copy the link.')
        if not dialog.result:
            return
        try:
            self.shared = check_ref(dialog.result['uri'], dialog.result['title'])
        except SocialError as error:
            messagebox.showwarning('Share a title', str(error), parent=self.app.root)
            return
        self.lbl_shared.config(text='shares: {0}'.format(self.shared[1]))
        self._changed()

    def _unshare(self):
        self.shared = ('', '')
        self.lbl_shared.config(text='')
        self._changed()

    def _post_now(self):
        if str(self.btn_post.cget('state')) == 'disabled':
            return
        text = self.editor.get('1.0', 'end').strip()
        shared = self.shared
        self.app.publish_post(text, shared[0], shared[1], self._posted)

    def _posted(self):
        """The post is saved (and being sent): the editor is free again."""
        self.editor.delete('1.0', 'end')
        self._unshare()
        self.editor.focus_set()

    # ---- list -------------------------------------------------------------
    def set_authors(self, names_and_ids):
        """names_and_ids: [(name, id)] of the people you follow."""
        self.authors = {EVERYONE: None, ME: 0}
        for name, follow_id in names_and_ids:
            self.authors[name] = follow_id
        current = self.author_var.get()
        self.author_box.config(values=list(self.authors))
        if current not in self.authors:
            self.author_var.set(EVERYONE)

    def _search_changed(self):
        if self._search_job is not None:
            self.after_cancel(self._search_job)
        self._search_job = self.after(300, self._run_search)

    def _run_search(self):
        self._search_job = None
        self.reload()

    def reload(self):
        if self.app.db is None:
            return
        selected = self.tree.selection()
        rows = PostModel(self.app.db).select(self.authors.get(self.author_var.get()), self.search_var.get(),
                                             self.unread_var.get())
        self.tree.delete(*self.tree.get_children())
        self.rows = {}
        for row in rows:
            iid = str(row['id'])
            self.rows[iid] = row
            text = excerpt(row['text']) if row['text'] else ''
            if row['ref_uri']:
                text = (text + '   ' if text else '') + '\u25B6 ' + row['ref_title']
            if row['state'] == 'sending':
                text += '   (sending...)'
            elif row['state'] == 'failed':
                text += '   (NOT SENT: select it, then Retry or Discard)'
            tags = []
            if not row['is_read']:
                tags.append('unread')
            if row['state'] != 'sent':
                tags.append(row['state'])
            self.tree.insert('', 'end', iid=iid, tags=tags, values=(
                human_short(row['date']), row['author_name'], text))
        if selected and selected[0] in self.rows:
            self.tree.selection_set(selected[0])
        else:
            self._show(None)
        self.update_buttons()

    def _row(self):
        selection = self.tree.selection()
        return self.rows.get(selection[0]) if selection else None

    def _on_select(self):
        row = self._row()
        self._show(row)
        if row is not None and not row['is_read'] and self.app.is_active():
            PostModel(self.app.db).mark_post_read(row['id'])
            self.tree.item(str(row['id']), tags=[tag for tag in self.tree.item(str(row['id']), 'tags') if tag != 'unread'])
            self.app.unread_changed()
        self.update_buttons()

    def _show(self, row):
        self.detail.config(state='normal')
        self.detail.delete('1.0', 'end')
        if row is not None:
            self.detail.insert('end', '{0}   \u00B7   {1}\n\n'.format(row['author_name'], human_full(row['date'])))
            if row['text']:
                self.detail.insert('end', row['text'] + '\n')
            if row['ref_uri']:
                self.detail.insert('end', '\nShared title: {0}\n{1}\n'.format(row['ref_title'], row['ref_uri']))
            if row['state'] == 'failed':
                self.detail.insert('end', '\nThis post was not sent. Retry sends it again, Discard removes it.\n')
            elif row['state'] == 'sending':
                self.detail.insert('end', '\nSending...\n')
        self.detail.config(state='disabled')

    # ---- buttons ----------------------------------------------------------
    def _mark_all_read(self):
        author = self.authors.get(self.author_var.get())
        PostModel(self.app.db).mark_read(author)
        self.app.unread_changed()
        self.reload()

    def _copy_shared(self):
        row = self._row()
        if row and row['ref_uri']:
            self.app.root.clipboard_clear()
            self.app.root.clipboard_append(row['ref_uri'])
            self.app.log('link copied: {0}'.format(row['ref_title']))

    def _retry(self):
        row = self._row()
        if row:
            self.app.retry_post(row['id'])

    def _discard(self):
        row = self._row()
        if row and messagebox.askyesno('Discard', 'Remove this post that was not sent?', parent=self.app.root):
            self.app.discard_post(row['id'])
