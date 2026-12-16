"""
"Radios" tab: the radios of the local database and the upload actions.
"""

from pathlib import Path
from tkinter import messagebox, ttk

from Fradio.Base.DataBase import PAGE_SIZE

from .Common import FormDialog, human_size


class RadioTab(ttk.Frame):
    COLUMNS = (('name', 'Name', 180), ('version', 'Version', 70), ('uploaded', 'Uploaded', 80),
               ('size', 'Size', 90), ('description', 'Description', 330))

    def __init__(self, parent, app):
        super().__init__(parent, padding=(0, 6))
        self.app = app
        self.page = 1
        self.rows = {}                  # identifier -> dict of the radio table
        self.has_next = False
        self._build()
        app.add_listener(self.update_buttons)

    # ---- widgets ----------------------------------------------------------
    def _build(self):
        toolbar = ttk.Frame(self)
        toolbar.pack(fill='x', pady=(0, 4))
        self.btn_new = ttk.Button(toolbar, text='New radio', command=self.new_radio)
        self.btn_update = ttk.Button(toolbar, text='Update', command=self.update_radio)
        self.btn_play = ttk.Button(toolbar, text='Play', command=self.play_selected)
        self.btn_copy = ttk.Button(toolbar, text='Copy public URI', command=self.copy_uri)
        self.btn_get = ttk.Button(toolbar, text='Download list', command=self.get_list)
        self.btn_delete = ttk.Button(toolbar, text='Delete', command=self.delete_radio)
        self.btn_refresh = ttk.Button(toolbar, text='Refresh', command=self.refresh)
        for button in (self.btn_new, self.btn_update, self.btn_play, self.btn_copy, self.btn_get,
                       self.btn_delete):
            button.pack(side='left', padx=2)
        self.btn_refresh.pack(side='right', padx=2)

        table = ttk.Frame(self)
        table.pack(fill='both', expand=True)
        self.tree = ttk.Treeview(table, columns=[c[0] for c in self.COLUMNS], show='headings',
                                 selectmode='browse', height=8)
        for key, title, width in self.COLUMNS:
            self.tree.heading(key, text=title)
            self.tree.column(key, width=width, anchor='w' if key in ('name', 'description') else 'center')
        scroll = ttk.Scrollbar(table, orient='vertical', command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        self.tree.pack(side='left', fill='both', expand=True)
        scroll.pack(side='right', fill='y')
        self.tree.bind('<<TreeviewSelect>>', lambda _event: self._on_select())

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
        ready = app.radio is not None and not app.busy
        connected = app.connected
        selected = bool(self.tree.selection())

        def state(enabled):
            return 'normal' if enabled else 'disabled'

        self.btn_new.config(state=state(ready and connected))
        self.btn_update.config(state=state(ready and connected and selected))
        self.btn_play.config(state=state(selected))
        self.btn_copy.config(state=state(selected))
        self.btn_get.config(state=state(ready and connected))
        self.btn_delete.config(state=state(ready and selected))
        self.btn_refresh.config(state=state(ready))
        self.btn_prev.config(state=state(ready and self.page > 1))
        self.btn_next.config(state=state(ready and self.has_next))

    # ---- list -------------------------------------------------------------
    def refresh(self):
        page = self.page
        radio = self.app.radio
        self.app.submit(lambda: [dict(row) for row in radio.select_all(page)], self._show_rows,
                        status='loading radios')

    def _show_rows(self, rows):
        selected = self.tree.selection()
        self.tree.delete(*self.tree.get_children())
        self.rows = {row['identifier']: row for row in rows}
        for row in rows:
            self.tree.insert('', 'end', iid=row['identifier'], values=(
                row['name'], row['version'], 'yes' if row['is_uploaded'] else 'no',
                human_size(row['size']), row['description']))
        for iid in selected:
            if iid in self.rows:
                self.tree.selection_set(iid)
        self.has_next = len(rows) == PAGE_SIZE
        self.lbl_page.config(text='page {0}'.format(self.page))
        self._on_select()
        self.app.radios_changed()

    def change_page(self, step):
        self.page = max(self.page + step, 1)
        self.refresh()

    def selected(self):
        selection = self.tree.selection()
        return self.rows.get(selection[0]) if selection else None

    def _on_select(self):
        row = self.selected()
        self.lbl_details.config(text='{0}  |  folder: {1}'.format(self.public_uri(row), row['path'])
                                if row else '')
        self.update_buttons()

    @staticmethod
    def public_uri(row):
        return '{0}-{1}'.format(row['pub'], row['version'])

    # ---- actions ----------------------------------------------------------
    def new_radio(self):
        dialog = FormDialog(self.app.root, 'New radio',
                            [('name', 'Name', 'text', True), ('folder', 'Audio folder', 'folder', True),
                             ('description', 'Description', 'text', False)], ok_text='Upload')
        if not dialog.result:
            return
        values, radio = dialog.result, self.app.radio
        self.app.submit(lambda: radio.insert(values['name'], values['folder'], values['description']),
                        lambda uri: self._uploaded(values['name'], uri),
                        on_error=self._upload_failed, status='uploading ' + values['name'])

    def update_radio(self):
        row = self.selected()
        if not row:
            return
        dialog = FormDialog(self.app.root, 'Update radio',
                            [('name', 'Name', 'readonly', False), ('folder', 'Audio folder', 'folder', True),
                             ('description', 'Description', 'text', False)],
                            {'name': row['name'], 'folder': row['path'],
                             'description': '' if row['description'] == 'N/A' else row['description']},
                            ok_text='Upload')
        if not dialog.result:
            return
        values, radio = dialog.result, self.app.radio
        self.app.submit(lambda: radio.update(row['name'], values['folder'], values['description'] or None),
                        lambda uri: self._uploaded(row['name'], uri),
                        on_error=self._upload_failed, status='updating ' + row['name'])

    def _uploaded(self, name, uri):
        if uri:
            messagebox.showinfo('Radio uploaded', '{0}\n\n{1}'.format(name, uri), parent=self.app.root)
        else:
            messagebox.showinfo('Nothing to do', '{0} is already uploaded (or does not exist).'.format(name),
                                parent=self.app.root)
        self.refresh()

    def _upload_failed(self, error):
        self.app.show_error(error)
        self.refresh()                  # an interrupted upload stays in the list and can be resumed

    def delete_radio(self):
        row = self.selected()
        if not row:
            return
        if not messagebox.askyesno('Delete radio',
                                   'Remove "{0}" from this program?\n\nThe data already inserted into Freenet '
                                   'stays there; only the local entry (with its keys) is deleted.'.format(
                                       row['name']), icon='warning', parent=self.app.root):
            return
        radio = self.app.radio
        self.app.submit(lambda: radio.delete(row['name']), lambda _r: self.refresh(),
                        status='deleting ' + row['name'])

    def copy_uri(self):
        row = self.selected()
        if not row:
            return
        if not row['is_uploaded']:
            messagebox.showwarning('Not uploaded', 'This radio is not uploaded yet.', parent=self.app.root)
            return
        self.app.root.clipboard_clear()
        self.app.root.clipboard_append(self.public_uri(row))
        self.app.log('public URI copied: ' + self.public_uri(row))

    def play_selected(self):
        row = self.selected()
        if not row:
            return
        if not row['is_uploaded']:
            messagebox.showwarning('Not uploaded', 'Upload this radio first.', parent=self.app.root)
            return
        self.app.play_radio(row['name'])

    def get_list(self):
        row = self.selected()
        dialog = FormDialog(self.app.root, 'Download radio list',
                            [('uri', 'Public URI', 'text', True), ('folder', 'Save in', 'folder', True),
                             ('filename', 'File name', 'text', True)],
                            {'uri': self.public_uri(row) if row and row['is_uploaded'] else '',
                             'folder': str(Path.home()),
                             'filename': '{0}.txt'.format(row['name']) if row else ''}, 'Download')
        if not dialog.result:
            return
        values, radio = dialog.result, self.app.radio
        self.app.submit(lambda: radio.get_radio(values['uri'], values['folder'], values['filename']),
                        lambda _r: messagebox.showinfo('Downloaded', 'Saved to {0}/{1}'.format(
                            values['folder'], values['filename']), parent=self.app.root),
                        status='downloading list')
