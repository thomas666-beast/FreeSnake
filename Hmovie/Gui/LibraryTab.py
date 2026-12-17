"""
"Library" tab: the movies and series you keep. Paste a link to add one; "Check for updates" looks for new
episodes (newer revisions of the same link).
"""

from tkinter import messagebox, ttk

from Hmovie.Base.DataBase import LibraryModel, WatchedModel
from Hmovie.Base.Index import Title

from .Common import human_short_date
from .Dialogs import FormDialog


class LibraryTab(ttk.Frame):
    def __init__(self, parent, app):
        super().__init__(parent, padding=(0, 6))
        self.app = app
        self.rows = {}                  # iid (base) -> dict of the library table
        self._build()
        app.add_listener(self.update_buttons)

    def _build(self):
        bar = ttk.Frame(self)
        bar.pack(fill='x', pady=(0, 6))
        self.btn_add = ttk.Button(bar, text='Add by link...', command=self.add_by_link)
        self.btn_updates = ttk.Button(bar, text='Check for updates', command=self.app.check_updates)
        self.btn_watch = ttk.Button(bar, text='Watch', command=self.watch)
        self.btn_copy = ttk.Button(bar, text='Copy link', command=self.copy_link)
        self.btn_remove = ttk.Button(bar, text='Remove', command=self.remove)
        for button in (self.btn_add, self.btn_updates, self.btn_watch, self.btn_copy, self.btn_remove):
            button.pack(side='left', padx=(0, 4))
        self.lbl_info = ttk.Label(bar, text='', foreground='#555')
        self.lbl_info.pack(side='right')

        table = ttk.Frame(self)
        table.pack(fill='both', expand=True)
        columns = (('title', 'Title', 330, 'w'), ('kind', 'Type', 70, 'w'), ('year', 'Year', 60, 'center'),
                   ('content', 'Content', 190, 'w'), ('seen', 'Seen', 70, 'center'),
                   ('revision', 'Revision', 70, 'center'), ('checked', 'Checked', 90, 'center'))
        self.tree = ttk.Treeview(table, columns=[c[0] for c in columns], show='headings', selectmode='browse')
        for key, text, width, anchor in columns:
            self.tree.heading(key, text=text)
            self.tree.column(key, width=width, anchor=anchor)
        scroll = ttk.Scrollbar(table, orient='vertical', command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        self.tree.pack(side='left', fill='both', expand=True)
        scroll.pack(side='right', fill='y')
        self.tree.bind('<<TreeviewSelect>>', lambda _event: self.update_buttons())
        self.tree.bind('<Double-1>', lambda _event: self.watch())
        self.update_buttons()

    def update_buttons(self):
        app = self.app
        ready = app.cinema is not None and not app.busy
        has = self.selected() is not None if hasattr(self, 'rows') else False

        def state(enabled):
            return 'normal' if enabled else 'disabled'

        self.btn_add.config(state=state(ready and app.connected))
        self.btn_updates.config(state=state(app.connected and app.checker_cinema is not None
                                            and not app.checking and bool(self.rows)))
        self.btn_watch.config(state=state(has))
        self.btn_copy.config(state=state(has))
        self.btn_remove.config(state=state(ready and has))

    # ---- list -------------------------------------------------------------
    def reload(self):
        db = self.app.db
        rows = LibraryModel(db).select_all() if db else []
        seen = WatchedModel(db).counts() if db else {}
        keep = self.tree.selection()
        self.tree.delete(*self.tree.get_children())
        self.rows = {row['base']: dict(row) for row in rows}
        for row in rows:
            try:
                title = Title.from_json(row['content'])
            except Exception:
                continue
            playables = title.playables()
            if title.kind == 'movie':
                content, total = 'movie', 1
            else:
                seasons = len(title.seasons())
                content, total = '{0} season{1}, {2} episode{3}'.format(
                    seasons, '' if seasons == 1 else 's', len(playables), '' if len(playables) == 1 else 's'), len(playables)
            self.tree.insert('', 'end', iid=row['base'], values=(
                row['title'], 'Movie' if row['kind'] == 'movie' else 'Series', row['year'], content,
                '{0}/{1}'.format(seen.get(row['base'], 0), total), row['version'],
                human_short_date(row['checked_at'])))
        for iid in keep:
            if iid in self.rows:
                self.tree.selection_set(iid)
        self.lbl_info.config(text='{0} title{1}'.format(len(rows), '' if len(rows) == 1 else 's'))
        self.update_buttons()

    def selected(self):
        selection = self.tree.selection()
        return self.rows.get(selection[0]) if selection else None

    # ---- actions ----------------------------------------------------------
    def add_by_link(self):
        dialog = FormDialog(self.app.root, 'Add by link', [('link', 'Link', True)], ok_text='Add', width=70,
                            intro='Paste the link of a movie or a series (SSK@...). If there are newer '
                                  'revisions, the newest one is taken. It can take a minute: the node has to '
                                  'find the data.')
        if not dialog.result:
            return
        link, cinema = dialog.result['link'], self.app.cinema
        self.app.submit(lambda: cinema.add_to_library(link), self._added, status='looking for the title')

    def _added(self, result):
        base, title = result
        self.reload()
        if base in self.rows:
            self.tree.selection_set(base)
        self.app.log('"{0}" is in your library'.format(title.title))

    def watch(self):
        row = self.selected()
        if row:
            self.app.watch_library(row['base'])

    def copy_link(self):
        row = self.selected()
        if row:
            self.app.root.clipboard_clear()
            self.app.root.clipboard_append('{0}-{1}'.format(row['base'], row['version']))
            self.app.log('link copied')

    def remove(self):
        row = self.selected()
        if not row or not messagebox.askyesno('Remove', 'Remove "{0}" from your library?\n(It also forgets what you '
                                              'have watched.)'.format(row['title']), parent=self.app.root):
            return
        cinema, base = self.app.cinema, row['base']
        self.app.submit(lambda: cinema.remove_from_library(base), lambda _r: self.reload(), status='removing')
