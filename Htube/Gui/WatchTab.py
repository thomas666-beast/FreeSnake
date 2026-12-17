"""
"Watch" tab: the video (mpv, inside the window), its title, date and a scrolling description.

The video is played from the local file when it is your own video and the file is still
there, otherwise through fproxy:
    http://127.0.0.1:8888/freenet:CHK@.../name.mp4?max-size=SIZE
fproxy needs no FCP connection.
"""

import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk

from .Common import human_date, human_size, human_time
from .Fproxy import ResolveError, resolve_playable_url
from .Player import PlayerUnavailable, VideoPlayer

TICK_MS = 500
WATCHDOG_TICKS = 3          # idle polls in a row before a video counts as ended


class WatchTab(ttk.Frame):
    def __init__(self, parent, app):
        super().__init__(parent, padding=(0, 6))
        self.app = app
        self.settings = app.settings
        self.player = VideoPlayer(wid_getter=self._window_id if self.settings.embed_video else None,
                                  on_end=self._mpv_end, network_timeout=self.settings.network_timeout,
                                  volume=self.settings.volume, video_output=self.settings.video_output,
                                  hwdec=self.settings.hwdec)
        self.state = 'stopped'          # stopped | resolving | loading | playing | paused
        self._token = 0                 # changes with every play / stop: old answers are ignored
        self._cancel = None
        self._item = None
        self._dragging = False
        self._started = 0.0
        self._had_position = False
        self._idle_ticks = 0
        self._build()
        app.root.after(TICK_MS, self._tick)

    # ---- widgets ----------------------------------------------------------
    def _build(self):
        available, reason = VideoPlayer.availability()
        if not available:
            ttk.Label(self, text='{0}\n{1}'.format(reason, VideoPlayer.INSTALL_HINT), foreground='#a33',
                      justify='left').pack(fill='x', pady=(0, 6))

        self.video_frame = tk.Frame(self, bg='black', height=360)
        self.video_frame.pack(fill='both', expand=True)

        seek = ttk.Frame(self)
        seek.pack(fill='x', pady=(6, 0))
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
        controls.pack(fill='x', pady=2)
        self.btn_play = ttk.Button(controls, text='Play', width=8, command=self.play_pause)
        self.btn_stop = ttk.Button(controls, text='Stop', width=6, command=self.stop)
        self.btn_play.pack(side='left', padx=2)
        self.btn_stop.pack(side='left', padx=2)
        self.lbl_state = ttk.Label(controls, text='', foreground='#555')
        self.lbl_state.pack(side='left', padx=12)

        self.volume_var = tk.DoubleVar(value=self.settings.volume)
        ttk.Scale(controls, from_=0, to=100, variable=self.volume_var, orient='horizontal', length=140,
                  command=lambda value: self.player.set_volume(float(value))).pack(side='right')
        ttk.Label(controls, text='Volume').pack(side='right', padx=6)

        info = ttk.Frame(self)
        info.pack(fill='x', pady=(8, 0))
        self.lbl_title = ttk.Label(info, text='Choose a video in "My videos" or "Library"',
                                   font=('TkDefaultFont', 12, 'bold'), wraplength=900)
        self.lbl_title.pack(anchor='w')
        self.lbl_date = ttk.Label(info, text='', foreground='#555')
        self.lbl_date.pack(anchor='w')

        description = ttk.Frame(self)
        description.pack(fill='x', pady=(4, 0))
        self.description = tk.Text(description, height=8, wrap='word', state='disabled',
                                   font=('TkDefaultFont', 10))
        scroll = ttk.Scrollbar(description, orient='vertical', command=self.description.yview)
        self.description.configure(yscrollcommand=scroll.set)
        self.description.pack(side='left', fill='x', expand=True)
        scroll.pack(side='right', fill='y')

    def _window_id(self):
        self.update()                                # the frame must be on the screen before mpv draws in it
        return self.video_frame.winfo_id()

    # ---- loading a video --------------------------------------------------
    def watch(self, item):
        """item: title, date, description, video_uri, video_size, local_path (or None)."""
        self.stop()
        self._item = item
        self.lbl_title.config(text=item['title'])
        self.lbl_date.config(text='Published: {0}    |    {1}'.format(human_date(item['date']),
                                                                       human_size(item['video_size'])))
        self.description.config(state='normal')
        self.description.delete('1.0', 'end')
        self.description.insert('1.0', item['description'] or '(no description)')
        self.description.config(state='disabled')
        self.play()

    def _local_file(self):
        item = self._item
        local = item.get('local_path')
        if local and Path(local).is_file() and Path(local).stat().st_size == item['video_size']:
            return local
        return None

    # ---- playback ---------------------------------------------------------
    def play(self):
        if not self._item:
            return
        self.stop()
        local = self._local_file()
        if local:
            self._start(local, 'local file')
        elif self._item.get('video_uri'):
            self._resolve()
        else:
            messagebox.showwarning('Not available', 'This video is not uploaded yet.', parent=self.app.root)

    def _resolve(self):
        """Ask fproxy for the URL that plays (it makes a force= token), in a thread: it can take a while."""
        item = self._item
        base = self.settings.fproxy_url(item['video_uri'], item['video_size'], item.get('video_type'))
        self._token += 1
        token, cancel = self._token, threading.Event()
        self._cancel = cancel
        self.state = 'resolving'
        self.lbl_state.config(text='asking fproxy for the video...')
        self._refresh_buttons()
        self.app.log('fproxy: ' + base)

        def work():
            try:
                url = resolve_playable_url(
                    base, timeout=self.settings.network_timeout, cancel=cancel,
                    on_wait=lambda seconds: self.app.ui_queue.put(('call', self._waiting, (token, seconds))))
            except ResolveError as error:
                self.app.ui_queue.put(('call', self._resolved, (token, None, error)))
            else:
                self.app.ui_queue.put(('call', self._resolved, (token, url, None)))

        threading.Thread(target=work, name='FtubeFproxy', daemon=True).start()

    def _waiting(self, token, seconds):
        if token == self._token and self.state == 'resolving':
            self.lbl_state.config(text='waiting for Freenet... {0} s'.format(int(seconds)))

    def _resolved(self, token, url, error):
        if token != self._token or self.state != 'resolving':
            return                       # stopped, or another video was chosen meanwhile
        if error is not None:
            self._set_stopped()
            if str(error) != 'cancelled':
                messagebox.showwarning('Video not available', str(error), parent=self.app.root)
            return
        self.app.log('play: ' + url)
        self._start(url, 'Freenet')

    def _start(self, target, source):
        try:
            self.player.play(target)
        except PlayerUnavailable as error:
            self._set_stopped()
            messagebox.showerror('mpv not available', str(error), parent=self.app.root)
            return
        self.state = 'loading'
        self._started, self._had_position, self._idle_ticks = time.monotonic(), False, 0
        self.lbl_state.config(text='loading from {0}...'.format(source))
        self._refresh_buttons()

    def play_pause(self):
        if self.state in ('playing', 'paused'):
            self.player.toggle_pause()
            self.state = 'paused' if self.player.paused else 'playing'
            self._refresh_buttons()
        elif self.state == 'stopped':
            self.play()

    def stop(self):
        was_active = self.state != 'stopped'
        self._token += 1                 # a pending answer of fproxy is no longer wanted
        if self._cancel is not None:
            self._cancel.set()
        self._set_stopped()
        if was_active:
            self.player.stop()

    def _set_stopped(self):
        self.state = 'stopped'
        self.seek_var.set(0)
        self.lbl_pos.config(text='--:--')
        self.lbl_dur.config(text='--:--')
        self.lbl_state.config(text='')
        self._refresh_buttons()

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
            return                       # we replaced or stopped the video ourselves
        if reason is None:               # unknown event layout: guess from what we saw
            reason = 'eof' if self._had_position else 'error'
        self._set_stopped()
        if reason == 'error':
            messagebox.showwarning(
                'Playback failed',
                'The video could not be played.\n\nIs the node running, is fproxy on {0}:{1}, '
                'and is the video available?'.format(self.settings.fproxy_host, self.settings.fproxy_port),
                parent=self.app.root)

    def _tick(self):
        try:
            self._update_progress()
        finally:
            self.app.root.after(TICK_MS, self._tick)

    def _update_progress(self):
        if not self.player.created or self.state in ('stopped', 'resolving'):
            return
        position, duration = self.player.position, self.player.duration
        if position is not None and position > 0:
            self._had_position = True
            if self.state == 'loading':
                self.state = 'playing'
                self.lbl_state.config(text='')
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

    def _refresh_buttons(self):
        self.btn_play.config(text='Pause' if self.state == 'playing' else 'Play')

    def shutdown(self):
        self.settings.set('volume', int(float(self.volume_var.get())))
        self.player.shutdown()
