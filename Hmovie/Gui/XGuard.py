"""
A guard against one X11 error that kills the whole program:

    X Error of failed request:  BadWindow (invalid Window parameter)
      Major opcode of failed request:  15 (X_QueryTree)

It means that somebody asked X about a window that is already gone (a dialog that was just closed, a window that
mpv or the window manager destroyed). The window is gone anyway, so the answer does not matter, but Xlib's default
reaction is to end the process. The guard sits in front of the existing handler (Tk's), ignores exactly this error
(a BadWindow on X_QueryTree) and prints a line with the Python stack, so the real cause can be found. Every other
error goes to the handler that was there before.

Call install() after the Tk window has been created.
"""

import atexit
import ctypes
import ctypes.util
import sys
import traceback

BAD_WINDOW = 3
X_QUERY_TREE = 15


class XErrorEvent(ctypes.Structure):
    _fields_ = [('type', ctypes.c_int), ('display', ctypes.c_void_p), ('resourceid', ctypes.c_ulong),
                ('serial', ctypes.c_ulong), ('error_code', ctypes.c_ubyte), ('request_code', ctypes.c_ubyte),
                ('minor_code', ctypes.c_ubyte)]


HANDLER = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.POINTER(XErrorEvent))


def is_harmless(error_code, request_code):
    return error_code == BAD_WINDOW and request_code == X_QUERY_TREE


def make_handler(previous, write=None, counts=None):
    """previous: the handler that was installed before (a callable, or None for Xlib's default).
    counts: dict window -> how many times the error was ignored. The stack is printed for the first error of a
    window only: Tk can ask about the same dead window again and again."""
    write = write or sys.stderr.write
    counts = counts if counts is not None else {}

    def handler(display, event_pointer):
        event = event_pointer.contents
        if is_harmless(event.error_code, event.request_code):
            first = event.resourceid not in counts
            counts[event.resourceid] = counts.get(event.resourceid, 0) + 1
            if first:
                write('Hyphae Movie: ignored X error BadWindow on X_QueryTree (window 0x{0:x} = {1}), Python stack:\n{2}'
                      '(more errors for the same window are counted, not printed)\n'.format(
                          event.resourceid, _names.get(event.resourceid, 'a window that was never shown'),
                          ''.join(traceback.format_stack(limit=12))))
            return 0
        if previous is not None:
            return previous(display, event_pointer)
        write('X error: code {0}, request {1}, window 0x{2:x}\n'.format(
            event.error_code, event.request_code, event.resourceid))
        return 0

    return handler


_names = {}                   # X window id -> what it is (filled by watch_windows)
_keep = []                    # the callback must live as long as the program
_counts = {}                  # window -> number of ignored errors


def watch_windows(root):
    """Remember what every window is when it appears on the screen, so that an ignored error can say which
    window it was (a dialog, a frame, the frame the window manager draws around a dialog ...)."""
    def remember(event):
        widget = event.widget
        try:
            _names[int(widget.winfo_id())] = '{0} ({1})'.format(str(widget), widget.winfo_class())
            if widget.winfo_toplevel() is widget:
                _names[int(str(widget.tk.call('wm', 'frame', widget)), 16)] = '{0} [frame of the window manager]'.format(
                    str(widget))
        except Exception:
            pass
    root.bind_all('<Map>', remember, add='+')


def ignored():
    """{window: number of times the error was ignored}"""
    return dict(_counts)


def _report():
    if _counts:
        sys.stderr.write('Hyphae Movie: {0} X error(s) were ignored in total: {1}\n'.format(
            sum(_counts.values()), ', '.join('0x{0:x} x{1}'.format(w, n) for w, n in sorted(_counts.items()))))



def install(write=None):
    """Returns True when the guard is active. Never raises: without libX11 there is nothing to guard."""
    if not sys.platform.startswith('linux'):
        return False
    try:
        name = ctypes.util.find_library('X11')
        if not name:
            return False
        xlib = ctypes.CDLL(name)
        xlib.XSetErrorHandler.restype = ctypes.c_void_p
        xlib.XSetErrorHandler.argtypes = [HANDLER]
        placeholder = HANDLER(lambda display, event: 0)
        previous_address = xlib.XSetErrorHandler(placeholder)       # read the current handler ...
        previous = HANDLER(previous_address) if previous_address else None
        guard = HANDLER(make_handler(previous, write, _counts))
        xlib.XSetErrorHandler(guard)                                # ... and put ours in front of it
        _keep.extend([placeholder, guard, previous])
        atexit.register(_report)
        return True
    except Exception:
        return False
