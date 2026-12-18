"""
Hyphae menu (Tkinter): choose an app, open it, come back to the menu.

    python -m Hyphae

* Every app is started as a program of its own (see Apps.py). A crash of one app never touches the menu
  or the other apps, and every app still runs on its own: python -m Hchat.Gui.ChatGui
* "Hide this menu while an app is open" (off by default, so the menu is never lost): the menu hides
  when you open an app and comes back when the app is closed.
* An app that stops with an error is reported with the end of its log; the logs are in
  ~/.config/hyphae/logs/ (menu-<app>-<date>.log: what the app printed; <app>-<date>.log: the app's own log).
* The menu shows if the Hyphanet node answers on its FCP and fproxy ports.
* The logo is Hyphae/assets/hyphae-logo.png, every card shows the icon of its app (Hyphae/assets/icons, see
  Icon.py); without the files the menu works the same.
"""

import configparser
import queue
import threading
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk

from . import Icon, XGuard
from .Apps import (APPS, CONFIG_DIR, DEFAULT_FCP_PORT, DEFAULT_FPROXY_PORT, DEFAULT_HOST, LauncherError, Runner,
                   describe_setup, is_installed, log_path, missing_modules, port_open, tail)

BRAND = 'Hyphae'                # the name in the title of the window and in the dialogs
TAGLINE = 'apps for Hyphanet'
TICK_MS = 500
NODE_CHECK_MS = 5000
LOGO_SIZE = 64
CARD_ICON_SIZE = 48
COLUMNS = 3                     # 7 apps in 3 rows: the menu fits on a screen 768 pixels high
GUI_CONFIG_FILE = CONFIG_DIR / 'gui.conf'

SECURITY = (
    'Do not play, open or run anything that comes from people you do not trust.\n\n'
    'This software is a tool, not a shield. It cannot protect you if you do not protect yourself.\n\n'
    '- Hyphanet hides who you are; it does not make a file safe. A video, an audio file or a website from a '
    'stranger is as dangerous as from anywhere else.\n'
    '- Hyphae Tube and Hyphae Movie hand videos to the player WITHOUT the filter of the Hyphanet web proxy.\n'
    '- Your private keys are in ~/.config/hyphae/. Anybody who can read that folder can publish in your name.\n'
    '- Keep the node, mpv and ffmpeg up to date.\n\n'
    'The README has the details (section "Security and privacy in depth").')


class Settings(object):
    DEFAULTS = {'hide': 'no', 'host': DEFAULT_HOST, 'fcp_port': str(DEFAULT_FCP_PORT),
                'fproxy_port': str(DEFAULT_FPROXY_PORT)}

    def __init__(self, path=GUI_CONFIG_FILE):
        self.path = Path(path)
        self._parser = configparser.ConfigParser()
        self._parser.read(str(self.path))
        if not self._parser.has_section('menu'):
            self._parser.add_section('menu')

    def get(self, key):
        return self._parser.get('menu', key, fallback=self.DEFAULTS[key])

    def set(self, key, value):
        self._parser.set('menu', key, str(value))

    def save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with open(str(self.path), 'w') as handle:
            self._parser.write(handle)


class TextDialog(tk.Toplevel):
    """A read-only text with a Close button."""

    def __init__(self, parent, title, text, width=86, height=22):
        super().__init__(parent)
        self.title(title)
        self.transient(parent)
        body = ttk.Frame(self, padding=10)
        body.pack(fill='both', expand=True)
        box = tk.Text(body, width=width, height=height, wrap='word', font=('TkFixedFont', 9))
        scroll = ttk.Scrollbar(body, orient='vertical', command=box.yview)
        box.configure(yscrollcommand=scroll.set)
        box.insert('1.0', text)
        box.config(state='disabled')
        box.pack(side='left', fill='both', expand=True)
        scroll.pack(side='right', fill='y')
        buttons = ttk.Frame(self, padding=(10, 0, 10, 10))
        buttons.pack(fill='x')
        ttk.Button(buttons, text='Close', command=self.destroy).pack(side='right')
        self.bind('<Escape>', lambda _event: self.destroy())


class Launcher(object):
    def __init__(self, root, runner=None, settings=None, apps=APPS):
        self.root = root
        self.apps = apps
        self.runner = runner or Runner()
        self.settings = settings or Settings()
        self.cards = {}
        self.events = queue.Queue()             # results of the threads: ('node', fcp, fproxy) / ('setup', missing)
        self._node_busy = False
        self._setup_busy = False
        self.node_state = (None, None)
        self.logo = Icon.load_icon('hyphae', LOGO_SIZE) or Icon.load(LOGO_SIZE)   # None when the files are not there
        self.card_icons = {app.key: Icon.load_icon(app.key, CARD_ICON_SIZE) for app in apps}

        self.root.title(BRAND)
        self.hide_var = tk.StringVar(value=self.settings.get('hide'))
        self._build()
        self._refresh_cards()
        self.root.update_idletasks()                # the window is as big as its content needs, never smaller
        self.root.minsize(max(self.root.winfo_reqwidth(), 860), self.root.winfo_reqheight())
        self.root.protocol('WM_DELETE_WINDOW', self.on_close)
        self._tick()
        self._node_check()

    # ---- window -----------------------------------------------------------
    def _build(self):
        header = ttk.Frame(self.root, padding=(14, 12, 14, 4))
        header.pack(fill='x')
        if self.logo is not None:
            ttk.Label(header, image=self.logo).pack(side='left', padx=(0, 10))
        ttk.Label(header, text=BRAND, font=('TkDefaultFont', 18, 'bold')).pack(side='left')
        ttk.Label(header, text=TAGLINE, foreground='#666').pack(side='left', padx=12, pady=(8, 0))
        self.lbl_node = ttk.Label(header, text='node: checking...', foreground='#777')
        self.lbl_node.pack(side='right')

        grid = ttk.Frame(self.root, padding=(10, 6))
        grid.pack(fill='both', expand=True)
        for column in range(COLUMNS):
            grid.columnconfigure(column, weight=1, uniform='cards')
        for index, app in enumerate(self.apps):
            card = ttk.LabelFrame(grid, text=app.title, padding=10)
            card.grid(row=index // COLUMNS, column=index % COLUMNS, sticky='nsew', padx=6, pady=6)
            if self.card_icons.get(app.key) is not None:
                ttk.Label(card, image=self.card_icons[app.key]).pack(side='left', anchor='n', padx=(0, 10))
            text = ttk.Frame(card)
            text.pack(side='left', fill='both', expand=True)
            ttk.Label(text, text=app.description, wraplength=200, justify='left').pack(anchor='w', fill='x')
            status = ttk.Label(text, text='', foreground='#777')
            status.pack(anchor='w', pady=(6, 4))
            buttons = ttk.Frame(text)
            buttons.pack(anchor='w')
            open_button = ttk.Button(buttons, text='Open', width=10, command=lambda a=app: self._open(a))
            open_button.pack(side='left')
            log_button = ttk.Button(buttons, text='Log', width=6, command=lambda a=app: self._show_log(a))
            log_button.pack(side='left', padx=6)
            self.cards[app.key] = {'status': status, 'open': open_button, 'log': log_button}

        options = ttk.Frame(self.root, padding=(14, 0, 14, 4))
        options.pack(fill='x')
        ttk.Checkbutton(options, text='Hide this menu while an app is open (it comes back when you close the app)',
                        variable=self.hide_var, onvalue='yes', offvalue='no', command=self._save_hide).pack(anchor='w')

        bottom = ttk.Frame(self.root, padding=(14, 4, 14, 12))
        bottom.pack(fill='x')
        ttk.Button(bottom, text='Check setup', command=self._check_setup).pack(side='left')
        ttk.Button(bottom, text='Security notes', command=self._security).pack(side='left', padx=6)
        ttk.Button(bottom, text='Quit', command=self.on_close).pack(side='right')

    def _refresh_cards(self):
        for app in self.apps:
            widgets = self.cards[app.key]
            installed = is_installed(app, self.runner.root)
            running = self.runner.is_running(app)
            if not installed:
                widgets['status'].config(text='not installed (files not found)', foreground='#a33')
            elif running:
                widgets['status'].config(text='open (process {0})'.format(self.runner.pid(app)), foreground='#2a7')
            else:
                widgets['status'].config(text='ready', foreground='#999')
            widgets['open'].config(state='normal' if installed and not running else 'disabled',
                                   text='Running' if running else 'Open')
            widgets['log'].config(state='normal' if log_path(app, self.runner.log_dir).exists() else 'disabled')

    # ---- opening and closing apps -----------------------------------------
    def _open(self, app):
        try:
            self.runner.start(app)
        except LauncherError as error:
            messagebox.showerror(BRAND, str(error), parent=self.root)
            return
        self._refresh_cards()
        if self.hide_var.get() == 'yes':
            self.root.withdraw()

    def _show(self):
        self.root.deiconify()
        self.root.lift()

    def _tick(self):
        try:
            for finished in self.runner.poll():
                self._show()
                if finished.failed:
                    messagebox.showerror(
                        '{0} stopped'.format(finished.app.title),
                        '{0} ended with an error (code {1}).\n\nThe end of its log:\n\n{2}\n\n'
                        '(the whole log: the Log button of the app)'.format(
                            finished.app.title, finished.code, finished.log or '(empty)'), parent=self.root)
            self._refresh_cards()
            if self.hide_var.get() == 'yes' and not self.runner.running() and str(self.root.state()) == 'withdrawn':
                self._show()
            self._events()
        finally:
            self.root.after(TICK_MS, self._tick)

    def _show_log(self, app):
        text = tail(log_path(app, self.runner.log_dir), lines=80, limit=20000)
        TextDialog(self.root, 'Log of {0}'.format(app.title), text or '(empty)')

    # ---- node, setup ------------------------------------------------------
    def _node_check(self):
        if not self._node_busy:
            self._node_busy = True
            host = self.settings.get('host')
            try:
                fcp, fproxy = int(self.settings.get('fcp_port')), int(self.settings.get('fproxy_port'))
            except ValueError:
                fcp, fproxy = DEFAULT_FCP_PORT, DEFAULT_FPROXY_PORT

            def work():
                self.events.put(('node', port_open(host, fcp), port_open(host, fproxy)))

            threading.Thread(target=work, daemon=True).start()
        self.root.after(NODE_CHECK_MS, self._node_check)

    def _events(self):
        try:
            while True:
                event = self.events.get_nowait()
                if event[0] == 'node':
                    self._node_busy = False
                    self.node_state = (event[1], event[2])
                    self._show_node()
                elif event[0] == 'setup':
                    self._setup_busy = False
                    TextDialog(self.root, 'Check setup', describe_setup(event[1], self.apps, self.runner.root))
        except queue.Empty:
            pass

    def _show_node(self):
        fcp, fproxy = self.node_state
        if fcp and fproxy:
            self.lbl_node.config(text='node: running', foreground='#2a7')
        elif fcp or fproxy:
            self.lbl_node.config(text='node: {0} answers, {1} does not'.format(
                'FCP' if fcp else 'fproxy', 'fproxy' if fcp else 'FCP'), foreground='#c80')
        else:
            self.lbl_node.config(text='node: not running (start Hyphanet)', foreground='#a33')

    def _check_setup(self):
        if self._setup_busy:
            return
        self._setup_busy = True
        needs = [name for app in self.apps for name in app.needs]

        def work():
            self.events.put(('setup', missing_modules(needs)))

        threading.Thread(target=work, daemon=True).start()

    def _security(self):
        TextDialog(self.root, 'Security notes', SECURITY, width=76, height=17)

    # ---- settings, closing ------------------------------------------------
    def _save_hide(self):
        self.settings.set('hide', self.hide_var.get())
        self.settings.save()

    def on_close(self):
        running = self.runner.running()
        if running and not messagebox.askyesno(
                BRAND, 'These apps are open: {0}.\n\nThey stay open when the menu closes. Quit the menu?'.format(
                    ', '.join(app.title for app in running)), parent=self.root):
            return
        self.settings.save()
        self.root.destroy()


def main():
    root = tk.Tk(className='hyphae')                  # the window class (Linux, BSD): the icon in the task bar
    XGuard.install()                                              # a closed window must not end the program
    XGuard.watch_windows(root)                                    # ... and an error says which window it was
    Icon.apply_icon(root, 'hyphae')                               # the icon of the window (if the files are there)
    Launcher(root)
    root.mainloop()


if __name__ == '__main__':
    main()
