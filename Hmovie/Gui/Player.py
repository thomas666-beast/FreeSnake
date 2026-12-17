"""
Video playback of the Hyphae Tube GUI (python-mpv / libmpv). Nothing in this file needs Tkinter.
"""

import locale
from typing import Callable, Optional

END_REASONS = {0: 'eof', 2: 'stop', 3: 'quit', 4: 'error', 5: 'redirect'}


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


class VideoPlayer(object):
    """python-mpv wrapper. mpv is only started on the first play().

    wid_getter: function that returns the window id (int) of the widget the video is drawn in,
                or None to let mpv open its own window.
    on_end(reason) is called from an mpv thread: do not touch widgets in it.
    """

    INSTALL_HINT = ('python-mpv needs libmpv.\n  Arch Linux:  sudo pacman -S mpv\n'
                    '  then:        pip install python-mpv')

    def __init__(self, wid_getter: Optional[Callable] = None, on_end: Optional[Callable] = None,
                 network_timeout=300, volume=80, video_output='gpu,x11', hwdec='no'):
        self.wid_getter = wid_getter
        self.video_output = video_output
        self.hwdec = hwdec
        self.on_end = on_end
        self.network_timeout = network_timeout
        self.volume = volume
        self._mpv = None

    @staticmethod
    def availability():
        """(True, '') or (False, reason). libmpv is only looked for, not loaded: it is loaded when the first video
        plays, so it is not in the program (next to Tk) before that."""
        import ctypes.util
        import importlib.util
        if importlib.util.find_spec('mpv') is None:
            return False, 'python-mpv is not installed'
        if ctypes.util.find_library('mpv') is None:
            return False, 'libmpv not found'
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

        options = dict(ytdl=False, idle=True, network_timeout=self.network_timeout,
                       input_default_bindings=False, input_vo_keyboard=False)
        if self.video_output and self.video_output != 'auto':
            options['vo'] = self.video_output                 # 'gpu,x11': no probing of every other output
        if self.hwdec:
            options['hwdec'] = self.hwdec
        wid = self.wid_getter() if self.wid_getter else None
        if wid:
            options.update(wid=str(wid), osc=False)       # drawn inside our window, our own controls
        self._mpv = mpv.MPV(**options)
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
    def play(self, target):
        """target: a file path or an URL."""
        player = self._ensure()
        player.pause = False
        player.play(str(target))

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
