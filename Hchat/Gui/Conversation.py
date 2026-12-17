"""
The conversation with one contact: messages filtered by date and words, and the composer.
"""

import tkinter as tk
from tkinter import ttk

from collections import Counter

from Hchat.Base.DataBase import MessageModel
from Hchat.Base.Protocol import MAX_BLOB_BYTES, plan, split_text

from .Common import PRESETS, human_clock, human_day, local_range

FILTER_DELAY_MS = 300


class Conversation(ttk.Frame):
    def __init__(self, parent, app):
        super().__init__(parent, padding=(6, 0, 0, 0))
        self.app = app
        self.contact = None
        self._highlight = set()         # ids of messages that were unread when they were shown
        self._filter_job = None
        self._build()

    # ---- widgets ----------------------------------------------------------
    def _build(self):
        self.lbl_title = ttk.Label(self, text='Choose a contact', font=('TkDefaultFont', 12, 'bold'))
        self.lbl_title.pack(anchor='w')

        bar = ttk.Frame(self)
        bar.pack(fill='x', pady=(4, 4))
        ttk.Label(bar, text='Date').pack(side='left')
        self.preset_var = tk.StringVar(value=PRESETS[0])
        self.combo = ttk.Combobox(bar, textvariable=self.preset_var, values=PRESETS, state='readonly', width=12)
        self.combo.pack(side='left', padx=4)
        self.combo.bind('<<ComboboxSelected>>', lambda _event: self._preset_changed())
        self.from_var, self.to_var = tk.StringVar(), tk.StringVar()
        self.from_entry = ttk.Entry(bar, textvariable=self.from_var, width=11, state='disabled')
        self.to_entry = ttk.Entry(bar, textvariable=self.to_var, width=11, state='disabled')
        self.from_entry.pack(side='left')
        ttk.Label(bar, text='to').pack(side='left', padx=3)
        self.to_entry.pack(side='left')
        ttk.Label(bar, text='Search').pack(side='left', padx=(14, 4))
        self.search_var = tk.StringVar()
        ttk.Entry(bar, textvariable=self.search_var, width=22).pack(side='left')
        for var in (self.from_var, self.to_var, self.search_var):
            var.trace_add('write', lambda *_args: self._filter_changed())
        ttk.Button(bar, text='Clear', command=self.clear_filters).pack(side='left', padx=6)
        self.lbl_count = ttk.Label(bar, text='', foreground='#777')
        self.lbl_count.pack(side='right')

        view = ttk.Frame(self)
        view.pack(fill='both', expand=True)
        self.text = tk.Text(view, wrap='word', state='disabled', padx=8, pady=6, spacing3=3,
                            font=('TkDefaultFont', 10))
        scroll = ttk.Scrollbar(view, orient='vertical', command=self.text.yview)
        self.text.configure(yscrollcommand=scroll.set)
        self.text.pack(side='left', fill='both', expand=True)
        scroll.pack(side='right', fill='y')
        self.text.tag_configure('day', justify='center', foreground='#888', spacing1=10, spacing3=6)
        self.text.tag_configure('time', foreground='#999')
        self.text.tag_configure('in', foreground='#1d5fa8', font=('TkDefaultFont', 10, 'bold'))
        self.text.tag_configure('out', foreground='#2a7a3b', font=('TkDefaultFont', 10, 'bold'))
        self.text.tag_configure('unread', background='#fff3c4')
        self.text.tag_configure('pending', foreground='#999', font=('TkDefaultFont', 10, 'italic'))

        composer = ttk.Frame(self)
        composer.pack(fill='x', pady=(6, 0))
        self.entry = tk.Text(composer, height=3, wrap='word', font=('TkDefaultFont', 10))
        self.entry.pack(side='left', fill='x', expand=True)
        self.entry.bind('<Control-Return>', lambda _event: self._send() or 'break')
        self.entry.bind('<KeyRelease>', lambda _event: self._count())
        side = ttk.Frame(composer)
        side.pack(side='left', padx=(6, 0))
        self.btn_send = ttk.Button(side, text='Send', command=self._send)
        self.btn_send.pack(fill='x')
        self.lbl_counter = ttk.Label(side, text='Ctrl+Enter', foreground='#888')
        self.lbl_counter.pack()
        self.app.add_listener(self.update_buttons)
        self.update_buttons()

    def update_buttons(self):
        can_send = (self.contact is not None and bool(self.contact['out_pub']) and self.app.connected
                    and self.app.chat is not None and not self.app.busy)
        self.btn_send.config(state='normal' if can_send else 'disabled')

    # ---- filters ----------------------------------------------------------
    def _preset_changed(self):
        state = 'normal' if self.preset_var.get() == 'Custom' else 'disabled'
        self.from_entry.config(state=state)
        self.to_entry.config(state=state)
        self.reload()

    def _filter_changed(self):
        if self._filter_job is not None:
            self.after_cancel(self._filter_job)
        self._filter_job = self.after(FILTER_DELAY_MS, self.reload)

    def clear_filters(self):
        self.preset_var.set(PRESETS[0])
        for var in (self.from_var, self.to_var, self.search_var):
            var.set('')
        self._preset_changed()

    # ---- messages ---------------------------------------------------------
    def show(self, contact):
        """Open the conversation with `contact` (a dict of the contact table) or close it."""
        self._keep_draft()                                   # what you were typing waits for you
        self.contact = contact
        self._highlight = set()
        self.lbl_title.config(text=contact['name'] if contact else 'Choose a contact')
        self.entry.delete('1.0', 'end')
        if contact:
            self.entry.insert('1.0', self.app.drafts.pop(contact['name'], ''))
        self._count()
        self.reload()
        self.update_buttons()
        if contact:
            self.entry.focus_set()

    def _keep_draft(self):
        if self.contact:
            draft = self.entry.get('1.0', 'end-1c')
            if draft.strip():
                self.app.drafts[self.contact['name']] = draft
            else:
                self.app.drafts.pop(self.contact['name'], None)

    def _pending_lines(self):
        """The texts of this contact that are still being sent. The app keeps them, so they stay when
        you switch to another contact and back. A part that is already in the database is not shown twice."""
        entries = self.app.pending.get(self.contact['name'], [])
        if not entries:
            return []
        stored = MessageModel(self.app.db).select(self.contact['id'], since=min(e['started'] for e in entries))
        done = Counter(row['text'] for row in stored if row['direction'] == 'out')
        lines = []
        for entry in entries:
            for text in entry['texts']:
                if done[text] > 0:
                    done[text] -= 1
                else:
                    lines.append(text)
        return lines

    def reload(self):
        self._filter_job = None
        self.text.config(state='normal')
        self.text.delete('1.0', 'end')
        if not self.contact or not self.app.db:
            self.text.config(state='disabled')
            self.lbl_count.config(text='')
            return

        try:
            since, until = local_range(self.preset_var.get(), self.from_var.get(), self.to_var.get())
        except ValueError:
            self.lbl_count.config(text='dates as YYYY-MM-DD')
            self.text.config(state='disabled')
            return
        rows = MessageModel(self.app.db).select(self.contact['id'], since, until, self.search_var.get())

        label = self.contact['peer_name'] or self.contact['name']
        unread = [row['id'] for row in rows if row['direction'] == 'in' and not row['is_read']]
        self._highlight.update(unread)

        last_day, first_unread = None, None
        for row in rows:
            day = human_day(row['sent_at'])
            if day != last_day:
                self.text.insert('end', day + '\n', 'day')
                last_day = day
            if first_unread is None and row['id'] in self._highlight:
                first_unread = self.text.index('end-1c')
            outgoing = row['direction'] == 'out'
            self.text.insert('end', human_clock(row['sent_at']) + '  ', 'time')
            self.text.insert('end', ('You' if outgoing else label) + ':  ', 'out' if outgoing else 'in')
            self.text.insert('end', row['text'] + '\n', ('unread',) if row['id'] in self._highlight else ())
        pending = self._pending_lines()
        for text in pending:
            self.text.insert('end', 'sending...  ' + text + '\n', 'pending')

        self.text.see(first_unread or 'end')                 # land on what is new, or at the end
        self.text.config(state='disabled')
        shown = len(rows) + len(pending)
        filtered = self.preset_var.get() != PRESETS[0] or bool(self.search_var.get().strip())
        self.lbl_count.config(text='{0} message{1}{2}'.format(shown, '' if shown == 1 else 's',
                                                              ' (filtered)' if filtered else ''))
        if unread and self.app.is_active():                   # read only when you are looking at it
            MessageModel(self.app.db).mark_read(self.contact['id'])
            self.app.unread_changed()

    # ---- sending ----------------------------------------------------------
    def _count(self):
        text = self.entry.get('1.0', 'end-1c').strip()
        kind, count = plan(text)
        size = len(text.encode('utf-8'))
        self.lbl_counter.config(text={
            'empty': 'Ctrl+Enter',
            'one': '{0} bytes'.format(size),
            'split': '{0} messages'.format(count),
            'big': 'big: {0} KiB'.format(max(size // 1024, 1)),
            'too long': 'too long (max {0} KiB)'.format(MAX_BLOB_BYTES // 1024)}[kind],
            foreground='#c00' if kind == 'too long' else '#888')

    def _send(self):
        text = self.entry.get('1.0', 'end-1c').strip()
        if not text or self.btn_send.cget('state') == 'disabled':
            return
        kind, _count = plan(text)
        if kind == 'too long':
            self._count()
            return
        shown = [text] if kind == 'one' else (
            split_text(text) if kind == 'split' else ['(big message, {0} KiB)'.format(max(len(text) // 1024, 1))])
        self.entry.delete('1.0', 'end')
        self._count()
        self.app.send(self.contact['name'], text, shown)
        self.reload()

    def restore(self, text):
        """Sending failed: give the text back, so nothing is lost."""
        self.entry.insert('1.0', text + ('\n' if self.entry.get('1.0', 'end-1c').strip() else ''))
        self._count()
        self.entry.focus_set()
