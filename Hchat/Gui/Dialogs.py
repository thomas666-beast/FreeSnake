"""
Dialogs of the Hyphae Chat GUI.
"""

import tkinter as tk
from tkinter import messagebox, ttk


class FormDialog(tk.Toplevel):
    """Small modal form. fields = [(key, label, required)]."""

    def __init__(self, parent, title, fields, initial=None, ok_text='OK', intro=''):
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
            entry = ttk.Entry(body, textvariable=var, width=52)
            entry.grid(row=row, column=1, sticky='ew', pady=3)
            first = first or entry
            row += 1

        buttons = ttk.Frame(body)
        buttons.grid(row=row, column=0, columnspan=2, sticky='e', pady=(12, 0))
        ttk.Button(buttons, text='Cancel', command=self.destroy).pack(side='right')
        ttk.Button(buttons, text=ok_text, command=self._ok).pack(side='right', padx=(0, 6))

        self.bind('<Return>', lambda _event: self._ok())
        self.bind('<Escape>', lambda _event: self.destroy())
        self.grab_set()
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


class CardDialog(tk.Toplevel):
    """Shows a card as one line of text with a Copy button."""

    def __init__(self, parent, contact, card):
        super().__init__(parent)
        self.title('My card for {0}'.format(contact))
        self.transient(parent)
        self._parent, self._card = parent, card

        body = ttk.Frame(self, padding=12)
        body.pack(fill='both', expand=True)
        ttk.Label(body, wraplength=520, justify='left', text=(
            'Give this card to {0}, in a way you trust (a friend on your Darknet, another encrypted '
            'chat). It holds the address and the secret key of what you write to {0}: whoever has it can '
            'read those messages.\n\n{0} imports it with "Import card".').format(contact)).pack(anchor='w')
        self._text = tk.Text(body, width=70, height=6, wrap='char')
        self._text.pack(fill='both', expand=True, pady=8)
        self._text.insert('1.0', card)
        self._text.config(state='disabled')

        buttons = ttk.Frame(body)
        buttons.pack(fill='x')
        ttk.Button(buttons, text='Close', command=self.destroy).pack(side='right')
        ttk.Button(buttons, text='Copy', command=self._copy).pack(side='right', padx=(0, 6))
        self.bind('<Escape>', lambda _event: self.destroy())

    def _copy(self):
        self._parent.clipboard_clear()
        self._parent.clipboard_append(self._card)
