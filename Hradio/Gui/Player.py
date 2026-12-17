"""
Playback logic of the Hyphae Radio GUI. Nothing in this file needs Tkinter.

    parse_list()   - the radio list (one CHK per line) -> playlist items
    build_url()    - fproxy URL: http://127.0.0.1:8888/freenet:CHK@.../name.mp3?max-size=N
    Playlist       - current track, next / previous, shuffle, repeat
    MpvPlayer      - thin wrapper around python-mpv (libmpv)
"""

import locale
import random
import re
from dataclasses import dataclass
from typing import Callable, List, Optional
from urllib.parse import quote, unquote

KEY_PREFIX = re.compile(r'^(CHK|SSK|USK|KSK)@', re.IGNORECASE)
PROXY_PREFIX = re.compile(r'^(?:https?://[^/]+)?/?(?:freenet:)?/?', re.IGNORECASE)
END_REASONS = {0: 'eof', 2: 'stop', 3: 'quit', 4: 'error', 5: 'redirect'}


@dataclass
class PlaylistItem:
    uri: str                       # CHK@.../name.mp3
    name: str
    size: Optional[int] = None     # bytes, None when unknown


def normalise_uri(line):
    """'freenet:CHK@..', '/CHK@..', 'http://127.0.0.1:8888/freenet:CHK@..?max-size=1' -> 'CHK@..'.
    Returns None when the line is not a Freenet key."""
    line = line.strip().split('?')[0]
    line = PROXY_PREFIX.sub('', line, count=1)
    return line if KEY_PREFIX.match(line) else None


def item_name(uri):
    last = uri.rsplit('/', 1)[-1] if '/' in uri else uri[:24]
    return unquote(last)


def parse_list(text, sizes=None):
    """Parse a radio list. `sizes` maps URI -> size in bytes (from the local database).
    Returns (items, skipped_lines)."""
    sizes = sizes or {}
    items, skipped = [], []
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith('#'):
            continue
        uri = normalise_uri(line)
        if uri is None:
            skipped.append(line)
            continue
        items.append(PlaylistItem(uri, item_name(uri), sizes.get(uri)))
    return items, skipped


def build_url(uri, host='127.0.0.1', port=8888, size=None, default_max_size=100 * 1000 * 1000):
    """fproxy URL of a track. max-size is the size of the track when known."""
    max_size = size if size else default_max_size
    return 'http://{0}:{1}/freenet:{2}?max-size={3}'.format(host, port, quote(uri, safe='@,~-_.%/'), max_size)


class Playlist(object):
    def __init__(self, items=(), shuffle=False, repeat=True):
        self.items: List[PlaylistItem] = list(items)
        self.shuffle = shuffle
        self.repeat = repeat
        self.index = -1
        self._order: List[int] = []
        self._pos = -1

    def __len__(self):
        return len(self.items)

    def load(self, items):
        self.items = list(items)
        self.index, self._order, self._pos = -1, [], -1

    @property
    def current(self):
        return self.items[self.index] if 0 <= self.index < len(self.items) else None

    def _new_order(self, first=None):
        order = list(range(len(self.items)))
        if self.shuffle:
            random.shuffle(order)
            if first is not None:
                order.remove(first)
                order.insert(0, first)
        return order

    def select(self, index):
        """Make `index` the current track."""
        self._order = self._new_order(index)
        self._pos = self._order.index(index)
        self.index = index
        return index

    def set_shuffle(self, shuffle):
        self.shuffle = shuffle
        if self.index >= 0:
            self.select(self.index)

    def next(self):
        """Index of the next track, or None when the list is over (and repeat is off)."""
        if not self.items:
            return None
        if self.index < 0:
            return self.select(self._new_order()[0])
        if self._pos + 1 < len(self._order):
            self._pos += 1
        elif self.repeat:
            self._order, self._pos = self._new_order(), 0
        else:
            return None
        self.index = self._order[self._pos]
        return self.index

    def previous(self):
        if not self.items:
            return None
        if self.index < 0:
            return self.select(0)
        if self._pos > 0:
            self._pos -= 1
            self.index = self._order[self._pos]
        return self.index


def event_reason(event):
    """Reason of an mpv end-file event as 'eof' / 'error' / 'stop' ..., or None when unknown."""
    try:
        data = event.as_dict() if hasattr(event, 'as_dict') else dict(event)
        inner = data.get('event', data)
        reason = inner.get('reason') if isinstance(inner, dict) else None
        if reason is None:
            reason = data.get('reason')
        if isinstance(reason, bytes):
            reason = reason.decode(errors='ignore')
        if isinstance(reason, int):
            reason = END_REASONS.get(reason)
        return str(reason).lower() if reason is not None else None
    except Exception:
        return None


class PlayerUnavailable(Exception):
    pass


class MpvPlayer(object):
    """python-mpv wrapper. mpv is only started on the first play().

    on_end(reason) is called from an mpv thread: do not touch widgets in it.
    """

    INSTALL_HINT = ('python-mpv needs libmpv.\n  Arch Linux:  sudo pacman -S mpv\n'
                    '  then:        pip install python-mpv')

    def __init__(self, on_end: Optional[Callable] = None, network_timeout=300, volume=80):
        self.on_end = on_end
        self.network_timeout = network_timeout
        self.volume = volume
        self._mpv = None

    @staticmethod
    def availability():
        """(True, '') or (False, reason)."""
        try:
            import mpv  # noqa: F401
        except ImportError:
            return False, 'python-mpv is not installed'
        except OSError as error:                    # libmpv not found
            return False, 'libmpv not found: {0}'.format(error)
        return True, ''

    @property
    def created(self):
        return self._mpv is not None

    def _ensure(self):
        if self._mpv is not None:
            return self._mpv
        try:
            import mpv
        except (ImportError, OSError) as error:
            raise PlayerUnavailable('{0}\n\n{1}'.format(error, self.INSTALL_HINT))
        locale.setlocale(locale.LC_NUMERIC, 'C')    # mpv refuses to start with another numeric locale
        self._mpv = mpv.MPV(vid='no', ytdl=False, idle=True,
                            input_default_bindings=False, input_vo_keyboard=False,
                            network_timeout=self.network_timeout)
        self._mpv.volume = self.volume
        self._mpv.event_callback('end-file')(self._end_file)
        return self._mpv

    def _end_file(self, event):
        if self.on_end:
            try:
                self.on_end(event_reason(event))
            except Exception:
                pass

    # ---- control ----------------------------------------------------------
    def play(self, url):
        player = self._ensure()
        player.pause = False
        player.play(url)

    def toggle_pause(self):
        if self._mpv is not None:
            self._mpv.pause = not self._mpv.pause

    def stop(self):
        if self._mpv is not None:
            self._mpv.command('stop')

    def seek(self, seconds):
        if self._mpv is not None:
            self._mpv.seek(seconds, reference='absolute')

    def set_volume(self, volume):
        self.volume = int(volume)
        if self._mpv is not None:
            self._mpv.volume = self.volume

    def shutdown(self):
        if self._mpv is not None:
            try:
                self._mpv.terminate()
            finally:
                self._mpv = None

    # ---- state ------------------------------------------------------------
    def _prop(self, name):
        try:
            return getattr(self._mpv, name) if self._mpv is not None else None
        except Exception:
            return None

    @property
    def position(self):
        return self._prop('time_pos')

    @property
    def duration(self):
        return self._prop('duration')

    @property
    def paused(self):
        return bool(self._prop('pause'))

    @property
    def idle(self):
        return bool(self._prop('idle_active'))
