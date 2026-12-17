"""
Hchannel: make a freesite from the videos you published with Hyphae Tube, and upload it with Hsite.

    from Hchannel.Base.Channel import Channel

    channel = Channel('/path/for/the/site')
    report = channel.generate(site_title='My videos', tagline='Videos from me')   # needs no node
    uri = channel.publish('my_channel')                                          # insert / update with Hsite

From a terminal:

    python -m Hchannel.Base.Channel --title "My videos" --out /path/for/the/site
    python -m Hchannel.Base.Channel --title "My videos" --out /path/for/the/site --publish my_channel
    python -m Hchannel.Base.Channel --accent '#c0392b'            # another main colour
    python -m Hchannel.Base.Channel --css my_style.css            # your own stylesheet
"""

import argparse
import sqlite3
from pathlib import Path

from .Pages import (Item, build_site, ChannelError, foreign_files, FPROXY, PER_PAGE, MAX_PAGE_BYTES, PLAYLIST_TYPES,
                    VIDEO_TAG_TYPES, ACCENT, ACCENT_DARK)

DEFAULT_OUT = str(Path.home() / '.config' / 'hyphae' / 'freechannel' / 'site')


def items_from_ftube(db_filename=None):
    """The videos that you published with Hyphae Tube (uploaded ones only). The database is only read."""
    if db_filename is None:
        from Htube.Base.Core import DB_FILENAME as db_filename
    if not Path(db_filename).exists():
        raise ChannelError('Hyphae Tube database not found: {0}'.format(db_filename))
    con = sqlite3.connect('file:{0}?mode=ro'.format(Path(db_filename).as_posix()), uri=True)
    con.row_factory = sqlite3.Row
    try:
        rows = con.execute("""SELECT name, title, description, video_chk, published_at, size, mime, pub, version
                              FROM video WHERE is_uploaded = 1 AND video_chk IS NOT NULL
                              ORDER BY published_at, name""").fetchall()
    finally:
        con.close()
    return [Item(name=row['name'], title=row['title'], date=row['published_at'] or '',
                 description=row['description'] or '', video_uri=row['video_chk'], size=row['size'],
                 mime=row['mime'], link='{0}-{1}'.format(row['pub'], row['version'])) for row in rows]


class Channel(object):
    def __init__(self, out_dir=None, ftube_db=None, per_page=PER_PAGE, max_page_bytes=MAX_PAGE_BYTES,
                 fproxy=FPROXY, playlist_types=PLAYLIST_TYPES, accent=ACCENT, accent_dark=ACCENT_DARK, css_file=None,
                 video_tag_types=VIDEO_TAG_TYPES):
        self.out_dir = Path(out_dir or DEFAULT_OUT)
        self.ftube_db = ftube_db
        self.per_page = per_page
        self.max_page_bytes = max_page_bytes
        self.fproxy = fproxy
        self.playlist_types = playlist_types
        self.video_tag_types = video_tag_types
        self.accent = accent
        self.accent_dark = accent_dark
        self.css_file = css_file          # a stylesheet of your own instead of the default one

    def items(self):
        """The videos that will be on the website (uploaded ones)."""
        return items_from_ftube(self.ftube_db)

    def generate(self, site_title='My videos', tagline='', items=None):
        """Write the site into out_dir. `items` (a list of Item) replaces the Hyphae Tube videos, for
        other sources. Returns the report of Pages.build_site."""
        if items is None:
            items = items_from_ftube(self.ftube_db)
        css = Path(self.css_file).read_text(encoding='utf-8') if self.css_file else None
        return build_site(items, self.out_dir, site_title=site_title, tagline=tagline, per_page=self.per_page,
                          max_page_bytes=self.max_page_bytes, fproxy=self.fproxy, playlist_types=self.playlist_types,
                          accent=self.accent, accent_dark=self.accent_dark, css=css,
                          video_tag_types=self.video_tag_types)

    def publish(self, name, site=None):
        """Upload out_dir as the freesite `name` with Hsite: a new site, the next version of an uploaded
        site, or the resume of an interrupted upload. Returns the URI. Blocks until the node is done."""
        if not (self.out_dir / 'index.html').is_file():
            raise ChannelError('nothing to upload: run generate() first')
        if foreign_files(self.out_dir):
            raise ChannelError('the site folder contains other files; Hsite would upload them too')
        owner = site is None
        if owner:
            from Hsite.Base.WebSite import WebSite
            site = WebSite()
        try:
            row = site.select_website(name)
            if row and row['is_uploaded']:
                return site.update(name, str(self.out_dir), 'index.html')
            return site.insert(name, str(self.out_dir), 'index.html')
        finally:
            if owner:
                site.close()


def main(argv=None):
    parser = argparse.ArgumentParser(description='Make a freesite from your Hyphae Tube videos.')
    parser.add_argument('--out', default=DEFAULT_OUT, help='folder for the site')
    parser.add_argument('--title', default='My videos')
    parser.add_argument('--tagline', default='')
    parser.add_argument('--per-page', type=int, default=PER_PAGE)
    parser.add_argument('--fproxy', default=FPROXY, help='address of fproxy written into the playlists')
    parser.add_argument('--playlists', choices=('ogg', 'all', 'none'), default='ogg',
                        help='which videos get a playlist (default: Ogg only)')
    parser.add_argument('--video-tag', choices=('none', 'webm', 'all'), default='none',
                        help='which videos get a <video> player on their page (default: none; fproxy cannot filter WebM yet)')
    parser.add_argument('--accent', default=ACCENT, help='main colour, e.g. #2b6cb0')
    parser.add_argument('--accent-dark', default=ACCENT_DARK, help='main colour of the dark theme')
    parser.add_argument('--css', metavar='FILE', help='your own stylesheet instead of the default one')
    parser.add_argument('--publish', metavar='NAME', help='upload it as freesite NAME (needs the node)')
    args = parser.parse_args(argv)

    types = {'ogg': PLAYLIST_TYPES, 'all': 'all', 'none': ()}[args.playlists]
    channel = Channel(args.out, per_page=args.per_page, fproxy=args.fproxy, playlist_types=types,
                      accent=args.accent, accent_dark=args.accent_dark, css_file=args.css,
                      video_tag_types={'webm': ('video/webm',), 'all': 'all', 'none': ()}[args.video_tag])
    report = channel.generate(args.title, args.tagline)
    print('{items} videos, {pages} archive pages, {files} files, {bytes} bytes in {0}'.format(args.out, **report))
    for warning in report['warnings']:
        print('warning:', warning)
    if args.publish:
        print('URI:', channel.publish(args.publish))


if __name__ == '__main__':
    main()
