"""
"Files" tab: the folders of your vault, the files in them, search, and everything you do with them.
"""

import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from Hdrive.Base.DataBase import FolderModel, ItemModel
from Hdrive.Base.Protocol import HEALTH_TEXT, file_link, human_size

from .Common import FormDialog, human_full, human_short

TOP = 'My vault'


def status_of(row):
    """(text, tag) for the "Status" column."""
    state, health = row['state'], row['health']
    prefix = 'shared: ' if row['origin'] == 'shared' else ''
    if state == 'new':
        return 'not uploaded yet', 'wait'
    if state == 'uploading':
        return 'uploading {0:.0f}%'.format(row['progress']), 'wait'
    if state == 'failed':
        return 'UPLOAD FAILED', 'bad'
    if state == 'interrupted':
        return 'interrupted (Retry)', 'warn'
    text = prefix + HEALTH_TEXT.get(health, health)
    return text, {'ok': 'good', 'fresh': 'good', 'likely': 'warn', 'missing': 'bad'}.get(health, 'plain')


class FolderChooser(tk.Toplevel):
    """Choose one folder of the vault from a list."""

    def __init__(self, parent, title, folders, ok_text='Move here'):
        super().__init__(parent)
        self.title(title)
        self.transient(parent)
        self.resizable(False, False)
        self.result = None
        self._ids = [folder_id for folder_id, _path in folders]
        body = ttk.Frame(self, padding=12)
        body.pack(fill='both', expand=True)
        self._box = tk.Listbox(body, width=60, height=14, exportselection=False)
        for _folder_id, path in folders:
            self._box.insert('end', path or TOP)
        self._box.pack(fill='both', expand=True)
        self._box.selection_set(0)
        buttons = ttk.Frame(body)
        buttons.pack(fill='x', pady=(8, 0))
        ttk.Button(buttons, text='Cancel', command=self.destroy).pack(side='right')
        ttk.Button(buttons, text=ok_text, command=self._ok).pack(side='right', padx=6)
        self.bind('<Escape>', lambda _event: self.destroy())
        self.bind('<Return>', lambda _event: self._ok())
        self.grab_set()
        self.wait_window(self)

    def _ok(self):
        selection = self._box.curselection()
        if selection:
            self.result = self._ids[selection[0]]
        try:
            self.grab_release()
        except tk.TclError:
            pass
        self.destroy()


class FilesTab(ttk.Frame):
    def __init__(self, parent, app):
        super().__init__(parent, padding=(0, 6))
        self.app = app
        self.folder_id = 0
        self.rows = {}
        self.folder_paths = [(0, '')]
        self._search_job = None
        self.upload_var = tk.BooleanVar(value=app.settings.get('upload_now') == 'yes')
        self._build()
        app.add_listener(self.update_buttons)

    # ---- widgets ----------------------------------------------------------
    def _build(self):
        top = ttk.Frame(self)
        top.pack(fill='x')
        first = ttk.Frame(top)
        first.pack(fill='x')
        second = ttk.Frame(top)
        second.pack(fill='x', pady=(4, 0))
        self.buttons = {}
        for frame, items in ((first, (('add_files', 'Add files...', self._add_files), ('add_folder', 'Add folder...', self._add_folder),
                                      ('retry', 'Upload / Retry', self._upload), ('rename', 'Rename', self._rename),
                                      ('move', 'Move...', self._move), ('remove', 'Remove from list', self._remove))),
                             (second, (('download', 'Download...', self._download), ('share', 'Share...', self._share),
                                       ('quick', 'Quick check', lambda: self._check('quick')),
                                       ('full', 'Full check', lambda: self._check('full')), ('repair', 'Repair', self._repair),
                                       ('import', 'Import share...', self._import)))):
            for key, text, command in items:
                button = ttk.Button(frame, text=text, command=command)
                button.pack(side='left', padx=2)
                self.buttons[key] = button
        ttk.Checkbutton(second, text='Upload right away', variable=self.upload_var, command=self._save_upload).pack(side='right', padx=6)

        search = ttk.Frame(self)
        search.pack(fill='x', pady=(8, 4))
        ttk.Label(search, text='Search').pack(side='left')
        self.search_var = tk.StringVar()
        self.search_var.trace_add('write', lambda *_args: self._search_changed())
        ttk.Entry(search, textvariable=self.search_var, width=40).pack(side='left', padx=6)
        ttk.Button(search, text='Clear', command=lambda: self.search_var.set('')).pack(side='left')
        self.lbl_count = ttk.Label(search, text='', foreground='#777')
        self.lbl_count.pack(side='right')

        paned = ttk.PanedWindow(self, orient='horizontal')
        paned.pack(fill='both', expand=True)

        left = ttk.Frame(paned)
        self.folder_tree = ttk.Treeview(left, show='tree', selectmode='browse', height=12)
        self.folder_tree.pack(fill='both', expand=True)
        self.folder_tree.bind('<<TreeviewSelect>>', lambda _event: self._folder_selected())
        folder_buttons = ttk.Frame(left)
        folder_buttons.pack(fill='x', pady=(4, 0))
        for key, text, command in (('new_folder', 'New folder', self._new_folder), ('rename_folder', 'Rename', self._rename_folder),
                                   ('delete_folder', 'Delete', self._delete_folder)):
            button = ttk.Button(folder_buttons, text=text, command=command, width=10)
            button.pack(side='left', padx=1)
            self.buttons[key] = button
        paned.add(left, weight=1)

        right = ttk.Frame(paned)
        table = ttk.Frame(right)
        table.pack(fill='both', expand=True)
        self.columns = ('name', 'size', 'status', 'checked', 'folder')
        self.tree = ttk.Treeview(table, columns=self.columns, show='headings', selectmode='extended', height=12)
        for key, title, width, stretch in (('name', 'Name', 260, True), ('size', 'Size', 80, False), ('status', 'Status', 190, False),
                                           ('checked', 'Checked', 90, False), ('folder', 'Folder', 160, False)):
            self.tree.heading(key, text=title)
            self.tree.column(key, width=width, stretch=stretch, anchor='e' if key == 'size' else 'w')
        self._set_columns(False)
        for tag, colour in (('good', '#1a7f37'), ('warn', '#b36b00'), ('bad', '#b3261e'), ('wait', '#555555')):
            self.tree.tag_configure(tag, foreground=colour)
        scroll = ttk.Scrollbar(table, orient='vertical', command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        self.tree.pack(side='left', fill='both', expand=True)
        scroll.pack(side='right', fill='y')
        self.tree.bind('<<TreeviewSelect>>', lambda _event: self._on_select())
        self.tree.bind('<Double-1>', lambda _event: self._download())

        detail = ttk.Frame(right)
        detail.pack(fill='x', pady=(6, 0))
        self.detail = tk.Text(detail, height=9, wrap='word', state='disabled')
        self.detail.pack(fill='x')
        extra = ttk.Frame(detail)
        extra.pack(fill='x', pady=(4, 0))
        self.buttons['copy_link'] = ttk.Button(extra, text='Copy link', command=self._copy_link)
        self.buttons['note'] = ttk.Button(extra, text='Edit note...', command=self._edit_note)
        self.buttons['copy_link'].pack(side='left', padx=2)
        self.buttons['note'].pack(side='left', padx=2)
        paned.add(right, weight=4)
        self.update_buttons()

    def _set_columns(self, with_folder):
        self.tree.configure(displaycolumns=self.columns if with_folder else self.columns[:-1])

    def _save_upload(self):
        self.app.settings.set('upload_now', 'yes' if self.upload_var.get() else 'no')

    # ---- state of the buttons ---------------------------------------------
    def selected(self):
        return [self.rows[iid] for iid in self.tree.selection() if iid in self.rows]

    def update_buttons(self):
        app = self.app
        ready = app.drive is not None and not app.busy
        online = ready and app.connected and app.xfer_ready
        rows = self.selected()
        one = len(rows) == 1
        uploaded = [row for row in rows if row['state'] == 'uploaded']
        mine_pending = [row for row in rows if row['origin'] == 'mine' and row['state'] in ('new', 'failed', 'interrupted')]
        searching = bool(self.search_var.get().strip())

        def state(flag):
            return 'normal' if flag else 'disabled'

        b = self.buttons
        b['add_files'].config(state=state(ready and not searching))
        b['add_folder'].config(state=state(ready and not searching))
        b['retry'].config(state=state(online and mine_pending))
        b['rename'].config(state=state(ready and one))
        b['move'].config(state=state(ready and rows))
        b['remove'].config(state=state(ready and rows))
        b['download'].config(state=state(online and any(row['uri'] for row in rows)))
        b['share'].config(state=state(ready and (uploaded or (not rows and self.folder_id and not searching))))
        b['quick'].config(state=state(online and uploaded))
        b['full'].config(state=state(online and uploaded))
        b['repair'].config(state=state(online and uploaded))
        b['import'].config(state=state(ready))
        b['copy_link'].config(state=state(one and rows[0]['uri']))
        b['note'].config(state=state(ready and one))
        b['new_folder'].config(state=state(ready and not searching))
        b['rename_folder'].config(state=state(ready and self.folder_id and not searching))
        b['delete_folder'].config(state=state(ready and self.folder_id and not searching))

    # ---- folders ----------------------------------------------------------
    def reload_folders(self):
        if self.app.db is None:
            return
        model = FolderModel(self.app.db)
        folders = model.all()
        children = {}
        for folder in folders:
            children.setdefault(folder['parent_id'], []).append(folder)
        self.folder_tree.delete(*self.folder_tree.get_children())
        self.folder_paths = [(0, '')]
        self.folder_tree.insert('', 'end', iid='f0', text=TOP, open=True)

        def add(parent_id, prefix):
            for folder in children.get(parent_id, []):
                path = '{0}/{1}'.format(prefix, folder['name']) if prefix else folder['name']
                self.folder_paths.append((folder['id'], path))
                self.folder_tree.insert('f{0}'.format(parent_id), 'end', iid='f{0}'.format(folder['id']), text=folder['name'], open=True)
                add(folder['id'], path)

        add(0, '')
        known = {folder_id for folder_id, _path in self.folder_paths}
        if self.folder_id not in known:
            self.folder_id = 0
        self.folder_tree.selection_set('f{0}'.format(self.folder_id))

    def _folder_selected(self):
        selection = self.folder_tree.selection()
        if not selection:
            return
        new_id = int(selection[0][1:])
        if new_id != self.folder_id or not self.rows:
            self.folder_id = new_id
            self.reload()

    def _new_folder(self):
        dialog = FormDialog(self.app.root, 'New folder', [('name', 'Name', True)], None, 'Create')
        if dialog.result:
            self.app.create_folder(self.folder_id, dialog.result['name'])

    def _rename_folder(self):
        current = dict(self.folder_paths).get(self.folder_id, '').rsplit('/', 1)[-1]
        dialog = FormDialog(self.app.root, 'Rename folder', [('name', 'New name', True)], {'name': current}, 'Rename')
        if dialog.result:
            self.app.rename_folder(self.folder_id, dialog.result['name'])

    def _delete_folder(self):
        path = dict(self.folder_paths).get(self.folder_id, '')
        if messagebox.askyesno('Delete folder', 'Remove the folder "{0}" and everything in it from your list?\n\n'
                               'The files stay in Hyphanet until the network forgets them: nothing can be '
                               'deleted there.'.format(path), parent=self.app.root):
            self.app.delete_folder(self.folder_id)

    # ---- list -------------------------------------------------------------
    def _search_changed(self):
        if self._search_job is not None:
            self.after_cancel(self._search_job)
        self._search_job = self.after(250, self._run_search)

    def _run_search(self):
        self._search_job = None
        self.reload()

    def reload(self):
        if self.app.db is None:
            return
        items = ItemModel(self.app.db)
        text = self.search_var.get().strip()
        folders = FolderModel(self.app.db)
        selected = self.tree.selection()
        if text:
            rows = items.search(text)
            self._set_columns(True)
            self.lbl_count.config(text='{0} found'.format(len(rows)))
        else:
            rows = items.in_folder(self.folder_id)
            self._set_columns(False)
            subs = len(folders.children(self.folder_id))
            self.lbl_count.config(text='{0} file{1}{2}'.format(len(rows), '' if len(rows) == 1 else 's',
                                                               ', {0} folder{1}'.format(subs, '' if subs == 1 else 's') if subs else ''))
        paths = dict(self.folder_paths)
        self.tree.delete(*self.tree.get_children())
        self.rows = {}
        for row in rows:
            iid = str(row['id'])
            self.rows[iid] = row
            text_status, tag = status_of(row)
            size = human_size(row['size']) if row['size'] else ('' if row['origin'] == 'mine' else '?')
            self.tree.insert('', 'end', iid=iid, tags=(tag,), values=(
                row['name'], size, text_status, human_short(row['last_check']), paths.get(row['folder_id'], '') or TOP))
        keep = [iid for iid in selected if iid in self.rows]
        if keep:
            self.tree.selection_set(keep)
        self._on_select()

    def _on_select(self):
        rows = self.selected()
        self.detail.config(state='normal')
        self.detail.delete('1.0', 'end')
        if len(rows) == 1:
            row = rows[0]
            text, _tag = status_of(row)
            lines = [row['name'], '',
                     'Folder:   {0}'.format(dict(self.folder_paths).get(row['folder_id'], '') or TOP),
                     'Size:     {0}{1}'.format(human_size(row['size']) if row['size'] else 'unknown',
                                               '   ({0})'.format(row['mime']) if row['mime'] else ''),
                     'Status:   {0}'.format(text)]
            if row['health_note']:
                lines.append('          {0}'.format(row['health_note']))
            if row['last_check']:
                lines.append('Checked:  {0}'.format(human_full(row['last_check'])))
            if row['last_repair']:
                lines.append('Repaired: {0}'.format(human_full(row['last_repair'])))
            if row['uploaded_at']:
                lines.append('Inserted: {0}'.format(human_full(row['uploaded_at'])))
            if row['uri']:
                lines.append('Link:     {0}'.format(file_link(row['uri'], row['name'])))
            if row['sha256']:
                lines.append('SHA-256:  {0}'.format(row['sha256']))
            if row['origin'] == 'mine':
                original = Path(row['source_path']) if row['source_path'] else None
                lines.append('Original: {0}{1}'.format(row['source_path'] or '(none)',
                                                        '' if original is None or original.is_file() else '   (NOT THERE)'))
            if row['note']:
                lines += ['', 'Note: {0}'.format(row['note'])]
            self.detail.insert('end', '\n'.join(lines))
        elif rows:
            total = sum(row['size'] for row in rows)
            self.detail.insert('end', '{0} files selected, {1}'.format(len(rows), human_size(total)))
        self.detail.config(state='disabled')
        self.update_buttons()

    # ---- actions on files --------------------------------------------------
    def _add_files(self):
        paths = filedialog.askopenfilenames(parent=self.app.root, title='Add files to the vault')
        if paths:
            self.app.add_files(list(paths), self.folder_id, self.upload_var.get())

    def _add_folder(self):
        path = filedialog.askdirectory(parent=self.app.root, title='Add a folder with everything in it', mustexist=True)
        if path:
            self.app.add_folder(path, self.folder_id, self.upload_var.get())

    def _upload(self):
        ids = [row['id'] for row in self.selected() if row['origin'] == 'mine' and row['state'] in ('new', 'failed', 'interrupted')]
        if ids:
            self.app.upload_items(ids)

    def _rename(self):
        rows = self.selected()
        if len(rows) == 1:
            dialog = FormDialog(self.app.root, 'Rename', [('name', 'New name', True)], {'name': rows[0]['name']}, 'Rename')
            if dialog.result:
                self.app.rename_item(rows[0]['id'], dialog.result['name'])

    def _move(self):
        rows = self.selected()
        if rows:
            dialog = FolderChooser(self.app.root, 'Move {0} file{1} to...'.format(len(rows), '' if len(rows) == 1 else 's'), self.folder_paths)
            if dialog.result is not None:
                self.app.move_items([row['id'] for row in rows], dialog.result)

    def _remove(self):
        rows = self.selected()
        if rows and messagebox.askyesno(
                'Remove from list', 'Remove {0} file{1} from your list?\n\nThey stay in Hyphanet until the network '
                'forgets them: nothing can be deleted there. Links that you gave away keep working until then.'.format(
                    len(rows), '' if len(rows) == 1 else 's'), parent=self.app.root):
            self.app.remove_items([row['id'] for row in rows])

    def _download(self):
        rows = [row for row in self.selected() if row['uri']]
        if not rows or str(self.buttons['download'].cget('state')) == 'disabled':
            return
        start = self.app.settings.get('download_dir') or str(Path.home())
        directory = filedialog.askdirectory(parent=self.app.root, title='Download into which folder?', initialdir=start, mustexist=True)
        if not directory:
            return
        if any(row['origin'] == 'shared' for row in rows) and not messagebox.askyesno(
                'From a share', 'Files from a share come from somebody else. Hyphae Drive only saves them: it never '
                'opens or runs them.\n\nDo not open files from people you do not trust.\n\nDownload?', parent=self.app.root):
            return
        self.app.settings.set('download_dir', directory)
        self.app.download_items([row['id'] for row in rows], directory)

    def _check(self, mode):
        ids = [row['id'] for row in self.selected() if row['state'] == 'uploaded']
        if ids:
            self.app.check_items(ids, mode)

    def _repair(self):
        ids = [row['id'] for row in self.selected() if row['state'] == 'uploaded']
        if ids:
            self.app.repair_items(ids)

    def _share(self):
        rows = self.selected()
        if rows:
            self.app.share([row['id'] for row in rows], None)
        elif self.folder_id:
            self.app.share(None, self.folder_id)

    def _import(self):
        dialog = FormDialog(self.app.root, 'Import a share', [('text', 'Share code or links', True, 'long')], None, 'Import',
                            intro='Paste a share code (it starts with hdrive1:) or one or more links of files (CHK@...). '
                                  'The files appear in the folder "Shared with me". Nothing is downloaded yet.')
        if dialog.result:
            self.app.import_share(dialog.result['text'])

    def _copy_link(self):
        rows = self.selected()
        if len(rows) == 1 and rows[0]['uri']:
            self.app.root.clipboard_clear()
            self.app.root.clipboard_append(file_link(rows[0]['uri'], rows[0]['name']))
            self.app.log('link copied: {0}'.format(rows[0]['name']))

    def _edit_note(self):
        rows = self.selected()
        if len(rows) == 1:
            dialog = FormDialog(self.app.root, 'Note', [('note', 'Note (also searched)', False, 'long')], {'note': rows[0]['note']}, 'Save')
            if dialog.result is not None:
                self.app.set_note(rows[0]['id'], dialog.result['note'])
