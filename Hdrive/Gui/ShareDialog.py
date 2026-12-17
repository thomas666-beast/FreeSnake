"""
Dialog that shows what to give to the people you share with.
"""

import tkinter as tk
from tkinter import ttk


class ShareDialog(tk.Toplevel):
    def __init__(self, parent, app, code, links, count, skipped, name):
        super().__init__(parent)
        self.title('Share: {0}'.format(name))
        self.transient(parent)
        self.app = app
        self.texts = {'code': code, 'links': links}
        self.mode = tk.StringVar(value='code')

        body = ttk.Frame(self, padding=12)
        body.pack(fill='both', expand=True)
        summary = '{0} file{1} in this share.'.format(count, '' if count == 1 else 's')
        if skipped:
            summary += ' {0} not shared because they are not uploaded yet.'.format(skipped)
        ttk.Label(body, text=summary).pack(anchor='w')
        ttk.Label(body, wraplength=640, justify='left', foreground='#a33', text=(
            'Anybody who has this text can download and read these files, and can pass it on. It is not private. '
            'Hyphanet can not delete a file afterwards.')).pack(anchor='w', pady=(4, 8))

        choose = ttk.Frame(body)
        choose.pack(fill='x')
        ttk.Radiobutton(choose, text='Share code (for people who use Hyphae Drive: one paste, whole folders)',
                        variable=self.mode, value='code', command=self._refresh).pack(anchor='w')
        ttk.Radiobutton(choose, text='Plain links (anybody with a Hyphanet node: one link per file)',
                        variable=self.mode, value='links', command=self._refresh).pack(anchor='w')

        frame = ttk.Frame(body)
        frame.pack(fill='both', expand=True, pady=8)
        self.box = tk.Text(frame, width=86, height=12, wrap='char', font=('TkFixedFont', 9))
        scroll = ttk.Scrollbar(frame, orient='vertical', command=self.box.yview)
        self.box.configure(yscrollcommand=scroll.set)
        self.box.pack(side='left', fill='both', expand=True)
        scroll.pack(side='right', fill='y')

        buttons = ttk.Frame(body)
        buttons.pack(fill='x')
        ttk.Button(buttons, text='Close', command=self.destroy).pack(side='right')
        ttk.Button(buttons, text='Copy', command=self._copy).pack(side='right', padx=6)
        self.btn_short = ttk.Button(buttons, text='Make a short code...', command=self._publish)
        self.btn_short.pack(side='left')
        self.lbl_info = ttk.Label(buttons, text='', foreground='#555')
        self.lbl_info.pack(side='left', padx=8)
        self.bind('<Escape>', lambda _event: self.destroy())
        self._refresh()

    def _refresh(self):
        text = self.texts[self.mode.get()]
        self.box.config(state='normal')
        self.box.delete('1.0', 'end')
        self.box.insert('1.0', text)
        self.box.config(state='disabled')
        long_code = self.mode.get() == 'code' and len(text) > 600 and not text.startswith('hdrive1:CHK@')
        self.btn_short.config(state='normal' if long_code and self.app.connected else 'disabled')
        self.lbl_info.config(text='{0} characters'.format(len(text)) + ('   (long: a short code is easier to send)' if long_code else ''))

    def _copy(self):
        self.app.root.clipboard_clear()
        self.app.root.clipboard_append(self.texts[self.mode.get()])
        self.app.log('share text copied')

    def _publish(self):
        self.btn_short.config(state='disabled')
        self.lbl_info.config(text='inserting the list, this can take a minute...')
        self.app.publish_share(self.texts['code'], self._published)

    def _published(self, short):
        if short:
            self.texts['code'] = short
        if self.winfo_exists():
            self.mode.set('code')
            self._refresh()
