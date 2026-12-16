"""
FCP API in Python created by James Axl 2018 (cleaned-up version).

For FCP documentation, see https://wiki.freenetproject.org/FCPv2

The index of a title: the small JSON file that is inserted under its SSK. Nothing here talks to the node.

A movie is one video (a CHK), a series is a list of videos (CHKs) in seasons:

    SSK@.../my_movie-0   ->  {"format": "freemovie-1", "kind": "movie",
                               "title": "My movie", "year": "1991", "description": "...",
                               "date": "2026-12-16T08:00:00+00:00",               (made by Python, UTC)
                               "video": {"uri": "CHK@.../my_movie.mkv", "size": 123, "type": "video/x-matroska"}}

    SSK@.../my_series-3  ->  {"format": "freemovie-1", "kind": "series",
                               "title": "My series", "year": "2019", "description": "...", "date": "...",
                               "seasons": [{"number": 1, "episodes": [
                                   {"number": 1, "title": "Pilot", "description": "",
                                    "video": {"uri": "CHK@...", "size": 123, "type": "video/mp4"}}, ...]}]}

The number after the dash is the revision: adding an episode publishes the next revision.
The sizes are needed to play a video through fproxy (max-size).
"""

import json
import re
from dataclasses import dataclass
from datetime import datetime, timezone

FORMAT = 'freemovie-1'
MAX_INDEX_SIZE = 2 * 1024 * 1024            # bytes; a series with hundreds of episodes still fits
KINDS = ('movie', 'series')

KEY_PREFIX = re.compile(r'^(CHK|SSK|USK|KSK)@', re.IGNORECASE)
PROXY_PREFIX = re.compile(r'^(?:https?://[^/]+)?/?(?:freenet:)?/?', re.IGNORECASE)
VERSIONED = re.compile(r'^(SSK@[^/]+/.+?)-(\d+)$', re.IGNORECASE)


class MovieError(Exception):
    pass


class MovieIndexError(MovieError):
    """The index of a title is not valid."""


def now_iso():
    """Publication date: made by Python, UTC, to the second."""
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def normalise_uri(text):
    """'freenet:SSK@..', '/SSK@..', 'http://127.0.0.1:8888/freenet:SSK@../?x=1' -> 'SSK@..'.
    Raises MovieError when it is not a Freenet key."""
    uri = PROXY_PREFIX.sub('', text.strip().split('?')[0], count=1).rstrip('/')
    if not KEY_PREFIX.match(uri):
        raise MovieError('not a Freenet key: {0!r}'.format(text))
    return uri


def split_version(uri):
    """'SSK@.../name-3' -> ('SSK@.../name', 3);  'SSK@.../name' -> ('SSK@.../name', None)"""
    match = VERSIONED.match(uri)
    return (match.group(1), int(match.group(2))) if match else (uri, None)


def episode_label(season, number):
    return 'S{0:02d}E{1:02d}'.format(season, number)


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
            raise MovieIndexError('"{0}" is missing'.format(what))
        uri, size = data.get('uri'), data.get('size')
        if not isinstance(uri, str) or not uri.upper().startswith('CHK@'):
            raise MovieIndexError('"{0}" has no CHK uri'.format(what))
        if not isinstance(size, int) or isinstance(size, bool) or size < 0:
            raise MovieIndexError('"{0}" has no valid size'.format(what))
        return cls(uri, size, str(data.get('type', '')))


@dataclass(frozen=True)
class Episode:
    season: int                 # 0 for a movie
    number: int
    title: str
    description: str
    video: FileRef

    @property
    def label(self):
        return 'Movie' if self.season == 0 and self.number == 0 else episode_label(self.season, self.number)

    @property
    def key(self):
        return (self.season, self.number)


@dataclass(frozen=True)
class Title:
    kind: str                   # 'movie' | 'series'
    title: str
    year: str
    description: str
    date: str                   # ISO 8601
    video: 'FileRef | None' = None          # a movie
    episodes: tuple = ()                    # a series, sorted by (season, number)

    @property
    def published(self):
        return datetime.fromisoformat(self.date)

    def playables(self):
        """What can be played, in order: the movie, or the episodes. Every item is an Episode."""
        if self.kind == 'movie':
            return [Episode(0, 0, self.title, '', self.video)]
        return list(self.episodes)

    def seasons(self):
        """{season number: [Episode, ...]} sorted."""
        result = {}
        for episode in self.episodes:
            result.setdefault(episode.season, []).append(episode)
        return dict(sorted(result.items()))

    def next_after(self, key):
        """The Episode that follows (season, number), or None."""
        items = self.playables()
        for position, episode in enumerate(items):
            if episode.key == key:
                return items[position + 1] if position + 1 < len(items) else None
        return None

    def to_json(self):
        data = {'format': FORMAT, 'kind': self.kind, 'title': self.title, 'year': self.year,
                'description': self.description, 'date': self.date}
        if self.kind == 'movie':
            data['video'] = self.video.to_dict()
        else:
            data['seasons'] = [
                {'number': season,
                 'episodes': [{'number': e.number, 'title': e.title, 'description': e.description,
                               'video': e.video.to_dict()} for e in episodes]}
                for season, episodes in self.seasons().items()]
        return json.dumps(data, indent=2, ensure_ascii=False)

    @classmethod
    def from_json(cls, text):
        try:
            data = json.loads(text)
        except ValueError as error:
            raise MovieIndexError('the index is not valid JSON: {0}'.format(error)) from None
        if not isinstance(data, dict) or data.get('format') != FORMAT:
            raise MovieIndexError('this is not a {0} index'.format(FORMAT))

        kind, title, date = data.get('kind'), data.get('title'), data.get('date')
        if kind not in KINDS:
            raise MovieIndexError('the index is neither a movie nor a series')
        if not isinstance(title, str) or not title.strip():
            raise MovieIndexError('the index has no title')
        try:
            datetime.fromisoformat(str(date))
        except ValueError:
            raise MovieIndexError('the index has no valid date') from None
        common = dict(kind=kind, title=title.strip(), year=str(data.get('year', '')).strip(),
                      description=str(data.get('description', '')), date=date)

        if kind == 'movie':
            return cls(video=FileRef.from_dict(data.get('video'), 'video'), **common)

        episodes, seen = [], set()
        seasons = data.get('seasons')
        if not isinstance(seasons, list) or not seasons:
            raise MovieIndexError('the series has no seasons')
        for season in seasons:
            number = season.get('number') if isinstance(season, dict) else None
            if not isinstance(number, int) or number < 0 or not isinstance(season.get('episodes'), list):
                raise MovieIndexError('a season is not valid')
            for item in season['episodes']:
                if not isinstance(item, dict) or not isinstance(item.get('number'), int) or item['number'] < 1:
                    raise MovieIndexError('an episode of season {0} is not valid'.format(number))
                if (number, item['number']) in seen:
                    raise MovieIndexError('{0} appears twice'.format(episode_label(number, item['number'])))
                seen.add((number, item['number']))
                label = episode_label(number, item['number'])
                episodes.append(Episode(number, item['number'], str(item.get('title', '')).strip(),
                                        str(item.get('description', '')),
                                        FileRef.from_dict(item.get('video'), label)))
        if not episodes:
            raise MovieIndexError('the series has no episodes')
        return cls(episodes=tuple(sorted(episodes, key=lambda e: e.key)), **common)
