"""
Where Hyphae keeps the files of the user. Nothing here needs a window.

    home()                 the folder of all apps
                             Linux, FreeBSD, OpenBSD:  $XDG_CONFIG_HOME/hyphae  (normally ~/.config/hyphae)
                             macOS:                    ~/Library/Application Support/Hyphae
                             Windows:                  %APPDATA%\\Hyphae
                           HYPHAE_HOME moves all of it somewhere else.
    app_dir('chat')        home()/chat        (HYPHAE_CHAT_HOME moves only this app)
    log_dir('chat')        home()/logs        (or <HYPHAE_CHAT_HOME>/logs, so a test user keeps its logs apart)
    log_file('chat')       log_dir()/chat.log, the base name of chat-2026-12-18.log (see Fcp/Logs.py)

Layout:

    ~/.config/hyphae/
        chat/      conf  chat.db  gui.conf
        radio/     conf  radio.db  gui.conf
        ...
        menu/      gui.conf
        logs/      chat-2026-12-18.log  radio-2026-12-18.log  menu-chat-2026-12-18.log ...
"""

import os
import sys
from pathlib import Path

# the folder of the Site app was called "freewebsite" before; it is moved once to "site"
_OLD_NAMES = {'site': ('freewebsite', 'freewebsite.db', 'site.db')}


def home():
    override = os.environ.get('HYPHAE_HOME')
    if override:
        return Path(override).expanduser()
    if sys.platform == 'win32':
        return Path(os.environ.get('APPDATA') or Path.home() / 'AppData' / 'Roaming') / 'Hyphae'
    if sys.platform == 'darwin':
        return Path.home() / 'Library' / 'Application Support' / 'Hyphae'
    return Path(os.environ.get('XDG_CONFIG_HOME') or Path.home() / '.config') / 'hyphae'


def _override(key):
    value = os.environ.get('HYPHAE_{0}_HOME'.format(key.upper()))
    return Path(value).expanduser() if value else None


def app_dir(key, create=True):
    """The folder of one app (see the top of the file)."""
    folder = _override(key) or home() / key
    if key in _OLD_NAMES and _override(key) is None:
        _move_old(key, folder)
    if create:
        folder.mkdir(parents=True, exist_ok=True)
    return folder


def log_dir(key=None, create=True):
    override = _override(key) if key else None
    folder = (override or home()) / 'logs'
    if create:
        folder.mkdir(parents=True, exist_ok=True)
    return folder


def log_file(key):
    return log_dir(key) / '{0}.log'.format(key)


def _move_old(key, folder):
    """Rename the folder (and the database) of an app that had another name, once."""
    old_name, old_db, new_db = _OLD_NAMES[key]
    old = folder.parent / old_name
    if folder.exists() or not old.is_dir():
        return
    try:
        old.rename(folder)
        if (folder / old_db).exists() and not (folder / new_db).exists():
            (folder / old_db).rename(folder / new_db)
    except OSError:
        pass                                        # the old folder stays; the app starts with a new one
