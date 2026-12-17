"""
"My videos" tab: the videos you publish.
"""

import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk

from Htube.Base.Core import DB_FILENAME
from Htube.Base.DataBase import PAGE_SIZE, VideoModel

from .Common import human_date, human_size, open_readonly
from .Dialogs import VideoDialog


class VideoTab(ttk.Frame):
    COLUMNS = (('title', 'Title', 250), ('name', 'Name', 140), ('version', 'Version', 65),
               ('uploaded', 'Uploaded', 75), ('size', 'Size', 90), ('published', 'Published', 130))

    def __init__(self, parent, app):
        super().__init__(parent, padding=(0, 6))
        self.app = app
        self.page = 1
        self.rows = {}                  # identifier -> dict of the video table
        self.has_next = False
        self._model = None              # read-only: the list works while an upload keeps the worker busy
        self._search_job = None
        self._build()
        app.add_listener(self.update_buttons)

    # ---- widgets ----------------------------------------------------------
    def _build(self):
        toolbar = ttk.Frame(self)
        toolbar.pack(fill='x', pady=(0, 4))
        self.btn_new = ttk.Button(toolbar, text='New video', command=self.new_video)
        self.btn_update = ttk.Button(toolbar, text='Update', command=self.update_video)
        self.btn_watch = ttk.Button(toolbar, text='Watch', command=self.watch)
        self.btn_copy = ttk.Button(toolbar, text='Copy public URI', command=self.copy_uri)
        self.btn_delete = ttk.Button(toolbar, text='Delete', command=self.delete_video)
        self.btn_refresh = ttk.Button(toolbar, text='Refresh', command=self.refresh)
        for button in (self.btn_new, self.btn_update, self.btn_watch, self.btn_copy, self.btn_delete):
            button.pack(side='left', padx=2)
        self.btn_refresh.pack(side='right', padx=2)

        search = ttk.Frame(self)
        search.pack(fill='x', pady=(0, 4))
        ttk.Label(search, text='Search').pack(side='left')
        self.query_var = tk.StringVar()
        self.query_var.trace_add('write', lambda *_args: self._query_changed())
        entry = ttk.Entry(search, textvariable=self.query_var, width=40)
        entry.pack(side='left', padx=6)
        entry.bind('<Escape>', lambda _event: self.query_var.set(''))
        ttk.Button(search, text='Clear', command=lambda: self.query_var.set('')).pack(side='left')
        self.lbl_search = ttk.Label(search, text='title, name, description or date (e.g. 2026-12)',
                                    foreground='#777')
        self.lbl_search.pack(side='left', padx=10)

        table = ttk.Frame(self)
        table.pack(fill='both', expand=True)
        self.tree = ttk.Treeview(table, columns=[c[0] for c in self.COLUMNS], show='headings',
                                 selectmode='browse', height=8)
        for key, title, width in self.COLUMNS:
            self.tree.heading(key, text=title)
            self.tree.column(key, width=width, anchor='w' if key in ('title', 'name') else 'center')
        scroll = ttk.Scrollbar(table, orient='vertical', command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        self.tree.pack(side='left', fill='both', expand=True)
        scroll.pack(side='right', fill='y')
        self.tree.bind('<<TreeviewSelect>>', lambda _event: self._on_select())
        self.tree.bind('<Double-1>', lambda _event: self.watch())

        pager = ttk.Frame(self)
        pager.pack(fill='x', pady=(4, 0))
        self.btn_prev = ttk.Button(pager, text='<', width=3, command=lambda: self.change_page(-1))
        self.btn_next = ttk.Button(pager, text='>', width=3, command=lambda: self.change_page(1))
        self.lbl_page = ttk.Label(pager, text='page 1')
        self.btn_prev.pack(side='left')
        self.lbl_page.pack(side='left', padx=8)
        self.btn_next.pack(side='left')
        self.lbl_details = ttk.Label(pager, text='', foreground='#555', wraplength=720)
        self.lbl_details.pack(side='left', padx=16)
        self.update_buttons()

    def update_buttons(self):
        app = self.app
        ready = app.tube is not None and not app.busy
        row = self.selected() if hasattr(self, 'rows') else None
        uploaded = bool(row and row['is_uploaded'])
        playable = bool(row and (uploaded or Path(row['path']).is_file()))

        def state(enabled):
            return 'normal' if enabled else 'disabled'

        self.btn_new.config(state=state(ready and app.connected))
        self.btn_update.config(state=state(ready and app.connected and uploaded))
        self.btn_watch.config(state=state(playable))
        self.btn_copy.config(state=state(uploaded))
        self.btn_delete.config(state=state(ready and row is not None))
        listed = app.tube is not None           # listing needs no worker
        self.btn_refresh.config(state=state(listed))
        self.btn_prev.config(state=state(listed and self.page > 1))
        self.btn_next.config(state=state(listed and self.has_next))

    # ---- list -------------------------------------------------------------
    def _videos(self):
        if self._model is None:
            connection = open_readonly(DB_FILENAME)
            self._model = VideoModel(connection) if connection else None
        return self._model

    def refresh(self):
        model = self._videos()
        query = self.query_var.get().strip()
        rows = [dict(row) for row in model.select_all(self.page, query)] if model else []
        self._show_rows(rows)
        if query:
            self.lbl_search.config(text='{0} on this page'.format(
                '{0} match{1}'.format(len(rows), '' if len(rows) == 1 else 'es') if rows else 'no match'))
        else:
            self.lbl_search.config(text='title, name, description or date (e.g. 2026-12)')

    def _query_changed(self):
        """Wait until the typing pauses, then search from the first page."""
        if self._search_job is not None:
            self.after_cancel(self._search_job)
        self._search_job = self.after(300, self._run_search)

    def _run_search(self):
        self._search_job = None
        self.page = 1
        self.refresh()

    def _show_rows(self, rows):
        selected = self.tree.selection()
        self.tree.delete(*self.tree.get_children())
        self.rows = {row['identifier']: row for row in rows}
        for row in rows:
            self.tree.insert('', 'end', iid=row['identifier'], values=(
                row['title'], row['name'], row['version'], 'yes' if row['is_uploaded'] else 'no',
                human_size(row['size']), human_date(row['published_at'])))
        for iid in selected:
            if iid in self.rows:
                self.tree.selection_set(iid)
        self.has_next = len(rows) == PAGE_SIZE
        self.lbl_page.config(text='page {0}'.format(self.page))
        self._on_select()

    def change_page(self, step):
        self.page = max(self.page + step, 1)
        self.refresh()

    def selected(self):
        selection = self.tree.selection()
        return self.rows.get(selection[0]) if selection else None

    def _on_select(self):
        row = self.selected()
        self.lbl_details.config(text='{0}  |  file: {1}'.format(self.public_uri(row), row['path'])
                                if row else '')
        self.update_buttons()

    @staticmethod
    def public_uri(row):
        return '{0}-{1}'.format(row['pub'], row['version'])

    # ---- actions ----------------------------------------------------------
    def new_video(self):
        dialog = VideoDialog(self.app.root, 'New video')
        if not dialog.result:
            return
        values, tube = dialog.result, self.app.tube
        self.app.submit(lambda: tube.insert(values['name'], values['video'], values['description'],
                                            values['title']),
                        lambda uri: self._uploaded(values['title'], uri),
                        on_error=self._upload_failed, status='uploading ' + values['name'])

    def update_video(self):
        row = self.selected()
        if not row:
            return
        dialog = VideoDialog(self.app.root, 'Update video',
                             {'name': row['name'], 'title': row['title'], 'description': row['description']},
                             new=False)
        if not dialog.result:
            return
        values, tube = dialog.result, self.app.tube
        self.app.submit(lambda: tube.update(row['name'], values['video'] or None, values['description'],
                                            values['title']),
                        lambda uri: self._uploaded(values['title'], uri),
                        on_error=self._upload_failed, status='updating ' + row['name'])

    def _uploaded(self, title, uri):
        if uri:
            messagebox.showinfo('Video uploaded', '{0}\n\n{1}'.format(title, uri), parent=self.app.root)
        else:
            messagebox.showinfo('Nothing to do', '{0} is already uploaded (or does not exist).'.format(title),
                                parent=self.app.root)
        self.refresh()

    def _upload_failed(self, error):
        self.app.show_error(error)
        self.refresh()                  # an interrupted upload stays in the list and can be resumed

    def delete_video(self):
        row = self.selected()
        if not row:
            return
        if not messagebox.askyesno('Delete video',
                                   'Remove "{0}" from this program?\n\nThe data already inserted into Freenet '
                                   'stays there; only the local entry (with its keys) is deleted.'.format(
                                       row['title']), icon='warning', parent=self.app.root):
            return
        tube = self.app.tube
        self.app.submit(lambda: tube.delete(row['name']), lambda _r: self.refresh(),
                        status='deleting ' + row['name'])

    def shutdown(self):
        if self._model:
            self._model.db_con.close()

    def copy_uri(self):
        row = self.selected()
        if not row or not row['is_uploaded']:
            return
        self.app.root.clipboard_clear()
        self.app.root.clipboard_append(self.public_uri(row))
        self.app.log('public URI copied: ' + self.public_uri(row))

    def watch(self):
        row = self.selected()
        if not row:
            return
        self.app.watch({'title': row['title'], 'date': row['published_at'],
                        'description': row['description'], 'video_uri': row['video_chk'],
                        'video_size': row['size'], 'video_type': row['mime'],
                        'local_path': row['path']})
