"""
"Watch" tab: the video (mpv, inside the window), the description, and for a series the seasons and episodes
with what you have seen. When an episode ends the next one starts; you can leave and come back: the
position is remembered.

A video is played from the local file when it is your own title and the file is still there, otherwise
through fproxy:
    http://127.0.0.1:8888/freenet:CHK@.../name.mkv?type=video/x-matroska&max-size=SIZE&force=TOKEN
fproxy needs no FCP connection.
"""

import threading
import time
import tkinter as tk
from datetime import datetime, timezone
from pathlib import Path
from tkinter import messagebox, ttk

from Fmovie.Base.DataBase import WatchedModel
from Fmovie.Base.Index import episode_label

from .Common import human_size, human_time
from .Fproxy import ResolveError, resolve_playable_url
from .Player import PlayerUnavailable, VideoPlayer

TICK_MS = 500
WATCHDOG_TICKS = 3          # idle polls in a row before a video counts as ended
SAVE_EVERY = 15             # seconds between two saves of the position
RESUME_MIN = 20             # seconds: a shorter start is not worth resuming
SEEN_AT = 0.9               # an episode counts as seen from 90 % of its length
NEXT_DELAY_MS = 1500        # pause before the next episode starts


def _now():
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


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
        self.base = None                # the key of the title (SSK@.../name)
        self.title = None               # Index.Title
        self.locals = {}                # (season, number) -> path of your own file
        self.current = None             # Index.Episode that is playing (or was played last)
        self.seen = {}                  # (season, number) -> (done, position)
        self._resume = None
        self._marked = False
        self._last_save = 0.0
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

        paned = ttk.PanedWindow(self, orient='horizontal')
        paned.pack(fill='both', expand=True)
        left = ttk.Frame(paned, padding=(0, 0, 8, 0))
        right = ttk.Frame(paned)
        paned.add(left, weight=0)
        paned.add(right, weight=1)

        # left: what it is
        self.lbl_title = ttk.Label(left, text='Choose a movie or a series in "My titles" or "Library"',
                                   font=('TkDefaultFont', 12, 'bold'), wraplength=340)
        self.lbl_title.pack(anchor='w')
        self.lbl_meta = ttk.Label(left, text='', foreground='#555', wraplength=340)
        self.lbl_meta.pack(anchor='w')
        description = ttk.Frame(left)
        description.pack(fill='x', pady=(6, 0))
        self.description = tk.Text(description, width=40, height=8, wrap='word', state='disabled',
                                   font=('TkDefaultFont', 10))
        scroll = ttk.Scrollbar(description, orient='vertical', command=self.description.yview)
        self.description.configure(yscrollcommand=scroll.set)
        self.description.pack(side='left', fill='x', expand=True)
        scroll.pack(side='right', fill='y')

        self.episodes_frame = ttk.Frame(left)
        self.episodes_frame.pack(fill='both', expand=True, pady=(8, 0))
        table = ttk.Frame(self.episodes_frame)
        table.pack(fill='both', expand=True)
        self.tree = ttk.Treeview(table, columns=('title', 'seen'), selectmode='browse', height=12)
        self.tree.heading('#0', text='Episode')
        self.tree.column('#0', width=95, anchor='w')
        self.tree.heading('title', text='Title')
        self.tree.column('title', width=170, anchor='w')
        self.tree.heading('seen', text='')
        self.tree.column('seen', width=60, anchor='center')
        tree_scroll = ttk.Scrollbar(table, orient='vertical', command=self.tree.yview)
        self.tree.configure(yscrollcommand=tree_scroll.set)
        self.tree.pack(side='left', fill='both', expand=True)
        tree_scroll.pack(side='right', fill='y')
        self.tree.bind('<Double-1>', lambda _event: self.play_selected())
        self.tree.bind('<Return>', lambda _event: self.play_selected())

        row = ttk.Frame(self.episodes_frame)
        row.pack(fill='x', pady=(6, 0))
        self.btn_next = ttk.Button(row, text='Next episode', command=self.play_next)
        self.btn_seen = ttk.Button(row, text='Seen / not seen', command=self.toggle_seen)
        self.btn_next.pack(side='left', padx=(0, 4))
        self.btn_seen.pack(side='left')
        self.autonext_var = tk.BooleanVar(value=self.settings.autonext)
        ttk.Checkbutton(self.episodes_frame, text='Play the next episode automatically',
                        variable=self.autonext_var).pack(anchor='w', pady=(6, 0))

        # right: the video
        self.video_frame = tk.Frame(right, bg='black', height=360)
        self.video_frame.pack(fill='both', expand=True)

        seek = ttk.Frame(right)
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

        controls = ttk.Frame(right)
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

        self.lbl_now = ttk.Label(right, text='', font=('TkDefaultFont', 11, 'bold'), wraplength=640)
        self.lbl_now.pack(anchor='w', pady=(6, 0))

    def _window_id(self):
        self.update()                                # the frame must be on the screen before mpv draws in it
        return self.video_frame.winfo_id()

    # ---- opening a title --------------------------------------------------
    def open(self, base, title, local_paths=None, autoplay=True):
        """title: Index.Title. local_paths: your own files, {(season, number): path}."""
        self.stop()
        self.base, self.title, self.locals, self.current = base, title, local_paths or {}, None
        self._load_seen()

        self.lbl_title.config(text=title.title)
        playables = title.playables()
        total = sum(item.video.size for item in playables)
        seasons = len(title.seasons())
        self.lbl_meta.config(text='  |  '.join(part for part in (
            'Movie' if title.kind == 'movie' else '{0} season{1}, {2} episode{3}'.format(
                seasons, '' if seasons == 1 else 's', len(playables), '' if len(playables) == 1 else 's'),
            title.year, human_size(total) if total else '') if part))
        self.description.config(state='normal')
        self.description.delete('1.0', 'end')
        self.description.insert('1.0', title.description or '(no description)')
        self.description.config(state='disabled')
        self.lbl_now.config(text='')

        if title.kind == 'series':
            self.episodes_frame.pack(fill='both', expand=True, pady=(8, 0))
        else:
            self.episodes_frame.pack_forget()
        self._fill_tree()
        start = self._next_to_watch()
        if start:
            self._select(start.key)
            if autoplay:
                self.play_episode(start)

    def _load_seen(self):
        rows = WatchedModel(self.app.db).select_base(self.base) if self.app.db else {}
        self.seen = {key: (bool(row['done']), row['position']) for key, row in rows.items()}

    def _next_to_watch(self):
        """The first episode that is not seen yet (the one with a saved position comes first), else the first."""
        playables = self.title.playables()
        for item in playables:
            done, position = self.seen.get(item.key, (False, 0))
            if not done:
                return item
        return playables[0] if playables else None

    # ---- the episodes -----------------------------------------------------
    def _fill_tree(self):
        self.tree.delete(*self.tree.get_children())
        if self.title.kind != 'series':
            return
        for season, episodes in self.title.seasons().items():
            self.tree.insert('', 'end', iid='s:{0}'.format(season), open=True,
                             text='Season {0}'.format(season) if season else 'Specials')
            for episode in episodes:
                self.tree.insert('s:{0}'.format(season), 'end', iid=self._iid(episode.key),
                                 text=episode_label(*episode.key), values=(episode.title, self._mark(episode.key)))
        self._refresh_seasons()

    @staticmethod
    def _iid(key):
        return 'e:{0}-{1}'.format(*key)

    def _mark(self, key):
        done, position = self.seen.get(key, (False, 0))
        if self.current is not None and self.current.key == key and self.state != 'stopped':
            return 'playing'
        if done:
            return 'seen'
        return human_time(position) if position and position >= RESUME_MIN else ''

    def _refresh_row(self, key):
        if self.title is None or self.title.kind != 'series':
            return
        iid = self._iid(key)
        if self.tree.exists(iid):
            episode = next((e for e in self.title.episodes if e.key == key), None)
            if episode:
                self.tree.item(iid, values=(episode.title, self._mark(key)))
        self._refresh_seasons()

    def _refresh_seasons(self):
        for season, episodes in self.title.seasons().items():
            done = sum(1 for e in episodes if self.seen.get(e.key, (False, 0))[0])
            iid = 's:{0}'.format(season)
            if self.tree.exists(iid):
                self.tree.item(iid, text='{0}   ({1}/{2})'.format(
                    'Season {0}'.format(season) if season else 'Specials', done, len(episodes)))

    def _select(self, key):
        if self.title.kind == 'series' and self.tree.exists(self._iid(key)):
            self.tree.selection_set(self._iid(key))
            self.tree.see(self._iid(key))

    def _selected_episode(self):
        """The selected Episode (a season row means: its first unseen episode)."""
        if self.title is None:
            return None
        if self.title.kind == 'movie':
            return self.title.playables()[0]
        selection = self.tree.selection()
        if not selection:
            return self._next_to_watch()
        kind, _, rest = selection[0].partition(':')
        episodes = self.title.playables()
        if kind == 'e':
            season, number = (int(x) for x in rest.split('-'))
            return next((e for e in episodes if e.key == (season, number)), None)
        season_items = [e for e in episodes if e.season == int(rest)]
        for item in season_items:
            if not self.seen.get(item.key, (False, 0))[0]:
                return item
        return season_items[0] if season_items else None

    # ---- playback ---------------------------------------------------------
    def play_selected(self):
        episode = self._selected_episode()
        if episode:
            self.play_episode(episode)

    def play_next(self):
        if self.title is None:
            return
        reference = self.current or self._selected_episode()
        following = self.title.next_after(reference.key) if reference else None
        if following:
            self._select(following.key)
            self.play_episode(following)

    def play_episode(self, episode):
        self.stop()
        self.current = episode
        done, position = self.seen.get(episode.key, (False, 0))
        self._resume = position if (not done and position >= RESUME_MIN) else None
        self._marked = done
        self._last_save = time.monotonic()
        self.lbl_now.config(text=episode.title if episode.key == (0, 0) else '{0}   {1}'.format(
            episode_label(*episode.key), episode.title))
        local = self._local_file(episode)
        if local:
            self._start(local, 'local file')
        elif episode.video.uri:
            self._resolve(episode)
        else:
            self._set_stopped()
            messagebox.showwarning('Not available', 'This video is not uploaded yet.', parent=self.app.root)

    def _local_file(self, episode):
        path = self.locals.get(episode.key)
        if path and Path(path).is_file() and Path(path).stat().st_size == episode.video.size:
            return path
        return None

    def _resolve(self, episode):
        """Ask fproxy for the URL that plays (it makes a force= token), in a thread: it can take a while."""
        video = episode.video
        base = self.settings.fproxy_url(video.uri, video.size, video.type)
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

        threading.Thread(target=work, name='FmovieFproxy', daemon=True).start()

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
        self._refresh_row(self.current.key)

    def play_pause(self):
        if self.state in ('playing', 'paused'):
            self.player.toggle_pause()
            self.state = 'paused' if self.player.paused else 'playing'
            self._refresh_buttons()
        elif self.state == 'stopped':
            self.play_selected()

    def stop(self):
        was_active = self.state != 'stopped'
        self._save_position()
        self._token += 1                 # a pending answer of fproxy is no longer wanted
        if self._cancel is not None:
            self._cancel.set()
        self._set_stopped()
        if was_active:
            self.player.stop()

    def _set_stopped(self):
        key = self.current.key if self.current else None
        self.state = 'stopped'
        self.seek_var.set(0)
        self.lbl_pos.config(text='--:--')
        self.lbl_dur.config(text='--:--')
        self.lbl_state.config(text='')
        self._refresh_buttons()
        if key is not None:
            self._refresh_row(key)

    def _seek_released(self, _event):
        self._dragging = False
        if self.state in ('playing', 'paused'):
            self.player.seek(float(self.seek_var.get()))

    # ---- what you have seen -----------------------------------------------
    def _save_position(self):
        """Remember where you are, so the next start continues there."""
        if self.current is None or self.state not in ('playing', 'paused') or self._marked or not self.app.db:
            return
        position, duration = self.player.position, self.player.duration
        if position and position >= RESUME_MIN and not (duration and position / duration >= SEEN_AT):
            WatchedModel(self.app.db).set_position(self.base, *self.current.key, position, _now())
            self.seen[self.current.key] = (False, position)

    def set_seen(self, key, done):
        WatchedModel(self.app.db).set_done(self.base, *key, done, _now())
        self.seen[key] = (done, 0)
        if self.current is not None and self.current.key == key:
            self._marked = done
        self._refresh_row(key)
        self.app.library_tab.reload()                      # the "Seen" column

    def toggle_seen(self):
        episode = self._selected_episode()
        if episode:
            self.set_seen(episode.key, not self.seen.get(episode.key, (False, 0))[0])

    # ---- events from mpv --------------------------------------------------
    def _mpv_end(self, reason):
        """mpv thread: hand over to the Tk thread through the UI queue."""
        self.app.ui_queue.put(('call', self._handle_end, (reason,)))

    def _handle_end(self, reason):
        if reason in ('stop', 'quit', 'redirect') or self.state == 'stopped':
            return                       # we replaced or stopped the video ourselves
        if reason is None:               # unknown event layout: guess from what we saw
            reason = 'eof' if self._had_position else 'error'
        episode = self.current
        self._set_stopped()
        if reason == 'eof' and episode is not None:
            self.set_seen(episode.key, True)
            following = self.title.next_after(episode.key)
            if following and self.autonext_var.get():
                self._select(following.key)
                self.lbl_state.config(text='next: {0}'.format(following.title or episode_label(*following.key)))
                self.after(NEXT_DELAY_MS, lambda: self._play_after(episode, following))
        elif reason == 'error':
            messagebox.showwarning(
                'Playback failed',
                'The video could not be played.\n\nIs the node running, is fproxy on {0}:{1}, '
                'and is the video available?'.format(self.settings.fproxy_host, self.settings.fproxy_port),
                parent=self.app.root)

    def _play_after(self, previous, following):
        """Start the next episode, unless you did something else in the meantime."""
        if self.state == 'stopped' and self.current is previous:
            self.play_episode(following)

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
                self._refresh_row(self.current.key)
                if self._resume:
                    self.player.seek(self._resume)           # continue where you stopped
                    self._resume = None
        if duration and not self._dragging:
            self.seek.config(to=duration)
            self.seek_var.set(position or 0)
        if not self._dragging:
            self.lbl_pos.config(text=human_time(position))
        self.lbl_dur.config(text=human_time(duration))

        if self.state == 'playing' and self.current is not None:
            if duration and position and position / duration >= SEEN_AT and not self._marked:
                self.set_seen(self.current.key, True)        # seen: no need to wait for the credits
            elif time.monotonic() - self._last_save >= SAVE_EVERY:
                self._last_save = time.monotonic()
                self._save_position()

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
        self._save_position()
        self.settings.set('volume', int(float(self.volume_var.get())))
        self.settings.set('autonext', 'yes' if self.autonext_var.get() else 'no')
        self.player.shutdown()
