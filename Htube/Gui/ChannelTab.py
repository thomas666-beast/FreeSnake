"""
"Website" tab: make a freesite with a list of your videos, look at it, and publish it in Hyphanet.

The pages are made by Hchannel (Hchannel/Base), the upload is done by Hsite. This tab only asks for the
settings and starts those two. What the pages look like and what they contain: see Hchannel/Base/Pages.py.

* Generate         writes the website into the folder you chose (no node needed).
* Open locally     opens the generated index.html in your web browser.
* Publish          generates it again, so it is up to date, and uploads it with the connection of this
                   window. The first time it creates the freesite, later it publishes the next version
                   under the same address. A video list entry only appears for videos that are uploaded.
"""

import logging
import tkinter as tk
import webbrowser
from pathlib import Path
from tkinter import colorchooser, filedialog, messagebox, ttk

from Hchannel.Base.Channel import Channel
from Hchannel.Base.Options import PLAYLIST_CHOICES, VIDEO_TAG_CHOICES, parse_options, playlist_types, video_tag_types
from Hchannel.Base.Pages import PLAYLIST_TYPES, ChannelError
from Htube.Base.Core import DB_FILENAME

from .Common import human_date, human_size, open_readonly

LABELS = dict((key, label) for label, key in PLAYLIST_CHOICES)
KEYS = dict(PLAYLIST_CHOICES)
TAG_LABELS = dict((key, label) for label, key in VIDEO_TAG_CHOICES)
TAG_KEYS = dict(VIDEO_TAG_CHOICES)


class ChannelTab(ttk.Frame):
    COLUMNS = (('title', 'Title', 260), ('name', 'Name', 150), ('day', 'Published', 130), ('size', 'Size', 80),
               ('type', 'Type', 110), ('playlist', 'Playlist', 65), ('player', 'Player', 60), ('state', 'On the website', 110))

    def __init__(self, parent, app):
        super().__init__(parent, padding=(0, 6))
        self.app = app
        self._connection = None             # read-only: the list works while an upload keeps the worker busy
        self.vars = {}
        self._build()
        app.add_listener(self.update_buttons)

    # ---- widgets ----------------------------------------------------------
    def _var(self, key, setting):
        self.vars[key] = tk.StringVar(value=self.app.settings.get(setting))
        return self.vars[key]

    def _build(self):
        form = ttk.LabelFrame(self, text='Website', padding=8)
        form.pack(fill='x')
        form.columnconfigure(1, weight=1)

        def row(number, label):
            ttk.Label(form, text=label).grid(row=number, column=0, sticky='w', padx=(0, 8), pady=2)

        row(0, 'Title')
        ttk.Entry(form, textvariable=self._var('title', 'channel_title')).grid(row=0, column=1, columnspan=3, sticky='ew')
        row(1, 'Tagline')
        ttk.Entry(form, textvariable=self._var('tagline', 'channel_tagline')).grid(row=1, column=1, columnspan=3, sticky='ew')

        row(2, 'Folder')
        ttk.Entry(form, textvariable=self._var('folder', 'channel_folder')).grid(row=2, column=1, sticky='ew')
        ttk.Button(form, text='Choose...', command=self.choose_folder).grid(row=2, column=2, padx=(6, 0))
        ttk.Label(form, text='(an empty folder: everything in it is uploaded)', foreground='#777').grid(
            row=2, column=3, sticky='w', padx=8)

        row(3, 'Main colour')
        colour = ttk.Frame(form)
        colour.grid(row=3, column=1, sticky='w')
        ttk.Entry(colour, textvariable=self._var('accent', 'channel_accent'), width=10).pack(side='left')
        self.swatch = tk.Label(colour, width=3, relief='sunken')
        self.swatch.pack(side='left', padx=6)
        ttk.Button(colour, text='Pick...', command=self.pick_colour).pack(side='left')
        self.vars['accent'].trace_add('write', lambda *_args: self._show_swatch())
        self._show_swatch()

        row(4, 'Videos per page')
        per_page = ttk.Spinbox(form, from_=5, to=200, increment=5, width=6, textvariable=self._var('per_page', 'channel_per_page'))
        per_page.grid(row=4, column=1, sticky='w')

        row(5, 'Playlists')
        self.vars['playlists'] = tk.StringVar(value=LABELS.get(self.app.settings.get('channel_playlists'), LABELS['ogg']))
        ttk.Combobox(form, state='readonly', width=22, textvariable=self.vars['playlists'],
                     values=[label for label, _key in PLAYLIST_CHOICES]).grid(row=5, column=1, sticky='w')
        self.vars['playlists'].trace_add('write', lambda *_args: self.refresh())

        row(6, 'Video player')
        self.vars['video_tag'] = tk.StringVar(value=TAG_LABELS.get(self.app.settings.get('channel_video_tag'), TAG_LABELS['none']))
        ttk.Combobox(form, state='readonly', width=22, textvariable=self.vars['video_tag'],
                     values=[label for label, _key in VIDEO_TAG_CHOICES]).grid(row=6, column=1, sticky='w')
        self.vars['video_tag'].trace_add('write', lambda *_args: self.refresh())
        ttk.Label(form, text='(a <video> tag on the page; fproxy cannot filter WebM yet)', foreground='#777').grid(
            row=6, column=2, columnspan=2, sticky='w', padx=8)

        row(7, 'Own stylesheet')
        ttk.Entry(form, textvariable=self._var('css', 'channel_css')).grid(row=7, column=1, sticky='ew')
        css_buttons = ttk.Frame(form)
        css_buttons.grid(row=7, column=2, columnspan=2, sticky='w', padx=(6, 0))
        ttk.Button(css_buttons, text='Choose...', command=self.choose_css).pack(side='left')
        ttk.Button(css_buttons, text='Default', command=lambda: self.vars['css'].set('')).pack(side='left', padx=4)

        row(8, 'Name in Hyphanet')
        ttk.Entry(form, textvariable=self._var('name', 'channel_name'), width=28).grid(row=8, column=1, sticky='w')
        ttk.Label(form, text='(letters, digits, . _ -)', foreground='#777').grid(row=8, column=2, columnspan=2, sticky='w', padx=8)

        actions = ttk.Frame(self)
        actions.pack(fill='x', pady=8)
        self.btn_generate = ttk.Button(actions, text='Generate', command=self.generate)
        self.btn_open = ttk.Button(actions, text='Open locally', command=self.open_local)
        self.btn_publish = ttk.Button(actions, text='Publish in Hyphanet', command=self.publish)
        for button in (self.btn_generate, self.btn_open, self.btn_publish):
            button.pack(side='left', padx=2)
        self.btn_refresh = ttk.Button(actions, text='Refresh list', command=self.refresh)
        self.btn_refresh.pack(side='right', padx=2)

        address = ttk.Frame(self)
        address.pack(fill='x')
        ttk.Label(address, text='Address').pack(side='left')
        self.uri_var = tk.StringVar(value=self.app.settings.get('channel_uri'))
        ttk.Entry(address, textvariable=self.uri_var, state='readonly').pack(side='left', fill='x', expand=True, padx=6)
        self.btn_copy = ttk.Button(address, text='Copy', command=self.copy_uri)
        self.btn_browser = ttk.Button(address, text='Open in browser', command=self.open_uri)
        self.btn_copy.pack(side='left', padx=2)
        self.btn_browser.pack(side='left', padx=2)

        self.lbl_info = ttk.Label(self, text='', foreground='#555', wraplength=980, justify='left')
        self.lbl_info.pack(fill='x', pady=(6, 4))

        table = ttk.Frame(self)
        table.pack(fill='both', expand=True)
        self.tree = ttk.Treeview(table, columns=[c[0] for c in self.COLUMNS], show='headings',
                                 selectmode='browse', height=8)
        for key, title, width in self.COLUMNS:
            self.tree.heading(key, text=title)
            self.tree.column(key, width=width, anchor='w' if key in ('title', 'name') else 'center')
        scroll = ttk.Scrollbar(table, orient='vertical', command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        self.tree.pack(side='left', fill='both', expand=True)
        scroll.pack(side='right', fill='y')
        self.update_buttons()

    def update_buttons(self):
        app = self.app
        busy = app.busy > 0 or app.tube is None

        def state(enabled):
            return 'normal' if enabled else 'disabled'

        self.btn_generate.config(state=state(not busy))
        self.btn_open.config(state=state(not busy and self._index().is_file()))
        self.btn_publish.config(state=state(not busy and app.connected))
        self.btn_refresh.config(state=state(app.tube is not None))
        has_uri = bool(self.uri_var.get())
        self.btn_copy.config(state=state(has_uri))
        self.btn_browser.config(state=state(has_uri))

    # ---- helpers ----------------------------------------------------------
    def _index(self):
        return Path(self.vars['folder'].get().strip() or '.').expanduser() / 'index.html'

    def _show_swatch(self):
        try:
            self.swatch.config(background=self.vars['accent'].get().strip() or '#2b6cb0')
        except tk.TclError:
            self.swatch.config(background='#cccccc')

    def _form_values(self):
        values = dict((key, var.get()) for key, var in self.vars.items())
        values['playlists'] = KEYS.get(values['playlists'], 'ogg')
        values['video_tag'] = TAG_KEYS.get(values['video_tag'], 'none')
        return values

    def _read_form(self, publishing):
        try:
            options = parse_options(self._form_values(), publishing=publishing)
        except ChannelError as error:
            messagebox.showwarning('Website', str(error), parent=self.app.root)
            return None
        settings = self.app.settings
        for key, setting in (('title', 'channel_title'), ('tagline', 'channel_tagline'), ('folder', 'channel_folder'),
                             ('accent', 'channel_accent'), ('per_page', 'channel_per_page'),
                             ('playlists', 'channel_playlists'), ('video_tag', 'channel_video_tag'), ('name', 'channel_name')):
            settings.set(setting, options[key])
        settings.set('channel_css', options['css_file'] or '')
        settings.save()
        return options

    @staticmethod
    def _channel(options):
        return Channel(options['folder'], ftube_db=DB_FILENAME, per_page=options['per_page'],
                       playlist_types=playlist_types(options['playlists']), accent=options['accent'],
                       accent_dark=options['accent_dark'], css_file=options['css_file'],
                       video_tag_types=video_tag_types(options['video_tag']))

    # ---- buttons ----------------------------------------------------------
    def choose_folder(self):
        current = Path(self.vars['folder'].get().strip() or '.').expanduser()
        start = current if current.is_dir() else current.parent if current.parent.is_dir() else Path.home()
        folder = filedialog.askdirectory(parent=self.app.root, initialdir=str(start), mustexist=False,
                                         title='Folder for the website (empty)')
        if folder:
            self.vars['folder'].set(folder)
            self.update_buttons()

    def choose_css(self):
        path = filedialog.askopenfilename(parent=self.app.root, title='Stylesheet',
                                          filetypes=[('Stylesheet', '*.css'), ('All files', '*')])
        if path:
            self.vars['css'].set(path)

    def pick_colour(self):
        _rgb, colour = colorchooser.askcolor(color=self.vars['accent'].get() or '#2b6cb0', parent=self.app.root,
                                             title='Main colour')
        if colour:
            self.vars['accent'].set(colour)

    def generate(self):
        options = self._read_form(False)
        if options is None:
            return
        self.app.submit(lambda: self._make(options), self._generated, status='making the website')

    def open_local(self):
        index = self._index()
        if not index.is_file():
            messagebox.showinfo('Website', 'Press Generate first.', parent=self.app.root)
            return
        if not webbrowser.open(index.as_uri()):
            self.app.log('no web browser found; open {0} yourself'.format(index))

    def publish(self):
        options = self._read_form(True)
        if options is None:
            return
        try:
            count = len(self._channel(options).items())
        except ChannelError as error:
            messagebox.showwarning('Website', str(error), parent=self.app.root)
            return
        if not messagebox.askyesno(
                'Publish in Hyphanet',
                'Publish a website with {0} video{1} as "{2}"?\n\n'
                'The pages show the titles, descriptions and the day of publication of your videos. '
                'The first upload can take a while; later ones only upload what changed.'.format(
                    count, '' if count == 1 else 's', options['name']), parent=self.app.root):
            return
        self.app.attach_logger(logging.getLogger('FWebSite'))
        self.app.submit(lambda: self._make_and_publish(options), self._published,
                        status='publishing the website (can take a long time)')

    def copy_uri(self):
        self.app.root.clipboard_clear()
        self.app.root.clipboard_append(self.uri_var.get())
        self.app.log('address copied')

    def open_uri(self):
        settings = self.app.settings
        url = 'http://{0}:{1}/{2}'.format(settings.fproxy_host, settings.fproxy_port, self.uri_var.get().lstrip('/'))
        if not webbrowser.open(url):
            self.app.log('no web browser found; open {0} yourself'.format(url))

    # ---- work of the worker thread ----------------------------------------
    def _make(self, options):
        channel = self._channel(options)
        return channel, channel.generate(options['title'], options['tagline'])

    def _make_and_publish(self, options):
        from Hsite.Base.WebSite import WebSite
        channel, report = self._make(options)
        site = WebSite(core=self.app.tube.core, connect=False)      # the connection of this window
        try:
            uri = channel.publish(options['name'], site=site)
        finally:
            site.db_con.close()                                     # not site.close(): that would disconnect us
        return report, uri

    # ---- results (in the window thread) -----------------------------------
    def _describe(self, report):
        text = '{0} video{1}, {2} archive page{3}, {4} files, {5}.'.format(
            report['items'], '' if report['items'] == 1 else 's', report['pages'], '' if report['pages'] == 1 else 's',
            report['files'], human_size(report['bytes']))
        for warning in report['warnings']:
            text += '\nWarning: ' + warning
        return text

    def _generated(self, result):
        _channel, report = result
        self.lbl_info.config(text='Made in {0}: {1}'.format(self.vars['folder'].get(), self._describe(report)))
        self.app.log('website generated: {0} videos'.format(report['items']))
        self.refresh()
        self.update_buttons()

    def _published(self, result):
        report, uri = result
        if uri:
            self.uri_var.set(uri)
            self.app.settings.set('channel_uri', uri)
            self.app.settings.save()
        self.lbl_info.config(text='Published. ' + self._describe(report))
        self.app.log('website published: {0}'.format(uri))
        self.refresh()
        self.update_buttons()
        messagebox.showinfo('Published', 'Your website is in Hyphanet:\n\n{0}\n\nIt can take a few minutes before '
                            'other people can open it.'.format(uri), parent=self.app.root)

    # ---- list of videos ---------------------------------------------------
    def refresh(self):
        if self.app.tube is None:
            return
        if self._connection is None:
            self._connection = open_readonly(DB_FILENAME)
        self.tree.delete(*self.tree.get_children())
        if self._connection is None:
            return
        choice = KEYS.get(self.vars['playlists'].get(), 'ogg')
        tag = TAG_KEYS.get(self.vars['video_tag'].get(), 'none')
        rows = self._connection.execute(
            'SELECT identifier, name, title, published_at, size, mime, is_uploaded, video_chk FROM video '
            'ORDER BY published_at IS NULL, published_at, name').fetchall()
        for row in rows:
            included = bool(row['is_uploaded'] and row['video_chk'])
            has_playlist = included and (choice == 'all' or (choice == 'ogg' and row['mime'].lower() in PLAYLIST_TYPES))
            has_player = included and (tag == 'all' or (tag == 'webm' and row['mime'].lower() == 'video/webm'))
            self.tree.insert('', 'end', iid=row['identifier'], values=(
                row['title'], row['name'], human_date(row['published_at']), human_size(row['size']), row['mime'],
                'yes' if has_playlist else '-', 'yes' if has_player else '-', 'yes' if included else 'not uploaded yet'))

    def shutdown(self):
        if self._connection is not None:
            self._connection.close()
            self._connection = None
