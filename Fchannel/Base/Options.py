"""
Fchannel: the settings of a site as the user types them (strings) -> checked values.

No window and no node needed, so the Gui and the tests use the same checks.
"""

import re
from pathlib import Path

from .Pages import ACCENT, HEX_COLOUR, PLAYLIST_TYPES, ChannelError, foreign_files

PLAYLIST_CHOICES = (('Ogg videos only', 'ogg'), ('All videos', 'all'), ('No playlists', 'none'))
VIDEO_TAG_CHOICES = (('No video player', 'none'), ('WebM videos', 'webm'), ('All videos', 'all'))
SITE_NAME = re.compile(r'^[A-Za-z0-9][A-Za-z0-9._-]*$')
MAX_PER_PAGE = 500


def playlist_types(choice):
    return {'ogg': PLAYLIST_TYPES, 'all': 'all', 'none': ()}[choice]


def video_tag_types(choice):
    return {'webm': ('video/webm',), 'all': 'all', 'none': ()}[choice]


def lighten(colour, amount=0.45):
    """'#2b6cb0' -> a lighter colour for the dark theme (mixed with white)."""
    colour = colour.lstrip('#')
    if len(colour) == 3:
        colour = ''.join(digit * 2 for digit in colour)
    mixed = [round(int(colour[i:i + 2], 16) + (255 - int(colour[i:i + 2], 16)) * amount) for i in (0, 2, 4)]
    return '#{0:02x}{1:02x}{2:02x}'.format(*mixed)


def parse_options(values, publishing=False):
    """values: dict of strings (title, tagline, folder, accent, per_page, playlists, name, css).
    Returns a dict of checked values or raises ChannelError with a message for the user."""
    title = values.get('title', '').strip()
    if not title:
        raise ChannelError('Give the website a title.')

    folder_text = values.get('folder', '').strip()
    if not folder_text:
        raise ChannelError('Choose the folder where the website is made.')
    folder = Path(folder_text).expanduser()
    if folder.exists() and not folder.is_dir():
        raise ChannelError('{0} is a file, not a folder.'.format(folder))
    foreign = foreign_files(folder)
    if foreign:
        raise ChannelError('The folder {0} contains other files ({1}).\n\nThe website folder must be empty or only '
                           'contain what this program made, because everything in it is uploaded.'.format(
                               folder, ', '.join(foreign[:5]) + (' ...' if len(foreign) > 5 else '')))

    accent = values.get('accent', '').strip() or ACCENT
    if not HEX_COLOUR.match(accent):
        raise ChannelError('The colour must look like #2b6cb0.')

    try:
        per_page = int(str(values.get('per_page', '')).strip())
    except ValueError:
        raise ChannelError('Videos per page must be a number.')
    if not 1 <= per_page <= MAX_PER_PAGE:
        raise ChannelError('Videos per page: between 1 and {0}.'.format(MAX_PER_PAGE))

    playlists = values.get('playlists', 'ogg')
    if playlists not in dict((key, label) for label, key in PLAYLIST_CHOICES):
        raise ChannelError('Unknown playlist choice.')

    video_tag = values.get('video_tag', 'none')
    if video_tag not in dict((key, label) for label, key in VIDEO_TAG_CHOICES):
        raise ChannelError('Unknown video player choice.')

    css = values.get('css', '').strip()
    css_file = None
    if css:
        css_file = Path(css).expanduser()
        if not css_file.is_file():
            raise ChannelError('The stylesheet {0} does not exist.'.format(css_file))

    name = values.get('name', '').strip()
    if publishing or name:
        if not SITE_NAME.match(name):
            raise ChannelError('The name on Hyphanet may only contain letters, digits, ".", "_" and "-".')

    return {'title': title, 'tagline': values.get('tagline', '').strip(), 'folder': str(folder),
            'accent': accent, 'accent_dark': lighten(accent), 'per_page': per_page, 'playlists': playlists, 'video_tag': video_tag,
            'css_file': str(css_file) if css_file else None, 'name': name}
