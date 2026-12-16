"""
FCP API in Python created by James Axl 2018 (cleaned-up version).

For FCP documentation, see https://wiki.freenetproject.org/FCPv2

Names: key names made from titles, and season / episode numbers guessed from file names.
Nothing here talks to the node.
"""

import re
import unicodedata
from pathlib import Path

VIDEO_SUFFIXES = {'.mp4', '.mkv', '.webm', '.avi', '.mov', '.m4v', '.ogv', '.mpg', '.mpeg', '.ts', '.flv', '.wmv'}

_CYRILLIC = dict(zip('абвгдеёжзийклмнопрстуфхцчшщъыьэюя',
                     ['a', 'b', 'v', 'g', 'd', 'e', 'e', 'zh', 'z', 'i', 'y', 'k', 'l', 'm', 'n', 'o', 'p', 'r', 's',
                      't', 'u', 'f', 'kh', 'ts', 'ch', 'sh', 'shch', '', 'y', '', 'e', 'yu', 'ya']))

_SEASON_EPISODE = (
    re.compile(r'[Ss](\d{1,2})[ ._-]?[Ee](\d{1,3})'),                       # S01E02
    re.compile(r'(?<!\d)(\d{1,2})[xX](\d{1,3})(?!\d)'),                      # 1x02
    re.compile(r'[Ss]eason[ ._-]*(\d{1,2})[ ._-]*[Ee]p(?:isode)?[ ._-]*(\d{1,3})'),
)
_EPISODE_ONLY = (
    re.compile(r'[Ee]p(?:isode)?[ ._-]*(\d{1,3})'),                          # Episode 3, ep03
    re.compile(r'[Ee](\d{2,3})(?!\d)'),                                      # E03
    re.compile(r'(?:^|[ ._-]{1,3})(\d{1,3})(?=[ ._-]|$)'),                   # "- 03" or "03."
)
_NOISE = re.compile(r'\b(2160p|1080p|720p|576p|480p|4k|uhd|x264|x265|h\.?264|h\.?265|hevc|bluray|bdrip|brrip|'
                    r'webrip|web-?dl|hdtv|dvdrip|aac|ac3|dts|10bit|proper|repack)\b.*$', re.IGNORECASE)


def slugify(text):
    """A title -> a name that is allowed in a key: letters, digits, '.', '_' and '-'."""
    text = ''.join(_CYRILLIC.get(ch, ch) for ch in text.lower())
    text = unicodedata.normalize('NFKD', text).encode('ascii', 'ignore').decode('ascii')
    text = re.sub(r'[^a-z0-9._-]+', '-', text).strip('-._')
    return text[:60] or 'title'


def natural_key(path):
    """Sort 'ep2' before 'ep10'."""
    return [int(part) if part.isdigit() else part.lower() for part in re.split(r'(\d+)', Path(path).name)]


def is_video_name(path):
    return Path(path).suffix.lower() in VIDEO_SUFFIXES


def _clean(text):
    text = _NOISE.sub('', text)
    text = re.sub(r'[._]+', ' ', text)
    return re.sub(r'\s+', ' ', text).strip(' -[]()')


def guess_episode(filename):
    """File name -> (season or None, episode number or None, title).
    'Show.Name.S02E05.The.Wall.720p.mkv' -> (2, 5, 'The Wall');   'ep07 - Rain.mp4' -> (None, 7, 'Rain')"""
    stem = Path(filename).stem
    for pattern in _SEASON_EPISODE:
        match = pattern.search(stem)
        if match:
            return int(match.group(1)), int(match.group(2)), _clean(stem[match.end():]) or ''
    for pattern in _EPISODE_ONLY:
        match = pattern.search(stem)
        if match:
            return None, int(match.group(1)), _clean(stem[match.end():]) or ''
    return None, None, _clean(stem)
