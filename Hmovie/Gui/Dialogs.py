"""
Dialogs of the Hyphae Movie GUI.
"""

import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk

from Hmovie.Base.Naming import guess_episode

from . import Pickers

VIDEO_TYPES = [('Video files', '*.mp4 *.mkv *.webm *.avi *.mov *.m4v *.ogv *.mpg *.mpeg *.ts'), ('All files', '*')]


class _Modal(tk.Toplevel):
    """A modal dialog the careful way: the grab is taken when the window is on the screen (not before), and it is
    released before the window is destroyed. Doing it in another order is a known source of X11 errors."""

    def _modal(self):
        try:
            self.wait_visibility()
            self.grab_set()
        except tk.TclError:
            pass                                             # the dialog still works without the grab

    def destroy(self):
        try:
            self.grab_release()
            self.withdraw()                                  # let the window manager unmap it first ...
            self.update_idletasks()                          # ... and let Tk handle what the manager answers
        except tk.TclError:
            pass
        super().destroy()


class FormDialog(_Modal):
    """Small modal form. fields = [(key, label, required)]. result = {key: text} or None."""

    def __init__(self, parent, title, fields, initial=None, ok_text='OK', intro='', width=52):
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
        row = 0
        if intro:
            ttk.Label(body, text=intro, foreground='#555', wraplength=460, justify='left').grid(
                row=0, column=0, columnspan=2, sticky='w', pady=(0, 8))
            row = 1
        first = None
        for key, label, required in fields:
            ttk.Label(body, text=label + (' *' if required else '')).grid(
                row=row, column=0, sticky='w', pady=3, padx=(0, 8))
            var = tk.StringVar(value=initial.get(key, ''))
            self._vars[key] = var
            entry = ttk.Entry(body, textvariable=var, width=width)
            entry.grid(row=row, column=1, sticky='ew', pady=3)
            first = first or entry
            row += 1

        buttons = ttk.Frame(body)
        buttons.grid(row=row, column=0, columnspan=2, sticky='e', pady=(12, 0))
        ttk.Button(buttons, text='Cancel', command=self.destroy).pack(side='right')
        ttk.Button(buttons, text=ok_text, command=self._ok).pack(side='right', padx=(0, 6))

        self.bind('<Return>', lambda _event: self._ok())
        self.bind('<Escape>', lambda _event: self.destroy())
        self._modal()
        if first:
            first.focus_set()
        self.wait_window(self)

    def _ok(self):
        values = {key: var.get().strip() for key, var in self._vars.items()}
        missing = [label for key, label, required in self._fields if required and not values[key]]
        if missing:
            messagebox.showwarning('Missing value', 'Please fill in: ' + ', '.join(missing), parent=self)
            return
        self.result = values
        self.destroy()


class TitleDialog(_Modal):
    """Title, year, description (several lines) and, for a new movie, its video file.

    result = {'title', 'year', 'description', 'video'}  (None when cancelled)."""

    def __init__(self, parent, heading, initial=None, ok_text='Create', with_video=False):
        super().__init__(parent)
        self.title(heading)
        self.transient(parent)
        self.result = None
        self._with_video = with_video
        initial = initial or {}

        body = ttk.Frame(self, padding=12)
        body.pack(fill='both', expand=True)
        body.columnconfigure(1, weight=1)

        self._title = tk.StringVar(value=initial.get('title', ''))
        self._year = tk.StringVar(value=initial.get('year', ''))
        self._video = tk.StringVar(value=initial.get('video', ''))
        row = 0
        ttk.Label(body, text='Title *').grid(row=row, column=0, sticky='w', pady=3, padx=(0, 8))
        title_entry = ttk.Entry(body, textvariable=self._title, width=60)
        title_entry.grid(row=row, column=1, columnspan=2, sticky='ew', pady=3)
        row += 1
        ttk.Label(body, text='Year').grid(row=row, column=0, sticky='w', pady=3, padx=(0, 8))
        ttk.Entry(body, textvariable=self._year, width=8).grid(row=row, column=1, sticky='w', pady=3)
        row += 1
        if with_video:
            ttk.Label(body, text='Video file *').grid(row=row, column=0, sticky='w', pady=3, padx=(0, 8))
            ttk.Entry(body, textvariable=self._video, width=50).grid(row=row, column=1, sticky='ew', pady=3)
            ttk.Button(body, text='Browse...', command=self._browse).grid(row=row, column=2, padx=(6, 0))
            row += 1
        ttk.Label(body, text='Description').grid(row=row, column=0, sticky='nw', pady=3, padx=(0, 8))
        text_frame = ttk.Frame(body)
        text_frame.grid(row=row, column=1, columnspan=2, sticky='nsew', pady=3)
        body.rowconfigure(row, weight=1)
        self._description = tk.Text(text_frame, width=60, height=9, wrap='word', font=('TkDefaultFont', 10))
        scroll = ttk.Scrollbar(text_frame, orient='vertical', command=self._description.yview)
        self._description.configure(yscrollcommand=scroll.set)
        self._description.pack(side='left', fill='both', expand=True)
        scroll.pack(side='right', fill='y')
        self._description.insert('1.0', initial.get('description', ''))
        row += 1

        buttons = ttk.Frame(body)
        buttons.grid(row=row, column=0, columnspan=3, sticky='e', pady=(12, 0))
        ttk.Button(buttons, text='Cancel', command=self.destroy).pack(side='right')
        ttk.Button(buttons, text=ok_text + '  (Ctrl+Enter)', command=self._ok).pack(side='right', padx=(0, 6))

        self.bind('<Control-Return>', lambda _event: self._ok())     # Enter is for new lines of the description
        self.bind('<Escape>', lambda _event: self.destroy())
        self._modal()
        title_entry.focus_set()
        self.wait_window(self)

    def _browse(self):
        path = Pickers.open_file(self, 'Choose the video', VIDEO_TYPES)
        if path:
            self._video.set(path)
            if not self._title.get().strip():                     # a title from the file name
                self._title.set(guess_episode(Path(path).name)[2] or Path(path).stem)

    def _ok(self):
        values = {'title': self._title.get().strip(), 'year': self._year.get().strip(),
                  'video': self._video.get().strip(),
                  'description': self._description.get('1.0', 'end-1c').strip()}
        missing = [name for name, needed in (('Title', True), ('Video file', self._with_video))
                   if needed and not values[name.split()[0].lower()]]
        if missing:
            messagebox.showwarning('Missing value', 'Please fill in: ' + ', '.join(missing), parent=self)
            return
        self.result = values
        self.destroy()


class EpisodeDialog(_Modal):
    """Season, episode number, title and description of one episode. result = dict or None."""

    def __init__(self, parent, initial):
        super().__init__(parent)
        self.title('Episode')
        self.transient(parent)
        self.resizable(False, False)
        self.result = None

        body = ttk.Frame(self, padding=12)
        body.pack(fill='both', expand=True)
        self._season = tk.StringVar(value=str(initial.get('season', 1)))
        self._number = tk.StringVar(value=str(initial.get('number', 1)))
        self._title = tk.StringVar(value=initial.get('title', ''))
        numbers = ttk.Frame(body)
        numbers.grid(row=0, column=0, columnspan=2, sticky='w')
        ttk.Label(numbers, text='Season').pack(side='left')
        ttk.Entry(numbers, textvariable=self._season, width=5).pack(side='left', padx=(6, 18))
        ttk.Label(numbers, text='Episode').pack(side='left')
        ttk.Entry(numbers, textvariable=self._number, width=5).pack(side='left', padx=6)
        ttk.Label(body, text='Title').grid(row=1, column=0, sticky='w', pady=6, padx=(0, 8))
        title_entry = ttk.Entry(body, textvariable=self._title, width=54)
        title_entry.grid(row=1, column=1, sticky='ew')
        ttk.Label(body, text='Description').grid(row=2, column=0, sticky='nw', padx=(0, 8))
        self._description = tk.Text(body, width=54, height=7, wrap='word', font=('TkDefaultFont', 10))
        self._description.grid(row=2, column=1, sticky='nsew')
        self._description.insert('1.0', initial.get('description', ''))

        buttons = ttk.Frame(body)
        buttons.grid(row=3, column=0, columnspan=2, sticky='e', pady=(12, 0))
        ttk.Button(buttons, text='Cancel', command=self.destroy).pack(side='right')
        ttk.Button(buttons, text='Save  (Ctrl+Enter)', command=self._ok).pack(side='right', padx=(0, 6))
        self.bind('<Control-Return>', lambda _event: self._ok())
        self.bind('<Escape>', lambda _event: self.destroy())
        self._modal()
        title_entry.focus_set()
        self.wait_window(self)

    def _ok(self):
        try:
            season, number = int(self._season.get()), int(self._number.get())
        except ValueError:
            messagebox.showwarning('Invalid value', 'Season and episode must be numbers.', parent=self)
            return
        if season < 0 or number < 1:
            messagebox.showwarning('Invalid value', 'The season is 0 or more, the episode 1 or more.', parent=self)
            return
        self.result = {'season': season, 'number': number, 'title': self._title.get().strip(),
                       'description': self._description.get('1.0', 'end-1c').strip()}
        self.destroy()


class LinkDialog(tk.Toplevel):
    """Shows a link with a Copy button."""

    def __init__(self, parent, heading, text, link):
        super().__init__(parent)
        self.title(heading)
        self.transient(parent)
        self._parent, self._link = parent, link

        body = ttk.Frame(self, padding=12)
        body.pack(fill='both', expand=True)
        ttk.Label(body, text=text, wraplength=560, justify='left').pack(anchor='w')
        entry = ttk.Entry(body, width=80)
        entry.pack(fill='x', pady=10)
        entry.insert(0, link)
        entry.config(state='readonly')
        buttons = ttk.Frame(body)
        buttons.pack(fill='x')
        ttk.Button(buttons, text='Close', command=self.destroy).pack(side='right')
        ttk.Button(buttons, text='Copy the link', command=self._copy).pack(side='right', padx=(0, 6))
        self.bind('<Escape>', lambda _event: self.destroy())
        self._copy()                                   # most people want it in the clipboard right away

    def _copy(self):
        self._parent.clipboard_clear()
        self._parent.clipboard_append(self._link)
