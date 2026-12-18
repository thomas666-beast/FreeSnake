"""
Hyphae menu: what it knows about the apps, and how it starts them.

Nothing here needs a window, so it can be tested. Every app is started as a program of its own
("python -m Hchat.Gui.ChatGui"), never inside the menu: a crash or a frozen window of one app can not
touch the menu or the other apps. The apps still run on their own, exactly as before.
"""

import importlib.util
import os
import socket
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

from Fcp import Logs

from . import Paths

ROOT = Path(__file__).resolve().parent.parent                 # the folder that contains Hchat/, Hradio/, ...
CONFIG_DIR = Paths.app_dir('menu', create=False)             # ~/.config/hyphae/menu (see Paths.py)
LOG_DIR = Paths.log_dir('menu', create=False)                # ~/.config/hyphae/logs

DEFAULT_HOST = '127.0.0.1'
DEFAULT_FCP_PORT = 9481
DEFAULT_FPROXY_PORT = 8888

# the Python module that a package needs, and what to do when it is missing
NEEDS = {
    'magic': ('python-magic', 'pip install python-magic   (and libmagic: sudo pacman -S file)'),
    'mpv': ('python-mpv', 'pip install python-mpv   (and the player: sudo pacman -S mpv)'),
    'cryptography': ('cryptography', 'pip install cryptography'),
}


class LauncherError(Exception):
    pass


@dataclass(frozen=True)
class AppInfo:
    key: str                    # python -m Hyphae <key>
    title: str
    description: str
    module: str                 # python -m <module>
    needs: tuple = ()


# The module of every app is its window: <package>.Gui.<Window>. A card whose file is not found
# shows "not installed", so a wrong name here is visible at once.
APPS = (
    AppInfo('radio', 'Hyphae Radio', 'Publish folders of audio files as a radio, and listen to radios.',
            'Hradio.Gui.RadioGui', ('magic', 'mpv')),
    AppInfo('site', 'Hyphae Site', 'Publish a folder as a website (a freesite).',
            'Hsite.Gui.SiteGui', ('magic',)),
    AppInfo('tube', 'Hyphae Tube', 'Publish videos with a title and a description, watch videos, and make a website of them.',
            'Htube.Gui.TubeGui', ('magic', 'mpv')),
    AppInfo('movie', 'Hyphae Movie', 'Publish movies and series with seasons and episodes, and watch them.',
            'Hmovie.Gui.MovieGui', ('magic', 'mpv')),
    AppInfo('chat', 'Hyphae Chat', 'Private, encrypted chat between two friends.',
            'Hchat.Gui.ChatGui', ('cryptography',)),
    AppInfo('social', 'Hyphae Social', 'Public posts, and the posts of the people you follow.',
            'Hsocial.Gui.SocialGui'),
    AppInfo('drive', 'Hyphae Drive', 'Keep your files in Hyphanet, share them, and have them repaired when they fade.',
            'Hdrive.Gui.DriveGui', ('cryptography',)),
)


def find_app(name, apps=APPS):
    """'chat', 'Hyphae Chat' or 'Hchat.Gui.ChatGui' -> AppInfo, or None."""
    name = name.strip().lower()
    for app in apps:
        if name in (app.key, app.title.lower(), app.module.lower()):
            return app
    return None


def script_path(app, root=ROOT):
    return Path(root).joinpath(*app.module.split('.')).with_suffix('.py')


def is_installed(app, root=ROOT):
    """True when the window module of the app can be started: a file in the project folder, or a module
    that Python finds (installed with pip, or packed into one program)."""
    if script_path(app, root).is_file():
        return True
    try:
        return importlib.util.find_spec(app.module) is not None
    except (ImportError, ValueError):
        return False


def command(app):
    """How to start the app. A program that was packed into one executable cannot run "-m", so it
    starts itself again with --run."""
    if getattr(sys, 'frozen', False):
        return [sys.executable, '--run', app.key]
    return [sys.executable, '-m', app.module]


def console_stem(app):
    """What an app prints (errors, a crash) goes to logs/menu-<app>-<date>.log."""
    return 'menu-{0}'.format(app.key)


def log_path(app, log_dir=LOG_DIR):
    """The newest console log of the app (a file that may not exist yet)."""
    return Logs.latest(log_dir, console_stem(app)) or Path(log_dir) / Logs.dated_name(console_stem(app), Logs.today())


def tail(path, lines=15, limit=6000, start=0):
    """The last lines of a log file after byte `start` ('' when there is none)."""
    try:
        with open(path, 'rb') as handle:
            handle.seek(0, os.SEEK_END)
            handle.seek(max(handle.tell() - limit, start, 0))
            text = handle.read().decode('utf-8', 'replace')
    except OSError:
        return ''
    return '\n'.join(text.strip().splitlines()[-lines:])


def port_open(host, port, timeout=0.5):
    try:
        with socket.create_connection((host, int(port)), timeout=timeout):
            return True
    except (OSError, ValueError):
        return False


def missing_modules(names, timeout=30):
    """Which of the Python modules can not be imported. Every module is tried in a program of its own,
    so that a library like libmpv is never loaded into the menu. A packed program has no Python to start:
    there the module is only looked for, not loaded."""
    if getattr(sys, 'frozen', False):
        return [name for name in sorted(set(names)) if importlib.util.find_spec(name) is None]
    missing = []
    for name in sorted(set(names)):
        try:
            process = subprocess.Popen([sys.executable, '-c', 'import {0}'.format(name)],
                                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL)
            if process.wait(timeout) != 0:
                missing.append(name)
        except (OSError, subprocess.TimeoutExpired):
            missing.append(name)
    return missing


@dataclass(frozen=True)
class Finished:
    app: AppInfo
    code: int
    log: str                    # the end of the log of the app

    @property
    def failed(self):
        return self.code != 0


class Runner(object):
    """Starts the apps and notices when they end."""

    def __init__(self, root=ROOT, log_dir=LOG_DIR, build_command=command):
        self.root = Path(root)
        self.log_dir = Path(log_dir)
        self.build_command = build_command
        self.procs = {}                 # key -> (AppInfo, Popen, log file, where this run starts in it)

    def is_running(self, app):
        entry = self.procs.get(app.key)
        return entry is not None and entry[1].poll() is None

    def running(self):
        return [entry[0] for entry in self.procs.values() if entry[1].poll() is None]

    def pid(self, app):
        entry = self.procs.get(app.key)
        return entry[1].pid if entry else None

    def start(self, app):
        if not is_installed(app, self.root):
            raise LauncherError('{0} is not installed (missing {1})'.format(app.title, script_path(app, self.root)))
        if self.is_running(app):
            raise LauncherError('{0} is already open'.format(app.title))
        self.log_dir.mkdir(parents=True, exist_ok=True)
        Logs.prune(self.log_dir, console_stem(app))
        path = self.log_dir / Logs.dated_name(console_stem(app), Logs.today())
        environment = dict(os.environ, PYTHONUNBUFFERED='1')
        with open(path, 'ab') as log:
            start = log.tell()
            log.write('# {0} started {1}\n'.format(app.title, time.strftime('%Y-%m-%d %H:%M:%S')).encode())
            log.flush()
            try:
                process = subprocess.Popen(self.build_command(app), cwd=str(self.root), stdin=subprocess.DEVNULL,
                                           stdout=log, stderr=subprocess.STDOUT, env=environment)
            except OSError as error:
                raise LauncherError('could not start {0}: {1}'.format(app.title, error)) from None
        self.procs[app.key] = (app, process, path, start)
        return process

    def poll(self):
        """The apps that ended since the last call (a list of Finished)."""
        done = []
        for key, (app, process, path, start) in list(self.procs.items()):
            code = process.poll()
            if code is not None:
                del self.procs[key]
                done.append(Finished(app, code, tail(path, start=start)))
        return done


def describe_setup(missing, apps=APPS, root=ROOT):
    """A text for the "Check setup" button. `missing`: the modules that missing_modules() could not import."""
    lines = ['Python {0}.{1}.{2} ({3})'.format(*sys.version_info[:3], sys.executable), 'Folder of the apps: {0}'.format(root), '']
    for name, (package, fix) in NEEDS.items():
        users = [app.title for app in apps if name in app.needs]
        if not users:
            continue
        if name in missing:
            lines.append('MISSING  {0}  (needed by {1})\n         {2}'.format(package, ', '.join(users), fix))
        else:
            lines.append('ok       {0}'.format(package))
    lines.append('')
    for app in apps:
        notes = []
        if not is_installed(app, root):
            notes.append('files not found')
        notes += ['needs {0}'.format(NEEDS[name][0]) for name in app.needs if name in missing]
        lines.append('{0}  {1}'.format('ready  ' if not notes else 'NOT READY', app.title + ('   (' + ', '.join(notes) + ')' if notes else '')))
    lines += ['', 'Tk (the windows) works, otherwise you would not see this.',
              'The Hyphanet node is checked in the menu (FCP and fproxy ports).']
    return '\n'.join(lines)
