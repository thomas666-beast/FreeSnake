"""
Hchannel: a video channel as a freesite.

Pages.py turns a list of videos into a folder of static html files (no JavaScript, no outside
resources). It needs no node and no window, so it is easy to test.

    index.html            the newest videos, and the list of archive pages
    page-0001.html ...    the archive: fixed chunks of `per_page` videos, filled from the OLDEST video.
                          When you add a video only the last chunk and index.html change, so an update
                          does not rewrite the whole site.
    video-<name>.html     one page per video: title, day, size, description, how to play it
    video-<name>.m3u      a playlist for the player, only for the types in `playlist_types`
                          (a <video> player is on the page of the types in `video_tag_types`: none by default, see VIDEO_TAG_TYPES)
    style.css             the look (see STYLE and check_css)

Everything is in ONE flat folder, because Hsite uploads a folder without sub-folders. Use a folder
of its own for the site: every run first removes the files that an earlier run made.

Links are relative and have the shape  index -> page -> video -> index  (no page links to a
neighbour), so there is no circle of links even when a bigger file has to be inserted on its own
as a CHK.

What a page can and cannot do today: fproxy's content filter does not know the usual video types
(mp4, mkv, webm), and browsers dropped Ogg Theora, so a <video> tag is not used. A video page shows
the link of the title (to open it in Hyphae Tube / Hyphae Movie) and, for the types in `playlist_types`
(Ogg by default), a playlist for an external player.
"""

import fnmatch
import html
import re
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote

PER_PAGE = 50                       # videos per page
MAX_PAGE_BYTES = 256 * 1024         # a page is never bigger than this (a new page is started first)
MAX_ARCHIVE_PAGES = 2000            # the front page lists them all
EXCERPT_CHARS = 200
FPROXY = 'http://127.0.0.1:8888'
PLAYLIST_TYPES = ('video/ogg', 'audio/ogg', 'application/ogg')   # 'all' puts a playlist on every video
VIDEO_TAG_TYPES = ()                                               # these types get a <video> player on their page ('all': every video).
                                                                   # Off until fproxy's content filter accepts WebM: use ('video/webm',) then
BIG_PAGE_WARNING = 256 * 1024
SITE_WARNING = 1500 * 1024          # more than this and Hsite will insert some pages on their own

VALID_NAME = re.compile(r'^[A-Za-z0-9][A-Za-z0-9._-]*$')

class ChannelError(Exception):
    pass


# the files that build_site makes (and removes again on the next run)
GENERATED = ('index.html', 'style.css', 'page-*.html', 'video-*.html', 'video-*.m3u')


ACCENT = '#2b6cb0'
ACCENT_DARK = '#7fb2ff'          # the accent colour of the dark theme

# The look. fproxy's content filter removes every CSS rule it does not know and every link to the outside
# (url(), @import, web fonts, inline images), and it rejects scripts. So this stylesheet uses plain CSS only,
# no variables, and every fancy property comes AFTER a plain one: if the filter drops it, the page still looks
# right. ACCENT and ACCENT_DARK are replaced by the colours you choose.
STYLE = """\
/* Hchannel: plain CSS, made to survive fproxy's content filter */
html { background-color: #f4f6f9; }
body { margin: 0; padding: 0; font-family: "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif; font-size: 16px;
       line-height: 1.55; color: #1f2933; background-color: #f4f6f9; }
a { color: ACCENT; text-decoration: none; }
a:hover { text-decoration: underline; }
h1 { font-size: 1.6em; line-height: 1.25; margin: 1.1em 0 .4em 0; }
h2 { font-size: 1.2em; margin: 1.6em 0 .5em 0; }
p { margin: .5em 0; }

.page { max-width: 52em; margin: 0 auto; padding: 0 1em; }

header.top { background-color: ACCENT; color: #ffffff; border-bottom: 4px solid #1a365d; }
header.top .page { padding-top: 1em; padding-bottom: 1em; }
header.top a.brand { color: #ffffff; font-size: 1.5em; font-weight: bold; }
header.top a.brand:hover { text-decoration: none; }
header.top .tagline { display: block; color: #dbe7f5; font-size: .9em; }

ul.videos, ul.archive { list-style: none; margin: 0; padding: 0; }
.card { background-color: #ffffff; border: 1px solid #dde3ea; border-radius: 8px; padding: .8em 1.1em; margin: 0 0 .8em 0; }
.card:hover { border-color: ACCENT; box-shadow: 0 2px 8px rgba(0, 0, 0, 0.12); }
.card a.title { font-size: 1.12em; font-weight: bold; }
.card p { color: #52606d; margin: .3em 0 0 0; }

.badge { display: inline-block; background-color: #e8eef5; color: #3e4c59; border-radius: 10px; padding: 0 .65em;
         font-size: .8em; margin: 0 .3em 0 0; }
.meta { color: #616e7c; font-size: .85em; }

.box { background-color: #ffffff; border: 1px solid #dde3ea; border-radius: 8px; padding: .4em 1.1em 1em 1.1em; margin: 1em 0; }
a.button { display: inline-block; background-color: ACCENT; color: #ffffff; font-weight: bold; padding: .5em 1.1em;
           border-radius: 6px; margin: .3em .5em .3em 0; }
a.button:hover { text-decoration: none; opacity: 0.9; }
code { display: block; background-color: #eef2f7; border: 1px solid #dde3ea; border-radius: 6px; padding: .5em .7em;
       font-family: monospace; font-size: .9em; word-wrap: break-word; }
.description { margin: 1em 0; }
video { display: block; width: 100%; max-width: 100%; background-color: #000000; border-radius: 8px; margin: 1em 0; }

ul.archive li { background-color: #ffffff; border: 1px solid #dde3ea; border-radius: 8px; padding: .5em 1.1em; margin: 0 0 .5em 0; }
ul.archive li:hover { border-color: ACCENT; }

footer { margin: 2.5em 0 2em 0; }
.warn { background-color: #fff8e1; border: 1px solid #f0d98c; border-radius: 6px; padding: .7em 1em; font-size: .85em; color: #5f4b00; }

@media (max-width: 40em) {
  body { font-size: 15px; }
  .page { padding: 0 .7em; }
  h1 { font-size: 1.4em; }
}

@media (prefers-color-scheme: dark) {
  html, body { background-color: #12161c; color: #e4e8ee; }
  a { color: ACCENT_DARK; }
  header.top { background-color: #1b2a41; border-bottom: 4px solid ACCENT_DARK; }
  header.top a.brand { color: #ffffff; }
  header.top .tagline { color: #aebdd0; }
  .card, .box, ul.archive li { background-color: #1b222b; border-color: #2c3744; }
  .card:hover, ul.archive li:hover { border-color: ACCENT_DARK; }
  .card p { color: #aeb9c6; }
  .badge { background-color: #2a3441; color: #c5ceda; }
  .meta { color: #98a4b3; }
  a.button { background-color: ACCENT_DARK; color: #0b1320; }
  code { background-color: #11161d; border-color: #2c3744; }
  .warn { background-color: #2b2410; border-color: #5c4d1a; color: #e9d9a0; }
}
"""

HEX_COLOUR = re.compile(r'^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})$')

# What fproxy's filter is known to remove, or what can break a page when it is removed. check_css() is
# only a first look: the real test is fproxy's "Filter a file" page (Filesharing menu of the node).
RISKY_CSS = (
    (r'@import', '@import (links to another file; the filter removes it)'),
    (r'url\s*\(', 'url() (links to the outside or inline images; the filter removes it)'),
    (r'@font-face', '@font-face (web fonts are not loaded through the filter)'),
    (r'\bvar\s*\(', 'var() (CSS variables may be unknown to the filter)'),
    (r'expression\s*\(', 'expression()'),
    (r'javascript\s*:', 'javascript:'),
    (r'-moz-binding|behavior\s*:', 'script binding'),
    (r'\bdata\s*:', 'data: (inline data)'),
)


def check_css(text):
    """A list of warnings about things in the stylesheet that fproxy's content filter will remove."""
    plain = re.sub(r'/\*.*?\*/', '', text, flags=re.S)
    return ['style.css uses {0}'.format(message) for pattern, message in RISKY_CSS if re.search(pattern, plain, re.I)]


def make_style(accent=ACCENT, accent_dark=ACCENT_DARK):
    for colour in (accent, accent_dark):
        if not HEX_COLOUR.match(colour):
            raise ChannelError('a colour must look like #2b6cb0 or #26b, not "{0}"'.format(colour))
    return STYLE.replace('ACCENT_DARK', accent_dark).replace('ACCENT', accent)


WARNING = ('Only play what comes from people you trust. A video can attack your player, and nothing here '
           'can make a file safe.')


@dataclass(frozen=True)
class Item:
    name: str            # letters, digits, . _ -   (used as file name)
    title: str
    date: str            # ISO date or date and time; only the day is shown
    description: str
    video_uri: str       # CHK@key,key,extra/file.mp4
    size: int
    mime: str
    link: str = ''       # SSK@.../name-3 : the link of the title (for Hyphae Tube / Hyphae Movie)

    @property
    def day(self):
        return self.date[:10]


def esc(text):
    return html.escape(str(text), quote=True)


def human_size(size):
    size = float(size)
    for unit in ('B', 'KB', 'MB', 'GB'):
        if size < 1024 or unit == 'GB':
            return '{0:.0f} {1}'.format(size, unit) if unit == 'B' else '{0:.1f} {1}'.format(size, unit)
        size /= 1024


def text_to_html(text):
    """Paragraphs for blank lines, <br> for line breaks. Everything is escaped."""
    paragraphs = [part for part in re.split(r'\n\s*\n', text.replace('\r\n', '\n').replace('\r', '\n')) if part.strip()]
    return '\n'.join('<p>{0}</p>'.format(esc(part.strip()).replace('\n', '<br>\n')) for part in paragraphs)


def excerpt(text, limit=EXCERPT_CHARS):
    flat = ' '.join(text.split())
    return flat if len(flat) <= limit else flat[:limit - 1].rstrip() + '\u2026'


def key_path(uri):
    """'CHK@a,b,c/My file.mp4' -> 'CHK@a,b,c/My%20file.mp4'"""
    key, slash, filename = uri.partition('/')
    return key + (slash + quote(filename) if slash else '')


def fproxy_url(base, uri, mime, size):
    return '{0}/freenet:{1}?type={2}&max-size={3}'.format(base.rstrip('/'), key_path(uri), quote(mime, safe='/'), int(size))


def playlist_text(item, base):
    title = ' '.join(item.title.split())
    return '#EXTM3U\n#EXTINF:-1,{0}\n{1}\n'.format(title, fproxy_url(base, item.video_uri, item.mime, item.size))


def _layout(page_title, body, site_title, tagline=''):
    return ('<!DOCTYPE html>\n<html lang="en">\n<head>\n<meta charset="utf-8">\n'
            '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
            '<title>{title}</title>\n<link rel="stylesheet" type="text/css" href="style.css">\n</head>\n<body>\n'
            '<header class="top"><div class="page"><a class="brand" href="index.html">{site}</a>{tagline}</div></header>\n'
            '<div class="page">\n<main>\n{body}\n</main>\n'
            '<footer><p class="warn">{warning}</p></footer>\n</div>\n</body>\n</html>\n').format(
                title=esc(page_title), site=esc(site_title), body=body, warning=esc(WARNING),
                tagline='<span class="tagline">{0}</span>'.format(esc(tagline)) if tagline else '')


def _row(item):
    text = excerpt(item.description)
    return ('<li class="card"><a class="title" href="video-{name}.html">{title}</a><br>'
            '<span class="badge">{day}</span><span class="badge">{size}</span>{text}</li>').format(
        name=esc(item.name), title=esc(item.title), day=esc(item.day), size=human_size(item.size),
        text='<p>{0}</p>'.format(esc(text)) if text else '')


def _listing(heading, items):
    rows = '\n'.join(_row(item) for item in items)
    return '<h1>{0}</h1>\n<ul class="videos">\n{1}\n</ul>'.format(esc(heading), rows)


def _has_playlist(item, playlist_types):
    return playlist_types == 'all' or item.mime.lower() in playlist_types


def _has_player(item, video_tag_types):
    return video_tag_types == 'all' or item.mime.lower() in video_tag_types


def _player(item):
    """The <video> tag. preload="none": nothing is fetched from Hyphanet until the visitor presses play.
    The links under it stay, for a browser or an fproxy that cannot play this file."""
    return ('<video controls preload="none">\n'
            '<source src="/freenet:{path}?type={mime}&amp;max-size={size}" type="{mime}">\n'
            'This browser or this node cannot play the video here. Use the links below.\n'
            '</video>').format(path=esc(key_path(item.video_uri)), mime=esc(quote(item.mime, safe='/')), size=int(item.size))


def _detail(item, base, playlist_types, video_tag_types=()):
    parts = ['<h1>{0}</h1>'.format(esc(item.title)),
             '<p><span class="badge">{0}</span><span class="badge">{1}</span><span class="badge">{2}</span></p>'.format(
                 esc(item.day), human_size(item.size), esc(item.mime))]
    description = text_to_html(item.description)
    if description:
        parts.append('<div class="description">\n{0}\n</div>'.format(description))
    if _has_player(item, video_tag_types):
        parts.append(_player(item))
    box = ['<h2>Watch</h2>']
    if _has_playlist(item, playlist_types):
        box.append('<p><a class="button" href="video-{0}.m3u">Playlist (.m3u)</a></p>\n'
                   '<p class="meta">Open it with your player (mpv, VLC). It points to fproxy on this computer ({1}).</p>'.format(
                       esc(item.name), esc(base)))
    if item.link:
        box.append('<p>In Hyphae Tube or Hyphae Movie, add this link to your library:</p>\n<code>{0}</code>'.format(esc(item.link)))
    box.append('<p class="meta">Direct link (fproxy may show its warning page for this file type): '
               '<a href="/freenet:{0}">{1}</a></p>'.format(esc(key_path(item.video_uri)), esc(item.video_uri.partition('/')[2] or 'file')))
    parts.append('<div class="box">\n{0}\n</div>'.format('\n'.join(box)))
    parts.append('<p><a class="button" href="index.html">All videos</a></p>')
    return '\n'.join(parts)


def _chunks(items, per_page, max_bytes):
    """Fixed chunks from the oldest video. A chunk ends at `per_page` videos or when the next row would
    make the page bigger than `max_bytes`."""
    chunks, current, used = [], [], 0
    for item in items:
        size = len(_row(item).encode('utf-8')) + 1
        if current and (len(current) >= per_page or used + size > max_bytes):
            chunks.append(current)
            current, used = [], 0
        current.append(item)
        used += size
    if current:
        chunks.append(current)
    return chunks


def foreign_files(out_dir):
    """Names in the folder that build_site did not make. Hsite uploads EVERYTHING in the folder (and refuses
    sub-folders), so a site folder must contain nothing else."""
    out_dir = Path(out_dir)
    if not out_dir.is_dir():
        return []
    return sorted(path.name + ('/' if path.is_dir() else '') for path in out_dir.iterdir()
                  if path.is_dir() or not any(fnmatch.fnmatch(path.name, pattern) for pattern in GENERATED))


def _clean(out_dir):
    """Remove what an earlier run made (and nothing else)."""
    for pattern in GENERATED:
        for path in out_dir.glob(pattern):
            path.unlink()


def build_site(items, out_dir, site_title='My videos', tagline='', per_page=PER_PAGE, max_page_bytes=MAX_PAGE_BYTES,
               fproxy=FPROXY, playlist_types=PLAYLIST_TYPES, accent=ACCENT, accent_dark=ACCENT_DARK, css=None,
               video_tag_types=VIDEO_TAG_TYPES):
    """Write the site into `out_dir` (a folder of its own). `css`: your own stylesheet text instead of the
    default one. Returns a report dict: items, pages, files, bytes (all files), largest (name, bytes) and
    warnings (a list of text)."""
    out_dir = Path(out_dir)
    warnings, valid, seen = [], [], set()
    for item in items:
        if not VALID_NAME.match(item.name) or item.name in seen:
            warnings.append('skipped "{0}": the name is empty, used twice, or has characters other than '
                            'letters, digits, ".", "_", "-"'.format(item.name))
            continue
        if not item.video_uri.startswith('CHK@'):
            warnings.append('skipped "{0}": the video has no CHK yet (not uploaded?)'.format(item.name))
            continue
        seen.add(item.name)
        valid.append(item)
    if per_page < 1:
        raise ChannelError('per_page must be at least 1')
    if playlist_types != 'all':
        playlist_types = tuple(kind.lower() for kind in playlist_types)
    if video_tag_types != 'all':
        video_tag_types = tuple(kind.lower() for kind in video_tag_types)
    style = css if css is not None else make_style(accent, accent_dark)
    warnings.extend(check_css(style))

    ordered = sorted(valid, key=lambda item: (item.date, item.name))
    chunks = _chunks(ordered, per_page, max_page_bytes)
    if len(chunks) > MAX_ARCHIVE_PAGES:
        raise ChannelError('{0} archive pages are too many for one front page; split the channel in two'.format(len(chunks)))

    out_dir.mkdir(parents=True, exist_ok=True)
    foreign = foreign_files(out_dir)
    if foreign:
        raise ChannelError('the folder {0} contains other files ({1}); use an empty folder for the site'.format(
            out_dir, ', '.join(foreign[:5]) + (' ...' if len(foreign) > 5 else '')))
    _clean(out_dir)

    files = {'style.css': style}

    for number, chunk in enumerate(chunks, 1):          # archive pages, newest first inside a page
        first, last = chunk[0].day, chunk[-1].day
        heading = 'Page {0}: {1}'.format(number, first if first == last else '{0} to {1}'.format(first, last))
        files['page-{0:04d}.html'.format(number)] = _layout(heading, _listing(heading, list(reversed(chunk))),
                                                            site_title, tagline)

    latest, used = [], 0                                 # front page
    for item in reversed(ordered):
        size = len(_row(item).encode('utf-8')) + 1
        if latest and (len(latest) >= per_page or used + size > max_page_bytes):
            break
        latest.append(item)
        used += size
    body = _listing('Latest videos' if ordered else 'No videos yet', latest)
    if chunks:
        archive = ['<li><a href="page-{0:04d}.html">Page {0}</a> <span class="meta">{1} &middot; {2} videos</span></li>'.format(
            number, esc(chunk[0].day if chunk[0].day == chunk[-1].day else '{0} to {1}'.format(chunk[0].day, chunk[-1].day)),
            len(chunk)) for number, chunk in reversed(list(enumerate(chunks, 1)))]
        body += '\n<h2>Archive</h2>\n<ul class="archive">\n{0}\n</ul>'.format('\n'.join(archive))
    files['index.html'] = _layout(site_title, body, site_title, tagline)

    for item in ordered:                                 # one page and maybe one playlist per video
        files['video-{0}.html'.format(item.name)] = _layout(item.title, _detail(item, fproxy, playlist_types, video_tag_types),
                                                            site_title, tagline)
        if _has_playlist(item, playlist_types):
            files['video-{0}.m3u'.format(item.name)] = playlist_text(item, fproxy)

    total, largest = 0, ('', 0)
    for relative, text in files.items():
        data = text.encode('utf-8')
        (out_dir / relative).write_bytes(data)
        total += len(data)
        if relative.endswith('.html'):
            if len(data) > largest[1]:
                largest = (relative, len(data))
            if len(data) > BIG_PAGE_WARNING:
                warnings.append('{0} is {1} (a very long description?)'.format(relative, human_size(len(data))))
    if total > SITE_WARNING:
        warnings.append('the site is {0}: Hsite will insert some pages on their own as CHKs'.format(human_size(total)))

    return {'items': len(ordered), 'pages': len(chunks), 'files': len(files), 'bytes': total,
            'largest': largest, 'warnings': warnings}
