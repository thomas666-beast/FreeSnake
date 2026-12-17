"""
Dialogs of the Hyphae Tube GUI.
"""

import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

VIDEO_TYPES = [('Video files', '*.mp4 *.mkv *.webm *.avi *.mov *.m4v *.ogv'), ('All files', '*')]


class FormDialog(tk.Toplevel):
    """Small modal form. fields = [(key, label, kind, required)], kind: text | readonly."""

    def __init__(self, parent, title, fields, initial=None, ok_text='OK'):
        super().__init__(parent)
        self.title(title)
        self.resizable(False, False)
        self.transient(parent)
        self.result = None
        self._fields = fields
        self._vars = {}
        initial = initial or {}

        body = ttk.Frame(self, padding=12)
        body.grid(sticky='nsew')
        for row, (key, label, kind, required) in enumerate(fields):
            ttk.Label(body, text=label + (' *' if required and kind != 'readonly' else '')).grid(
                row=row, column=0, sticky='w', pady=3, padx=(0, 8))
            var = tk.StringVar(value=initial.get(key, ''))
            self._vars[key] = var
            ttk.Entry(body, textvariable=var, width=52,
                      state='readonly' if kind == 'readonly' else 'normal').grid(row=row, column=1, sticky='ew', pady=3)

        buttons = ttk.Frame(body)
        buttons.grid(row=len(fields), column=0, columnspan=2, sticky='e', pady=(12, 0))
        ttk.Button(buttons, text='Cancel', command=self.destroy).pack(side='right')
        ttk.Button(buttons, text=ok_text, command=self._ok).pack(side='right', padx=(0, 6))

        self.bind('<Return>', lambda _event: self._ok())
        self.bind('<Escape>', lambda _event: self.destroy())
        self.grab_set()
        self.wait_window(self)

    def _ok(self):
        values = {key: var.get().strip() for key, var in self._vars.items()}
        missing = [label for key, label, kind, required in self._fields if required and not values[key]]
        if missing:
            messagebox.showwarning('Missing value', 'Please fill in: ' + ', '.join(missing), parent=self)
            return
        self.result = values
        self.destroy()


class VideoDialog(tk.Toplevel):
    """Name, title, video file and a description with several lines.

    result = {'name', 'title', 'video', 'description'}  (None when cancelled).
    When updating a video (new=False) the video file is optional: empty keeps the current one.
    """

    def __init__(self, parent, title, initial=None, ok_text='Upload', new=True):
        super().__init__(parent)
        self.title(title)
        self.transient(parent)
        self.result = None
        self._new = new
        initial = initial or {}

        body = ttk.Frame(self, padding=12)
        body.grid(sticky='nsew')
        body.columnconfigure(1, weight=1)

        self._name_var = tk.StringVar(value=initial.get('name', ''))
        self._title = tk.StringVar(value=initial.get('title', ''))
        self._video = tk.StringVar(value=initial.get('video', ''))

        ttk.Label(body, text='Name' + (' *' if new else '')).grid(row=0, column=0, sticky='w', pady=3)
        ttk.Entry(body, textvariable=self._name_var, width=60,
                  state='normal' if new else 'readonly').grid(row=0, column=1, columnspan=2, sticky='ew', pady=3)
        ttk.Label(body, text='Title').grid(row=1, column=0, sticky='w', pady=3)
        ttk.Entry(body, textvariable=self._title).grid(row=1, column=1, columnspan=2, sticky='ew', pady=3)
        ttk.Label(body, text='Video file' + (' *' if new else '')).grid(row=2, column=0, sticky='w', pady=3)
        ttk.Entry(body, textvariable=self._video).grid(row=2, column=1, sticky='ew', pady=3)
        ttk.Button(body, text='Browse...', command=self._browse).grid(row=2, column=2, padx=(6, 0))
        if not new:
            ttk.Label(body, text='leave empty to keep the video that is already in Freenet',
                      foreground='#666').grid(row=3, column=1, sticky='w')

        ttk.Label(body, text='Description').grid(row=4, column=0, sticky='nw', pady=(8, 0))
        text_frame = ttk.Frame(body)
        text_frame.grid(row=4, column=1, columnspan=2, sticky='nsew', pady=(8, 0))
        self._text = tk.Text(text_frame, width=62, height=12, wrap='word')
        scroll = ttk.Scrollbar(text_frame, orient='vertical', command=self._text.yview)
        self._text.configure(yscrollcommand=scroll.set)
        self._text.pack(side='left', fill='both', expand=True)
        scroll.pack(side='right', fill='y')
        self._text.insert('1.0', initial.get('description', ''))

        buttons = ttk.Frame(body)
        buttons.grid(row=5, column=0, columnspan=3, sticky='e', pady=(12, 0))
        ttk.Button(buttons, text='Cancel', command=self.destroy).pack(side='right')
        ttk.Button(buttons, text=ok_text, command=self._ok).pack(side='right', padx=(0, 6))

        self.bind('<Escape>', lambda _event: self.destroy())
        self.grab_set()
        self.wait_window(self)

    def _browse(self):
        path = filedialog.askopenfilename(parent=self, title='Video file', filetypes=VIDEO_TYPES,
                                          initialdir=str(Path(self._video.get()).parent)
                                          if self._video.get() else str(Path.home()))
        if path:
            self._video.set(path)
            if not self._title.get().strip():
                self._title.set(Path(path).stem.replace('_', ' '))

    def _ok(self):
        name, video = self._name_var.get().strip(), self._video.get().strip()
        if self._new and not (name and video):
            messagebox.showwarning('Missing value', 'Name and video file are required.', parent=self)
            return
        self.result = {'name': name, 'title': self._title.get().strip() or name, 'video': video,
                       'description': self._text.get('1.0', 'end-1c').strip()}
        self.destroy()
