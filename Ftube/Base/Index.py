"""
FCP API in Python created by James Axl 2018 (cleaned-up version).

For FCP documentation, see https://wiki.freenetproject.org/FCPv2

The index of a video: the small file that is inserted under the SSK of the video.

    SSK@.../my_video-0   ->  {
                               "format": "freetube-1",
                               "title": "My video",
                               "date": "2026-12-15T17:11:00+00:00",     (made by Python, UTC)
                               "video":       {"uri": "CHK@.../my_video.mp4",   "size": 123, "type": "video/mp4"},
                               "description": {"uri": "CHK@.../description.txt", "size": 456, "type": "text/plain"}
                             }

So one SSK gives the CHK of the video and the CHK of its description, plus the title and
the date. The sizes are needed to play the video through fproxy (max-size).
"""

import json
import re
from dataclasses import dataclass
from datetime import datetime, timezone

FORMAT = 'freetube-1'
MAX_INDEX_SIZE = 64 * 1024                  # bytes; an index is tiny
MAX_DESCRIPTION_SIZE = 1024 * 1024          # bytes

KEY_PREFIX = re.compile(r'^(CHK|SSK|USK|KSK)@', re.IGNORECASE)
PROXY_PREFIX = re.compile(r'^(?:https?://[^/]+)?/?(?:freenet:)?/?', re.IGNORECASE)


class TubeError(Exception):
    pass


class TubeIndexError(TubeError):
    """The index of a video is not valid."""


def now_iso():
    """Publication date: made by Python, UTC, to the second."""
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def normalise_uri(text):
    """'freenet:SSK@..', '/SSK@..', 'http://127.0.0.1:8888/freenet:SSK@../?x=1' -> 'SSK@..'.
    Raises TubeError when it is not a Freenet key."""
    uri = PROXY_PREFIX.sub('', text.strip().split('?')[0], count=1).rstrip('/')
    if not KEY_PREFIX.match(uri):
        raise TubeError('not a Freenet key: {0!r}'.format(text))
    return uri


@dataclass(frozen=True)
class FileRef:
    uri: str                    # CHK@.../name
    size: int                   # bytes
    type: str = ''              # mime type

    def to_dict(self):
        return {'uri': self.uri, 'size': self.size, 'type': self.type}

    @classmethod
    def from_dict(cls, data, what):
        if not isinstance(data, dict):
            raise TubeIndexError('"{0}" is missing'.format(what))
        uri, size = data.get('uri'), data.get('size')
        if not isinstance(uri, str) or not uri.upper().startswith('CHK@'):
            raise TubeIndexError('"{0}" has no CHK uri'.format(what))
        if not isinstance(size, int) or isinstance(size, bool) or size < 0:
            raise TubeIndexError('"{0}" has no valid size'.format(what))
        return cls(uri, size, str(data.get('type', '')))


@dataclass(frozen=True)
class VideoIndex:
    title: str
    date: str                   # ISO 8601
    video: FileRef
    description: FileRef

    @property
    def published(self):
        return datetime.fromisoformat(self.date)

    def to_json(self):
        return json.dumps({'format': FORMAT, 'title': self.title, 'date': self.date,
                           'video': self.video.to_dict(), 'description': self.description.to_dict()},
                          indent=2, ensure_ascii=False)

    @classmethod
    def from_json(cls, text):
        try:
            data = json.loads(text)
        except ValueError as error:
            raise TubeIndexError('the index is not valid JSON: {0}'.format(error)) from None
        if not isinstance(data, dict) or data.get('format') != FORMAT:
            raise TubeIndexError('this is not a {0} index'.format(FORMAT))

        title, date = data.get('title'), data.get('date')
        if not isinstance(title, str) or not title.strip():
            raise TubeIndexError('the index has no title')
        try:
            datetime.fromisoformat(str(date))
        except ValueError:
            raise TubeIndexError('the index has no valid date') from None

        return cls(title.strip(), date, FileRef.from_dict(data.get('video'), 'video'),
                   FileRef.from_dict(data.get('description'), 'description'))
