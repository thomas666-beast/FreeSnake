"""
Log files by date.

    handler = shared_handler('/home/me/.config/hyphae/logs/chat.log')

writes  chat-2026-12-18.log  in that folder, and starts a new file at midnight. When one day's file
reaches MAX_BYTES, the day continues in chat-2026-12-18.1.log, chat-2026-12-18.2.log, ...
Files older than KEEP_DAYS days are deleted. Nothing is ever renamed, so a file that another program
reads (the menu's Log button, tail -f) is never moved under it.

The handler of a path is shared: the FCP library and the app write the same file through one handler,
so two handlers never fight over the size and the date of one file.
"""

import datetime
import logging
import os
import re
import threading
from pathlib import Path

KEEP_DAYS = 14
MAX_BYTES = 10 * 1024 * 1024
LOG_FORMAT = '%(levelname)s %(asctime)s %(name)s %(message)s'

_DATED = re.compile(r'^(?P<stem>.+)-(?P<date>\d{4}-\d{2}-\d{2})(?:\.(?P<part>\d+))?\.log$')
_shared = {}
_shared_lock = threading.Lock()


def today():
    return datetime.date.today()


def dated_name(stem, day, part=0):
    """chat, 2026-12-18, 0 -> chat-2026-12-18.log ; part 2 -> chat-2026-12-18.2.log"""
    return '{0}-{1}{2}.log'.format(stem, day.isoformat(), '.{0}'.format(part) if part else '')


def dated_files(folder, stem):
    """The dated log files of `stem` in `folder`, oldest first: a list of (date, part, path)."""
    found = []
    try:
        entries = list(Path(folder).iterdir())
    except OSError:
        return found
    for path in entries:
        match = _DATED.match(path.name)
        if not match or match.group('stem') != stem:
            continue
        try:
            day = datetime.date.fromisoformat(match.group('date'))
        except ValueError:
            continue
        found.append((day, int(match.group('part') or 0), path))
    return sorted(found)


def latest(folder, stem):
    """The newest log file of `stem` (a Path), or None."""
    files = dated_files(folder, stem)
    return files[-1][2] if files else None


def prune(folder, stem, keep_days=KEEP_DAYS, day=None):
    """Delete the files of `stem` that are older than `keep_days` days. Returns the deleted paths."""
    limit = (day or today()) - datetime.timedelta(days=keep_days)
    deleted = []
    for file_day, _part, path in dated_files(folder, stem):
        if file_day < limit:
            try:
                path.unlink()
                deleted.append(path)
            except OSError:
                pass
    return deleted


class DailyFileHandler(logging.Handler):
    """A logging handler that writes <stem>-<date>.log next to `base_path` (see the top of the file)."""

    def __init__(self, base_path, keep_days=KEEP_DAYS, max_bytes=MAX_BYTES, encoding='utf-8'):
        super().__init__()
        base = Path(base_path)
        self.folder = base.parent
        self.stem = base.stem
        self.keep_days = keep_days
        self.max_bytes = max_bytes
        self.encoding = encoding
        self.stream = None
        self.path = None
        self._day = None
        self._part = 0

    def _choose(self, day):
        """The part to write on `day`: the last part of the day, or the next one when it is full."""
        parts = [part for file_day, part, _path in dated_files(self.folder, self.stem) if file_day == day]
        part = max(parts) if parts else 0
        if self.max_bytes and self._size(self.folder / dated_name(self.stem, day, part)) >= self.max_bytes:
            part += 1
        return part

    @staticmethod
    def _size(path):
        try:
            return path.stat().st_size
        except OSError:
            return 0

    def _open(self, day, part):
        self._close_stream()
        self.folder.mkdir(parents=True, exist_ok=True)
        self.path = self.folder / dated_name(self.stem, day, part)
        self.stream = open(self.path, 'a', encoding=self.encoding)
        self._day, self._part = day, part
        prune(self.folder, self.stem, self.keep_days, day)

    def _close_stream(self):
        if self.stream is not None:
            try:
                self.stream.close()
            except OSError:
                pass
            self.stream = None

    def emit(self, record):
        try:
            message = self.format(record)
            day = today()
            if self.stream is None or day != self._day:
                self._open(day, self._choose(day))
            elif self.max_bytes and self.stream.tell() >= self.max_bytes:
                self._open(day, self._part + 1)
            self.stream.write(message + '\n')
            self.stream.flush()
        except Exception:
            self.handleError(record)

    def close(self):
        self.acquire()
        try:
            self._close_stream()
        finally:
            self.release()
        super().close()


def shared_handler(base_path, keep_days=KEEP_DAYS, max_bytes=MAX_BYTES):
    """One DailyFileHandler per path for the whole program (see the top of the file)."""
    key = os.path.abspath(str(base_path))
    with _shared_lock:
        handler = _shared.get(key)
        if handler is None:
            handler = DailyFileHandler(key, keep_days=keep_days, max_bytes=max_bytes)
            handler.setFormatter(logging.Formatter(LOG_FORMAT))
            _shared[key] = handler
        return handler


def log_to_file(logger, base_path):
    """Write the lines of `logger` into the dated files of `base_path` too (once, however often it is called)."""
    handler = shared_handler(base_path)
    if handler not in logger.handlers:
        logger.addHandler(handler)
    return handler
