"""
"Library" tab: videos of other people. Add one by its public URI (the SSK of the video).
The index and the description are fetched once and kept in the local database.
"""

from tkinter import messagebox, ttk

from Htube.Base.Core import DB_FILENAME

from .Common import human_date, human_size, open_readonly
from .Dialogs import FormDialog

MAX_ROWS = 500


class LibraryTab(ttk.Frame):
    COLUMNS = (('title', 'Title', 260), ('date', 'Published', 130), ('size', 'Size', 90), ('uri', 'URI', 380))

    def __init__(self, parent, app):
        super().__init__(parent, padding=(0, 6))
        self.app = app
        self.rows = {}                  # iid -> dict of the library table
        self._db = None
        self._build()
        app.add_listener(self.update_buttons)

    def _build(self):
        toolbar = ttk.Frame(self)
        toolbar.pack(fill='x', pady=(0, 4))
        self.btn_add = ttk.Button(toolbar, text='Add by URI...', command=self.add)
        self.btn_watch = ttk.Button(toolbar, text='Watch', command=self.watch)
        self.btn_copy = ttk.Button(toolbar, text='Copy URI', command=self.copy_uri)
        self.btn_remove = ttk.Button(toolbar, text='Remove', command=self.remove)
        for button in (self.btn_add, self.btn_watch, self.btn_copy, self.btn_remove):
            button.pack(side='left', padx=2)
        ttk.Button(toolbar, text='Refresh', command=self.reload).pack(side='right', padx=2)

        table = ttk.Frame(self)
        table.pack(fill='both', expand=True)
        self.tree = ttk.Treeview(table, columns=[c[0] for c in self.COLUMNS], show='headings',
                                 selectmode='browse', height=10)
        for key, title, width in self.COLUMNS:
            self.tree.heading(key, text=title)
            self.tree.column(key, width=width, anchor='w' if key in ('title', 'uri') else 'center')
        scroll = ttk.Scrollbar(table, orient='vertical', command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        self.tree.pack(side='left', fill='both', expand=True)
        scroll.pack(side='right', fill='y')
        self.tree.bind('<<TreeviewSelect>>', lambda _event: self.update_buttons())
        self.tree.bind('<Double-1>', lambda _event: self.watch())
        self.update_buttons()

    def update_buttons(self):
        app = self.app
        selected = bool(self.tree.selection())

        def state(enabled):
            return 'normal' if enabled else 'disabled'

        self.btn_add.config(state=state(app.tube is not None and not app.busy and app.connected))
        self.btn_watch.config(state=state(selected))
        self.btn_copy.config(state=state(selected))
        self.btn_remove.config(state=state(selected and app.tube is not None and not app.busy))

    # ---- list -------------------------------------------------------------
    def _database(self):
        if self._db is None:
            self._db = open_readonly(DB_FILENAME)
        return self._db

    def reload(self):
        db = self._database()
        rows = db.execute('SELECT * FROM library ORDER BY added_at DESC, id DESC LIMIT ?',
                          (MAX_ROWS,)).fetchall() if db else []
        selected = self.tree.selection()
        self.tree.delete(*self.tree.get_children())
        self.rows = {str(row['id']): dict(row) for row in rows}
        for iid, row in self.rows.items():
            self.tree.insert('', 'end', iid=iid, values=(row['title'], human_date(row['date']),
                                                         human_size(row['video_size']), row['uri']))
        for iid in selected:
            if iid in self.rows:
                self.tree.selection_set(iid)
        self.update_buttons()

    def selected(self):
        selection = self.tree.selection()
        return self.rows.get(selection[0]) if selection else None

    # ---- actions ----------------------------------------------------------
    def add(self):
        dialog = FormDialog(self.app.root, 'Add a video',
                            [('uri', 'Public URI (SSK@...)', 'text', True),
                             ('version', 'Version (if the URI has none)', 'text', False)], ok_text='Add')
        if not dialog.result:
            return
        values, tube = dialog.result, self.app.tube
        try:
            version = int(values['version']) if values['version'] else None
        except ValueError:
            messagebox.showwarning('Invalid version', 'The version must be a number.', parent=self.app.root)
            return
        self.app.submit(lambda: tube.add_to_library(values['uri'], version),
                        lambda index: self._added(index), on_error=self._add_failed,
                        status='fetching the video index')

    def _added(self, index):
        self.reload()
        messagebox.showinfo('Added', '"{0}" is in your library.'.format(index.title), parent=self.app.root)

    def _add_failed(self, error):
        self.app.show_error(error)

    def remove(self):
        row = self.selected()
        if not row:
            return
        tube = self.app.tube
        self.app.submit(lambda: tube.remove_from_library(row['uri']), lambda _r: self.reload(),
                        status='removing')

    def copy_uri(self):
        row = self.selected()
        if row:
            self.app.root.clipboard_clear()
            self.app.root.clipboard_append(row['uri'])
            self.app.log('URI copied: ' + row['uri'])

    def watch(self):
        row = self.selected()
        if row:
            self.app.watch({'title': row['title'], 'date': row['date'], 'description': row['description'],
                            'video_uri': row['video_uri'], 'video_size': row['video_size'],
                            'video_type': row['video_type'], 'local_path': None})

    def shutdown(self):
        if self._db:
            self._db.close()
