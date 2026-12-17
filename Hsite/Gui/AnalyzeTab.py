"""
"Analyze" tab: look at a folder before uploading it. No node connection needed.

Shows which files go into the manifest (the site itself), which are uploaded on
their own as CHK and in which order, and reports problems: missing index file,
sub-folders, too many separate files, pages that link to each other.
"""

import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from Hsite.Base.Links import SiteError, order_for_chk
from Hsite.Base.Manifest import Manifest
from Hsite.Base.Separate import DEFAULT_MAX_NUMBER_SEPARATE_FILES
from Hsite.Base.WebSite import WebSite

from .Common import human_size


class AnalyzeTab(ttk.Frame):
    def __init__(self, parent, app):
        super().__init__(parent, padding=(0, 6))
        self.app = app
        self._build()

    def _build(self):
        form = ttk.Frame(self)
        form.pack(fill='x')
        ttk.Label(form, text='Site folder').grid(row=0, column=0, sticky='w', pady=2)
        self.folder_var = tk.StringVar()
        ttk.Entry(form, textvariable=self.folder_var, width=60).grid(row=0, column=1, sticky='ew', padx=6)
        ttk.Button(form, text='Browse...', command=self._browse).grid(row=0, column=2)
        ttk.Label(form, text='Index file').grid(row=1, column=0, sticky='w', pady=2)
        self.index_var = tk.StringVar(value='index.html')
        ttk.Entry(form, textvariable=self.index_var, width=30).grid(row=1, column=1, sticky='w', padx=6)
        form.columnconfigure(1, weight=1)

        buttons = ttk.Frame(self)
        buttons.pack(fill='x', pady=6)
        ttk.Button(buttons, text='Analyze', command=self.analyze).pack(side='left', padx=2)
        self.btn_upload = ttk.Button(buttons, text='Upload this site...', command=self.upload,
                                     state='disabled')
        self.btn_upload.pack(side='left', padx=2)

        table = ttk.Frame(self)
        table.pack(fill='both', expand=True)
        columns = (('order', '#', 40, 'center'), ('name', 'File', 220, 'w'), ('type', 'Type', 150, 'w'),
                   ('size', 'Size', 90, 'center'), ('where', 'Goes to', 140, 'center'))
        self.tree = ttk.Treeview(table, columns=[c[0] for c in columns], show='headings', height=10)
        for key, title, width, anchor in columns:
            self.tree.heading(key, text=title)
            self.tree.column(key, width=width, anchor=anchor)
        scroll = ttk.Scrollbar(table, orient='vertical', command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        self.tree.pack(side='left', fill='both', expand=True)
        scroll.pack(side='right', fill='y')

        self.report = tk.Text(self, height=6, wrap='word', state='disabled', font=('TkDefaultFont', 9))
        self.report.pack(fill='x', pady=(6, 0))

    def _browse(self):
        folder = filedialog.askdirectory(parent=self.app.root, initialdir=self.folder_var.get() or str(Path.home()))
        if folder:
            self.folder_var.set(folder)

    def _write(self, lines):
        self.report.config(state='normal')
        self.report.delete('1.0', 'end')
        self.report.insert('end', '\n'.join(lines))
        self.report.config(state='disabled')

    def analyze(self):
        folder, index = self.folder_var.get().strip(), self.index_var.get().strip()
        self.tree.delete(*self.tree.get_children())
        self.btn_upload.config(state='disabled')
        if not folder or not index:
            self._write(['Choose a folder and the index file.'])
            return

        problems, notes = [], []
        try:
            WebSite._scan(folder, index)                         # folder, index file, sub-folders
            files = WebSite.sort_files_by_size(folder)
        except (OSError, SiteError) as error:
            self._write(['PROBLEM: {0}'.format(error)])
            return
        except ModuleNotFoundError as error:
            self._write(['PROBLEM: {0}'.format(error)])
            return

        manifest = Manifest(files, index, 0, max_size=self.app.settings.manifest_max_size)
        separate = manifest.build()
        try:
            ordered = order_for_chk(separate)
        except SiteError as error:
            problems.append(str(error))
            ordered = separate
        if len(separate) > DEFAULT_MAX_NUMBER_SEPARATE_FILES:
            problems.append('{0} separate files, the maximum is {1}'.format(
                len(separate), DEFAULT_MAX_NUMBER_SEPARATE_FILES))

        for number, item in enumerate(manifest.files, 1):
            self.tree.insert('', 'end', values=(number, item.name, item.metadata_content_type,
                                                human_size(item.size), 'manifest'))
        for number, item in enumerate(ordered, 1):
            self.tree.insert('', 'end', values=(number, item.name, item.metadata_content_type,
                                                human_size(item.size), 'separate (CHK)'))

        notes.append('{0} files, {1} in total.'.format(len(files), human_size(sum(f.size for f in files))))
        notes.append('Manifest: {0} files, {1} of {2} allowed.'.format(
            len(manifest.files), human_size(manifest.size), human_size(self.app.settings.manifest_max_size)))
        notes.append('Separate: {0} files; they are hashed top to bottom, links in the pages are '
                     'replaced by their CHK.'.format(len(separate)))
        pages = [f for f in separate if f.metadata_content_type == 'text/html']
        if pages:
            notes.append('{0} html pages are not in the manifest. Links from them back to manifest files '
                         'will not resolve.'.format(len(pages)))
        self._write(['PROBLEM: ' + p for p in problems] + notes)
        if not problems:
            self.btn_upload.config(state='normal')

    def upload(self):
        self.app.new_site({'folder': self.folder_var.get().strip(), 'index': self.index_var.get().strip(),
                           'name': Path(self.folder_var.get().strip()).name})
