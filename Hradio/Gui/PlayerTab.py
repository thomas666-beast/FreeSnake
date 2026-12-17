"""
"Player" tab: play a radio with mpv through fproxy.

The tracks are fetched by fproxy:  http://127.0.0.1:8888/freenet:CHK@.../name.mp3?max-size=SIZE
The player does not need the FCP connection, only a running node with fproxy.
"""

import sqlite3
import tempfile
import time
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from Hradio.Base.Core import DB_FILENAME

from .Common import FormDialog, human_size, human_time
from .Player import MpvPlayer, Playlist, PlaylistItem, PlayerUnavailable, build_url, parse_list

TICK_MS = 500
WATCHDOG_TICKS = 3          # idle polls in a row before a track counts as ended


class PlayerTab(ttk.Frame):
    STATE_TEXT = {'loading': 'loading...', 'playing': 'playing', 'paused': 'paused', 'failed': 'failed'}

    def __init__(self, parent, app):
        super().__init__(parent, padding=(0, 6))
        self.app = app
        self.settings = app.settings
        self.playlist = Playlist(shuffle=self.settings.shuffle, repeat=self.settings.repeat)
        self.player = MpvPlayer(on_end=self._mpv_end, network_timeout=self.settings.network_timeout,
                                volume=self.settings.volume)
        self.state = 'stopped'          # stopped | loading | playing | paused
        self.failed = set()
        self.radio_ids = {}             # radio name -> identifier
        self._db = None
        self._dragging = False
        self._started = 0.0
        self._last_end = 0.0
        self._had_position = False
        self._errors = 0
        self._idle_ticks = 0
        self._build()
        self.reload_radios()
        app.root.after(TICK_MS, self._tick)

    # ---- widgets ----------------------------------------------------------
    def _build(self):
        available, reason = MpvPlayer.availability()
        if not available:
            ttk.Label(self, text='{0}\n{1}'.format(reason, MpvPlayer.INSTALL_HINT), foreground='#a33',
                      justify='left').pack(fill='x', pady=(0, 6))

        source = ttk.LabelFrame(self, text='Source', padding=6)
        source.pack(fill='x')
        ttk.Label(source, text='My radios:').pack(side='left')
        self.radio_var = tk.StringVar()
        self.combo = ttk.Combobox(source, textvariable=self.radio_var, state='readonly', width=24)
        self.combo.pack(side='left', padx=4)
        ttk.Button(source, text='Load', command=self.load_selected_radio).pack(side='left')
        ttk.Separator(source, orient='vertical').pack(side='left', fill='y', padx=8)
        ttk.Button(source, text='Open list file...', command=self.open_list_file).pack(side='left', padx=2)
        self.btn_remote = ttk.Button(source, text='From public URI...', command=self.open_public_uri)
        self.btn_remote.pack(side='left', padx=2)

        table = ttk.Frame(self)
        table.pack(fill='both', expand=True, pady=6)
        self.tree = ttk.Treeview(table, columns=('no', 'title', 'size', 'state'), show='headings',
                                 selectmode='browse', height=10)
        for key, title, width, anchor in (('no', '#', 50, 'center'), ('title', 'Title', 420, 'w'),
                                          ('size', 'Size', 90, 'center'), ('state', 'State', 110, 'center')):
            self.tree.heading(key, text=title)
            self.tree.column(key, width=width, anchor=anchor)
        scroll = ttk.Scrollbar(table, orient='vertical', command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        self.tree.pack(side='left', fill='both', expand=True)
        scroll.pack(side='right', fill='y')
        self.tree.bind('<Double-1>', lambda _event: self.play_selected())

        self.lbl_now = ttk.Label(self, text='Nothing loaded', font=('TkDefaultFont', 11, 'bold'))
        self.lbl_now.pack(fill='x')

        seek = ttk.Frame(self)
        seek.pack(fill='x', pady=4)
        self.lbl_pos = ttk.Label(seek, text='--:--', width=7)
        self.lbl_pos.pack(side='left')
        self.seek_var = tk.DoubleVar(value=0)
        self.seek = ttk.Scale(seek, from_=0, to=1, variable=self.seek_var, orient='horizontal')
        self.seek.pack(side='left', fill='x', expand=True, padx=6)
        self.seek.bind('<ButtonPress-1>', lambda _event: setattr(self, '_dragging', True))
        self.seek.bind('<ButtonRelease-1>', self._seek_released)
        self.lbl_dur = ttk.Label(seek, text='--:--', width=7)
        self.lbl_dur.pack(side='left')

        controls = ttk.Frame(self)
        controls.pack(fill='x')
        self.btn_prev = ttk.Button(controls, text='|<', width=4, command=self.previous)
        self.btn_play = ttk.Button(controls, text='Play', width=8, command=self.play_pause)
        self.btn_stop = ttk.Button(controls, text='Stop', width=6, command=self.stop)
        self.btn_next = ttk.Button(controls, text='>|', width=4, command=self.next)
        for button in (self.btn_prev, self.btn_play, self.btn_stop, self.btn_next):
            button.pack(side='left', padx=2)

        self.shuffle_var = tk.BooleanVar(value=self.playlist.shuffle)
        self.repeat_var = tk.BooleanVar(value=self.playlist.repeat)
        ttk.Checkbutton(controls, text='Shuffle', variable=self.shuffle_var,
                        command=self._options_changed).pack(side='left', padx=(16, 4))
        ttk.Checkbutton(controls, text='Repeat', variable=self.repeat_var,
                        command=self._options_changed).pack(side='left', padx=4)

        self.volume_var = tk.DoubleVar(value=self.settings.volume)
        ttk.Scale(controls, from_=0, to=100, variable=self.volume_var, orient='horizontal', length=140,
                  command=lambda value: self.player.set_volume(float(value))).pack(side='right')
        ttk.Label(controls, text='Volume').pack(side='right', padx=6)

    # ---- sources ----------------------------------------------------------
    def _database(self):
        """Own read-only connection, so the player works while an upload keeps the worker busy."""
        if self._db is None and Path(DB_FILENAME).exists():
            self._db = sqlite3.connect(Path(DB_FILENAME).as_uri() + '?mode=ro', uri=True,
                                       timeout=5, check_same_thread=False)
            self._db.row_factory = sqlite3.Row
        return self._db

    def reload_radios(self):
        db = self._database()
        rows = db.execute('SELECT identifier, name FROM radio WHERE is_uploaded = 1 ORDER BY name').fetchall() \
            if db else []
        self.radio_ids = {row['name']: row['identifier'] for row in rows}
        self.combo.config(values=sorted(self.radio_ids))
        if self.radio_var.get() not in self.radio_ids:
            self.radio_var.set(sorted(self.radio_ids)[0] if self.radio_ids else '')

    def load_selected_radio(self):
        self.load_radio(self.radio_var.get())

    def load_radio(self, name):
        db = self._database()
        if not db or name not in self.radio_ids:
            messagebox.showinfo('Radio', 'This radio is not uploaded yet.', parent=self.app.root)
            return
        rows = db.execute('SELECT name, chk, size FROM track WHERE radio_id = ? ORDER BY name',
                          (self.radio_ids[name],)).fetchall()
        self.radio_var.set(name)
        self._set_items([PlaylistItem(row['chk'], row['name'], row['size']) for row in rows], name)

    def open_list_file(self):
        path = filedialog.askopenfilename(parent=self.app.root, title='Radio list',
                                          filetypes=[('Radio list', '*.txt'), ('All files', '*')])
        if path:
            self._load_text(Path(path).read_text(encoding='utf-8', errors='replace'), Path(path).stem)

    def open_public_uri(self):
        dialog = FormDialog(self.app.root, 'Radio from public URI',
                            [('uri', 'Public URI', 'text', True),
                             ('version', 'Version (if the URI has none)', 'text', False)], ok_text='Download')
        if not dialog.result:
            return
        values, radio = dialog.result, self.app.radio
        if radio is None or not self.app.connected:
            messagebox.showwarning('Not connected', 'Connect to the node first.', parent=self.app.root)
            return

        def download():
            folder = tempfile.mkdtemp(prefix='freeradio_')
            try:
                version = int(values['version']) if values['version'] else None
                radio.get_radio(values['uri'], folder, 'list.txt', version=version)
                return (Path(folder) / 'list.txt').read_text(encoding='utf-8', errors='replace')
            finally:
                for leftover in Path(folder).glob('*'):
                    leftover.unlink()
                Path(folder).rmdir()

        self.app.submit(download, lambda text: self._load_text(text, values['uri'].split('/')[-1]),
                        status='downloading radio list')

    def _load_text(self, text, title):
        sizes = {}
        db = self._database()
        if db:
            sizes = {row['chk']: row['size'] for row in db.execute('SELECT chk, size FROM track')}
        items, skipped = parse_list(text, sizes)
        if skipped:
            self.app.log('{0} lines of the list are not Freenet keys and were skipped'.format(len(skipped)))
        if not items:
            messagebox.showwarning('Empty list', 'No tracks found in this list.', parent=self.app.root)
            return
        self._set_items(items, title)

    def _set_items(self, items, title):
        self.stop()
        self.playlist.load(items)
        self.failed.clear()
        self._errors = 0
        self.tree.delete(*self.tree.get_children())
        for index, item in enumerate(items):
            self.tree.insert('', 'end', iid=str(index),
                             values=(index + 1, item.name, human_size(item.size), ''))
        self.lbl_now.config(text='{0}: {1} tracks'.format(title, len(items)))
        self.app.log('loaded {0} tracks from {1}'.format(len(items), title))

    # ---- playback ---------------------------------------------------------
    def _selected_index(self):
        selection = self.tree.selection()
        return int(selection[0]) if selection else None

    def play_selected(self):
        index = self._selected_index()
        if index is not None:
            self.play_index(index)

    def play_index(self, index):
        if not len(self.playlist):
            return
        self.playlist.select(index)
        item = self.playlist.current
        url = build_url(item.uri, self.settings.fproxy_host, self.settings.fproxy_port,
                        item.size, self.settings.default_max_size)
        try:
            self.player.play(url)
        except PlayerUnavailable as error:
            messagebox.showerror('mpv not available', str(error), parent=self.app.root)
            return
        self.app.log('play: {0}'.format(url))
        self.failed.discard(index)
        self.state = 'loading'
        self._started, self._had_position, self._idle_ticks = time.monotonic(), False, 0
        self.lbl_now.config(text=item.name)
        self.seek_var.set(0)
        self._refresh_rows()
        self._refresh_buttons()

    def play_pause(self):
        if self.state in ('playing', 'paused'):
            self.player.toggle_pause()
            self.state = 'paused' if self.player.paused else 'playing'
            self._refresh_rows()
            self._refresh_buttons()
        elif self.state == 'stopped' and len(self.playlist):
            selected = self._selected_index()
            self.play_index(selected if selected is not None
                            else (self.playlist.index if self.playlist.index >= 0 else 0))

    def stop(self):
        was_active = self.state != 'stopped'
        self.state = 'stopped'
        if was_active:
            self.player.stop()
        self.seek_var.set(0)
        self.lbl_pos.config(text='--:--')
        self.lbl_dur.config(text='--:--')
        self._refresh_rows()
        self._refresh_buttons()

    def next(self):
        index = self.playlist.next()
        if index is None:
            self.stop()
        else:
            self.play_index(index)

    def previous(self):
        index = self.playlist.previous()
        if index is not None:
            self.play_index(index)

    def _options_changed(self):
        self.playlist.repeat = bool(self.repeat_var.get())
        self.playlist.set_shuffle(bool(self.shuffle_var.get()))

    def _seek_released(self, _event):
        self._dragging = False
        if self.state in ('playing', 'paused'):
            self.player.seek(float(self.seek_var.get()))

    # ---- events from mpv --------------------------------------------------
    def _mpv_end(self, reason):
        """mpv thread: hand over to the Tk thread through the UI queue."""
        self.app.ui_queue.put(('call', self._handle_end, (reason,)))

    def _handle_end(self, reason):
        if reason in ('stop', 'quit', 'redirect') or self.state == 'stopped':
            return                       # we replaced or stopped the track ourselves
        if reason is None:               # unknown event layout: guess from what we saw
            reason = 'eof' if self._had_position else 'error'
        now = time.monotonic()
        if now - self._last_end < 1.0:
            return
        self._last_end = now

        if reason == 'error':
            index = self.playlist.index
            self.failed.add(index)
            self._errors += 1
            self.app.log('could not play: {0}'.format(self.playlist.current.name if self.playlist.current
                                                      else index))
            if self._errors >= len(self.playlist):
                self.stop()
                messagebox.showwarning(
                    'Playback failed',
                    'No track could be played.\n\nIs the node running, is fproxy on {0}:{1}, '
                    'and are the files available?'.format(self.settings.fproxy_host, self.settings.fproxy_port),
                    parent=self.app.root)
                return
        else:
            self._errors = 0
        self.next()

    def _tick(self):
        try:
            self._update_progress()
        finally:
            self.app.root.after(TICK_MS, self._tick)

    def _update_progress(self):
        if not self.player.created or self.state == 'stopped':
            return
        position, duration = self.player.position, self.player.duration
        if position is not None and position > 0:
            self._had_position, self._errors = True, 0
            if self.state == 'loading':
                self.state = 'playing'
                self._refresh_rows()
                self._refresh_buttons()
        if duration and not self._dragging:
            self.seek.config(to=duration)
            self.seek_var.set(position or 0)
        if not self._dragging:
            self.lbl_pos.config(text=human_time(position))
        self.lbl_dur.config(text=human_time(duration))

        # safety net when the end-file event could not be understood
        if self.state in ('loading', 'playing') and time.monotonic() - self._started > 3 and self.player.idle:
            self._idle_ticks += 1
            if self._idle_ticks >= WATCHDOG_TICKS:
                self._idle_ticks = 0
                self._handle_end(None)
        else:
            self._idle_ticks = 0

    # ---- display ----------------------------------------------------------
    def _refresh_rows(self):
        current = self.playlist.index
        for index in range(len(self.playlist)):
            if index == current and self.state != 'stopped':
                text = self.STATE_TEXT[self.state]
            elif index in self.failed:
                text = self.STATE_TEXT['failed']
            else:
                text = ''
            item = self.playlist.items[index]
            self.tree.item(str(index), values=(index + 1, item.name, human_size(item.size), text))

    def _refresh_buttons(self):
        self.btn_play.config(text='Pause' if self.state == 'playing' else 'Play')

    def shutdown(self):
        self.settings.set('volume', int(float(self.volume_var.get())))
        self.settings.set('shuffle', 'yes' if self.shuffle_var.get() else 'no')
        self.settings.set('repeat', 'yes' if self.repeat_var.get() else 'no')
        self.settings.save()
        self.player.shutdown()
        if self._db:
            self._db.close()
