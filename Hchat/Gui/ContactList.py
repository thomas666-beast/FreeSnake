"""
The list of contacts: status, unread messages and the date of the last message.
"""

from tkinter import messagebox, ttk

from Hchat.Base.DataBase import ContactModel, MessageModel

from .Common import human_short
from .Dialogs import FormDialog


def contact_status(contact):
    if not contact['in_pub']:
        return 'needs their card'
    if not contact['out_pub']:
        return 'give your card'
    return 'ready'


class ContactList(ttk.Frame):
    def __init__(self, parent, app, on_select):
        super().__init__(parent, padding=(0, 0, 6, 0))
        self.app = app
        self.on_select = on_select
        self.contacts = {}              # iid -> dict of the contact table
        self._build()
        app.add_listener(self.update_buttons)

    def _build(self):
        ttk.Label(self, text='Contacts', font=('TkDefaultFont', 10, 'bold')).pack(anchor='w', pady=(0, 4))
        table = ttk.Frame(self)
        table.pack(fill='both', expand=True)
        self.tree = ttk.Treeview(table, columns=('name', 'unread', 'last'), show='headings',
                                 selectmode='browse', height=14)
        for key, title, width, anchor in (('name', 'Name', 130, 'w'), ('unread', 'New', 40, 'center'),
                                          ('last', 'Last', 80, 'center')):
            self.tree.heading(key, text=title)
            self.tree.column(key, width=width, anchor=anchor)
        scroll = ttk.Scrollbar(table, orient='vertical', command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        self.tree.pack(side='left', fill='both', expand=True)
        scroll.pack(side='right', fill='y')
        self.tree.bind('<<TreeviewSelect>>', lambda _event: self._selected())
        self.tree.tag_configure('unread', font=('TkDefaultFont', 10, 'bold'))

        self.lbl_status = ttk.Label(self, text='', foreground='#555', wraplength=250, justify='left')
        self.lbl_status.pack(fill='x', pady=(4, 0))

        buttons = ttk.Frame(self)
        buttons.pack(fill='x', pady=(6, 0))
        self.btn_add = ttk.Button(buttons, text='Add contact', command=self.add_contact)
        self.btn_card = ttk.Button(buttons, text='My card', command=self.show_card)
        self.btn_import = ttk.Button(buttons, text='Import card', command=self.import_card)
        self.btn_delete = ttk.Button(buttons, text='Delete', command=self.delete_contact)
        for button in (self.btn_add, self.btn_card, self.btn_import, self.btn_delete):
            button.pack(fill='x', pady=1)
        self.update_buttons()

    def update_buttons(self):
        ready = self.app.chat is not None and not self.app.busy
        selected = self.selected() is not None if hasattr(self, 'contacts') else False

        def state(enabled):
            return 'normal' if enabled else 'disabled'

        self.btn_add.config(state=state(ready))
        self.btn_card.config(state=state(ready and selected and self.app.connected))
        self.btn_import.config(state=state(ready and selected))
        self.btn_delete.config(state=state(ready and selected))

    # ---- list -------------------------------------------------------------
    def reload(self):
        db = self.app.db
        contacts = ContactModel(db).select_all() if db else []
        unread = MessageModel(db).unread_counts() if db else {}
        last = MessageModel(db).last_dates() if db else {}

        selected = self.tree.selection()
        self.tree.delete(*self.tree.get_children())
        ordered = sorted(contacts, key=lambda c: (last.get(c['id']) or '', c['name'].casefold()), reverse=True)
        self.contacts = {str(c['id']): dict(c) for c in ordered}
        for contact in ordered:
            count = unread.get(contact['id'], 0)
            sending = bool(self.app.pending.get(contact['name']))
            self.tree.insert('', 'end', iid=str(contact['id']), tags=('unread',) if count else (),
                             values=(contact['name'], count or '',
                                     'sending...' if sending else human_short(last.get(contact['id']))))
        for iid in selected:
            if iid in self.contacts:
                self.tree.selection_set(iid)
        self._selected(notify=False)

    def selected(self):
        selection = self.tree.selection()
        return self.contacts.get(selection[0]) if selection else None

    def select(self, name):
        for iid, contact in self.contacts.items():
            if contact['name'] == name:
                self.tree.selection_set(iid)
                return

    def _selected(self, notify=True):
        contact = self.selected()
        self.lbl_status.config(text=contact_status(contact) if contact else '')
        self.update_buttons()
        if notify:
            self.on_select(contact)

    # ---- actions ----------------------------------------------------------
    def add_contact(self):
        dialog = FormDialog(self.app.root, 'Add contact',
                            [('name', 'Name of the contact', True),
                             ('card', 'Their card (if you have it)', False)], ok_text='Add',
                            intro='Choose the name you want to see for this person. You can import their '
                                  'card now or later.')
        if not dialog.result:
            return
        values, chat = dialog.result, self.app.chat

        def work():
            if values['card']:
                chat.import_card(values['name'], values['card'])
            else:
                chat.add_contact(values['name'])
            return values['name']

        self.app.submit(work, self._added, status='adding ' + values['name'])

    def _added(self, name):
        self.reload()
        self.select(name)
        if self.app.connected:
            self.show_card()
        else:
            messagebox.showinfo('Contact added', 'Connect to the node, then use "My card" to get the card '
                                'you give to {0}.'.format(name), parent=self.app.root)

    def show_card(self):
        contact = self.selected()
        if not contact:
            return
        chat, name = self.app.chat, contact['name']
        self.app.submit(lambda: chat.my_card(name), lambda card: self._card(name, card),
                        status='making your card')

    def _card(self, name, card):
        from .Dialogs import CardDialog
        self.reload()
        CardDialog(self.app.root, name, card)

    def import_card(self):
        contact = self.selected()
        if not contact:
            return
        dialog = FormDialog(self.app.root, 'Import card',
                            [('card', 'Card of {0}'.format(contact['name']), True)], ok_text='Import',
                            intro='Paste the card that {0} gave you.'.format(contact['name']))
        if not dialog.result:
            return
        chat, name, card = self.app.chat, contact['name'], dialog.result['card']
        self.app.submit(lambda: chat.import_card(name, card), lambda _r: (self.reload(), self.app.check_now()),
                        status='importing the card')

    def delete_contact(self):
        contact = self.selected()
        if not contact:
            return
        if not messagebox.askyesno('Delete contact',
                                   'Delete {0} and all the messages with this contact?\n\nThe messages already '
                                   'in Freenet stay there.'.format(contact['name']), icon='warning',
                                   parent=self.app.root):
            return
        chat, name = self.app.chat, contact['name']
        self.app.submit(lambda: chat.delete_contact(name), lambda _r: self.reload(), status='deleting')
