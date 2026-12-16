"""
"Files" tab: the files of the selected site, and where each one lives
(in the manifest, or on its own as a CHK).
"""

import webbrowser
from tkinter import ttk

from Fsite.Base.Core import DB_FILENAME

from .Common import human_size, open_readonly


class FilesTab(ttk.Frame):
    def __init__(self, parent, app):
        super().__init__(parent, padding=(0, 6))
        self.app = app
        self.entries = {}               # iid -> (url, uri)
        self._db = None
        self._build()

    def _build(self):
        toolbar = ttk.Frame(self)
        toolbar.pack(fill='x', pady=(0, 4))
        self.lbl_site = ttk.Label(toolbar, text='Select a site in the Sites tab',
                                  font=('TkDefaultFont', 10, 'bold'))
        self.lbl_site.pack(side='left')
        ttk.Button(toolbar, text='Copy URI', command=self.copy_uri).pack(side='right', padx=2)
        ttk.Button(toolbar, text='Open in browser', command=self.open_file).pack(side='right', padx=2)

        table = ttk.Frame(self)
        table.pack(fill='both', expand=True)
        columns = (('name', 'File', 190, 'w'), ('kind', 'Where', 80, 'center'), ('type', 'Type', 130, 'w'),
                   ('size', 'Size', 80, 'center'), ('state', 'Uploaded', 80, 'center'),
                   ('uri', 'URI', 380, 'w'))
        self.tree = ttk.Treeview(table, columns=[c[0] for c in columns], show='headings',
                                 selectmode='browse', height=12)
        for key, title, width, anchor in columns:
            self.tree.heading(key, text=title)
            self.tree.column(key, width=width, anchor=anchor)
        scroll = ttk.Scrollbar(table, orient='vertical', command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        self.tree.pack(side='left', fill='both', expand=True)
        scroll.pack(side='right', fill='y')
        self.tree.bind('<Double-1>', lambda _event: self.open_file())

        self.lbl_summary = ttk.Label(self, text='', foreground='#555')
        self.lbl_summary.pack(fill='x', pady=(4, 0))

    def database(self):
        if self._db is None:
            self._db = open_readonly(DB_FILENAME)
        return self._db

    def show(self, row):
        """Show the files of the site `row` (a dict of the website table) or clear the tab."""
        self.tree.delete(*self.tree.get_children())
        self.entries = {}
        db = self.database()
        if not row or not db:
            self.lbl_site.config(text='Select a site in the Sites tab')
            self.lbl_summary.config(text='')
            return

        settings, base = self.app.settings, '{0}-{1}'.format(row['pub'], row['version'])
        manifest = db.execute('SELECT name, metadata_content_type, size, is_uploaded FROM file_manifest '
                              'WHERE website_id = ? ORDER BY name', (row['identifier'],)).fetchall()
        separate = db.execute('SELECT name, metadata_content_type, size, chk, is_uploaded FROM file_separate '
                              'WHERE website_id = ? ORDER BY name', (row['identifier'],)).fetchall()

        for index, item in enumerate(manifest):
            uri = '{0}/{1}'.format(base, item['name'])
            self._add('m{0}'.format(index), item, 'manifest', uri, settings)
        for index, item in enumerate(separate):
            self._add('s{0}'.format(index), item, 'separate', item['chk'], settings)

        self.lbl_site.config(text='{0}  (version {1})'.format(row['name'], row['version']))
        self.lbl_summary.config(text='{0} files in the manifest ({1}), {2} separate ({3})'.format(
            len(manifest), human_size(sum(i['size'] for i in manifest)),
            len(separate), human_size(sum(i['size'] for i in separate))))

    def _add(self, iid, item, kind, uri, settings):
        self.entries[iid] = (settings.fproxy_url(uri), uri)
        self.tree.insert('', 'end', iid=iid, values=(
            item['name'], kind, item['metadata_content_type'], human_size(item['size']),
            'yes' if item['is_uploaded'] else 'no', uri))

    def _current(self):
        selection = self.tree.selection()
        return self.entries.get(selection[0]) if selection else None

    def open_file(self):
        entry = self._current()
        if entry:
            self.app.log('open: ' + entry[0])
            webbrowser.open(entry[0])

    def copy_uri(self):
        entry = self._current()
        if entry:
            self.app.root.clipboard_clear()
            self.app.root.clipboard_append(entry[1])
            self.app.log('URI copied: ' + entry[1])

    def shutdown(self):
        if self._db:
            self._db.close()
