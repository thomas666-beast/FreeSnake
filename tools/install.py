"""
Install Hyphae for one user (or for everybody) on Linux, FreeBSD, OpenBSD and macOS.

    python3 tools/install.py install      [--prefix ~/.local]
    python3 tools/install.py uninstall    [--prefix ~/.local]
    python3 tools/install.py status       [--prefix ~/.local]

"make install", "make uninstall" and "make status" call this. What it makes (prefix ~/.local):

    ~/.local/lib/hyphae/                    the program: a Python environment of its own with Hyphae in it
    ~/.local/lib/hyphae/installed.txt       every file listed below, so uninstall removes exactly these
    ~/.local/bin/hyphae                     the menu
    ~/.local/bin/hyphae-radio ... -drive    one command per app
    ~/.local/share/applications/hyphae*.desktop              the apps in the menu of the desktop (not macOS)
    ~/.local/share/icons/hicolor/<size>/apps/hyphae*.png     their icons (not macOS)

Your own files (keys, databases, settings, logs) are in ~/.config/hyphae/ and are never touched,
not even by uninstall.

The Python environment uses the Python that runs this script, with its Tk (tkinter). The packages that
Hyphae needs are downloaded by pip once, during the install.
"""

import argparse
import os
import shutil
import subprocess
import sys
import venv
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from Hyphae.Apps import APPS  # noqa: E402  (the list of the apps; nothing here needs a window)

ICONS = ROOT / 'Hyphae' / 'assets' / 'icons'
ICON_SIZES = (16, 24, 32, 48, 64, 128, 256, 512)
MANIFEST = 'installed.txt'
MENU = ('hyphae', 'Hyphae', 'Start the Hyphae apps for Hyphanet')


def say(text):
    print(text, flush=True)


def entries():
    """(command, title, description, icon key) of the menu and of every app."""
    yield MENU[0], MENU[1], MENU[2], 'hyphae'
    for app in APPS:
        yield 'hyphae-{0}'.format(app.key), app.title, app.description, app.key


def paths(prefix):
    prefix = Path(prefix).expanduser().resolve()
    return {'prefix': prefix, 'lib': prefix / 'lib' / 'hyphae', 'bin': prefix / 'bin',
            'apps': prefix / 'share' / 'applications', 'icons': prefix / 'share' / 'icons' / 'hicolor'}


def desktop_file(command, title, description, icon, bin_dir):
    window_class = 'Hyphae' if command == 'hyphae' else 'Hyphae-' + command.split('-', 1)[1]
    return '\n'.join(['[Desktop Entry]', 'Type=Application', 'Version=1.0', 'Name={0}'.format(title),
                      'Comment={0}'.format(description), 'Exec={0}'.format(bin_dir / command),
                      'Icon={0}'.format('hyphae' if icon == 'hyphae' else 'hyphae-' + icon), 'Terminal=false',
                      'Categories=Network;P2P;', 'StartupWMClass={0}'.format(window_class), ''])


def run(command, quiet=True):
    result = subprocess.run(command, stdout=subprocess.PIPE if quiet else None, stderr=subprocess.STDOUT if quiet else None,
                            text=True)
    if result.returncode != 0:
        if quiet and result.stdout:
            sys.stderr.write(result.stdout[-4000:])
        raise SystemExit('failed: {0}'.format(' '.join(str(part) for part in command)))


def install(prefix, source=ROOT):
    where = paths(prefix)
    lib, made = where['lib'], []
    if lib.exists():
        say('Removing the old program in {0} (your data in ~/.config/hyphae stays)'.format(lib))
        uninstall(prefix, quiet=True)

    say('Making the Python environment   {0}'.format(lib))
    venv.EnvBuilder(with_pip=True, clear=True).create(str(lib))
    python = lib / 'bin' / 'python'
    say('Installing Hyphae and the packages it needs (pip downloads them once)')
    run([str(python), '-m', 'pip', 'install', '--quiet', '--disable-pip-version-check', '--upgrade', 'pip'])
    run([str(python), '-m', 'pip', 'install', '--quiet', '--disable-pip-version-check', str(source)])

    where['bin'].mkdir(parents=True, exist_ok=True)
    for command, _title, _description, _icon in entries():
        link = where['bin'] / command
        if link.is_symlink() or link.exists():
            link.unlink()
        link.symlink_to(lib / 'bin' / command)
        made.append(link)
    say('Commands                        {0}/hyphae, hyphae-radio ... hyphae-drive'.format(where['bin']))

    if sys.platform != 'darwin':
        where['apps'].mkdir(parents=True, exist_ok=True)
        for command, title, description, icon in entries():
            target = where['apps'] / '{0}.desktop'.format(command)
            target.write_text(desktop_file(command, title, description, icon, where['bin']), encoding='utf-8')
            made.append(target)
            for size in ICON_SIZES:
                picture = ICONS / icon / '{0}.png'.format(size)
                if not picture.exists():
                    continue
                folder = where['icons'] / '{0}x{0}'.format(size) / 'apps'
                folder.mkdir(parents=True, exist_ok=True)
                name = 'hyphae.png' if icon == 'hyphae' else 'hyphae-{0}.png'.format(icon)
                shutil.copyfile(picture, folder / name)
                made.append(folder / name)
        refresh_desktop(where)
        say('Desktop menu entries and icons  {0}'.format(where['apps']))

    (lib / MANIFEST).write_text(''.join('{0}\n'.format(path) for path in made), encoding='utf-8')
    on_path = str(where['bin']) in os.environ.get('PATH', '').split(os.pathsep)
    say('Installed. Start the menu with: hyphae' if on_path else
        'Installed. Start the menu with: {0}/hyphae   ({0} is not in your PATH)'.format(where['bin']))


def refresh_desktop(where):
    """Tell the desktop that there are new entries and icons (only when the tools are there)."""
    for command in (['update-desktop-database', '-q', str(where['apps'])],
                    ['gtk-update-icon-cache', '-q', '-t', '-f', str(where['icons'])]):
        if shutil.which(command[0]):
            subprocess.run(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def uninstall(prefix, quiet=False):
    where = paths(prefix)
    manifest = where['lib'] / MANIFEST
    removed = 0
    if manifest.exists():
        for line in manifest.read_text(encoding='utf-8').splitlines():
            path = Path(line)
            if line and (path.is_symlink() or path.is_file()):
                path.unlink()
                removed += 1
    if where['lib'].exists():
        shutil.rmtree(where['lib'])
    if sys.platform != 'darwin' and where['apps'].exists():
        refresh_desktop(where)
    if not quiet:
        say('Removed Hyphae from {0} ({1} files and the program). Your data in ~/.config/hyphae is kept.'.format(
            where['prefix'], removed))


def status(prefix):
    where = paths(prefix)
    python = where['lib'] / 'bin' / 'python'
    if not python.exists():
        say('Hyphae is not installed in {0}'.format(where['prefix']))
        return 1
    version = subprocess.run([str(python), '-c', 'import Hyphae; print(Hyphae.__version__)'],
                             stdout=subprocess.PIPE, text=True).stdout.strip()
    say('Hyphae {0} is installed in {1}'.format(version or '?', where['lib']))
    for command, *_rest in entries():
        say('  {0:<16}{1}'.format(command, 'ok' if (where['bin'] / command).exists() else 'missing'))
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description='Install Hyphae on Linux, FreeBSD, OpenBSD or macOS.')
    parser.add_argument('action', choices=('install', 'uninstall', 'status'))
    parser.add_argument('--prefix', default=os.environ.get('PREFIX') or '~/.local',
                        help='where to install (default ~/.local; /usr/local for everybody, with sudo)')
    args = parser.parse_args(argv)
    if sys.platform == 'win32':
        raise SystemExit('On Windows use the installer: see the README, section "Install on Windows".')
    if args.action == 'install':
        install(args.prefix)
    elif args.action == 'uninstall':
        uninstall(args.prefix)
    else:
        return status(args.prefix)
    return 0


if __name__ == '__main__':
    sys.exit(main())
