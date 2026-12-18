"""
Pack Hyphae into one program with its own Python, for the system this runs on:

    python tools/package.py            ("make package" makes a build environment and runs this)

    Linux, FreeBSD, OpenBSD  dist/Hyphae-<version>-<system>-<machine>.tar.gz
                             (unpack it, then ./install.sh: commands, desktop entries and icons)
    Windows                  dist/Hyphae-<version>-windows-setup.exe   when Inno Setup (iscc) is installed
                             dist/Hyphae-<version>-windows-<machine>.zip   always
    macOS                    dist/Hyphae-<version>-macos-<machine>.dmg   (and a .zip of Hyphae.app)

PyInstaller can only pack for the system it runs on, so run this once on every system you want.
The program still needs two things from the system:  mpv (libmpv, for playing) and, except on Windows,
libmagic. See the README, section "Packages for other systems".

Options:
    --libmpv PATH   copy this libmpv (mpv-2.dll, libmpv.dylib, libmpv.so.2) into the program
"""

import argparse
import platform
import shutil
import subprocess
import sys
import tarfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import Hyphae  # noqa: E402
from Hyphae.Apps import APPS  # noqa: E402

PACKAGES = ('Fcp', 'Hyphae', 'Hradio', 'Hsite', 'Htube', 'Hmovie', 'Hchat', 'Hsocial', 'Hchannel', 'Hdrive')
BUILD = ROOT / 'build' / 'package'
DIST = ROOT / 'dist'
ICONS = ROOT / 'Hyphae' / 'assets' / 'icons'


def say(text):
    print(text, flush=True)


def system_name():
    if sys.platform == 'win32':
        return 'windows'
    if sys.platform == 'darwin':
        return 'macos'
    return platform.system().lower()                  # linux, freebsd, openbsd


def machine():
    return {'amd64': 'x86_64', 'x64': 'x86_64', 'aarch64': 'arm64'}.get(platform.machine().lower(),
                                                                       platform.machine().lower())


def pyinstaller(libmpv=None):
    try:
        import PyInstaller.__main__ as pyi
    except ImportError:
        raise SystemExit('PyInstaller is missing: run "make package" (it installs it in a build environment)')
    shutil.rmtree(BUILD, ignore_errors=True)
    separator = ';' if sys.platform == 'win32' else ':'
    args = [str(ROOT / 'tools' / 'hyphae_entry.py'), '--name', 'Hyphae', '--noconfirm', '--clean', '--windowed',
            '--log-level', 'WARN', '--distpath', str(BUILD / 'dist'), '--workpath', str(BUILD / 'work'),
            '--specpath', str(BUILD), '--paths', str(ROOT),
            '--add-data', '{0}{1}Hyphae/assets'.format(ROOT / 'Hyphae' / 'assets', separator)]
    for package in PACKAGES:
        args += ['--collect-submodules', package]
    if sys.platform == 'win32':
        args += ['--icon', str(ICONS / 'hyphae.ico')]
    elif sys.platform == 'darwin':
        args += ['--icon', str(ICONS / 'hyphae.icns'), '--osx-bundle-identifier', 'org.hyphae.Hyphae']
    if libmpv:
        args += ['--add-binary', '{0}{1}.'.format(Path(libmpv).resolve(), separator)]
    say('PyInstaller: packing Hyphae {0} for {1} {2}'.format(Hyphae.__version__, system_name(), machine()))
    pyi.run(args)
    return BUILD / 'dist'


def apps_list():
    lines = ['hyphae|hyphae|Hyphae|Start the Hyphae apps for Hyphanet']
    lines += ['hyphae-{0}|{0}|{1}|{2}'.format(app.key, app.title, app.description) for app in APPS]
    return '\n'.join(lines) + '\n'


def pack_unix(built):
    name = 'Hyphae-{0}-{1}-{2}'.format(Hyphae.__version__, system_name(), machine())
    stage = BUILD / name
    shutil.copytree(built / 'Hyphae', stage / 'Hyphae', symlinks=True)
    shutil.copytree(ICONS, stage / 'icons', ignore=shutil.ignore_patterns('*.ico', '*.icns'))
    for script in ('install.sh', 'uninstall.sh'):
        shutil.copyfile(ROOT / 'packaging' / 'unix' / script, stage / script)
        (stage / script).chmod(0o755)
    (stage / 'apps.txt').write_text(apps_list(), encoding='utf-8')
    shutil.copyfile(ROOT / 'LICENSE', stage / 'LICENSE')
    DIST.mkdir(exist_ok=True)
    target = DIST / (name + '.tar.gz')
    with tarfile.open(target, 'w:gz') as archive:
        archive.add(stage, arcname=name)
    return [target]


def zip_folder(folder, target, base):
    with zipfile.ZipFile(target, 'w', zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(folder.rglob('*')):
            archive.write(path, Path(base) / path.relative_to(folder))


def pack_windows(built):
    DIST.mkdir(exist_ok=True)
    made = []
    target = DIST / 'Hyphae-{0}-windows-{1}.zip'.format(Hyphae.__version__, machine())
    (built / 'Hyphae' / 'icons').mkdir(exist_ok=True)
    for icon in ICONS.glob('*.ico'):                    # the shortcuts of the zip and of the setup use them
        shutil.copyfile(icon, built / 'Hyphae' / 'icons' / icon.name)
    zip_folder(built / 'Hyphae', target, 'Hyphae')
    made.append(target)
    iscc = shutil.which('iscc') or shutil.which('ISCC')
    for candidate in (r'C:\Program Files (x86)\Inno Setup 6\ISCC.exe', r'C:\Program Files\Inno Setup 6\ISCC.exe'):
        if not iscc and Path(candidate).exists():
            iscc = candidate
    if iscc:
        subprocess.run([iscc, '/Q', '/DAppVersion={0}'.format(Hyphae.__version__),
                        '/DSourceDir={0}'.format(built / 'Hyphae'), '/DIconDir={0}'.format(ICONS),
                        '/DOutputDir={0}'.format(DIST), str(ROOT / 'packaging' / 'windows' / 'hyphae.iss')], check=True)
        made.append(DIST / 'Hyphae-{0}-windows-setup.exe'.format(Hyphae.__version__))
    else:
        say('Inno Setup (iscc) not found: only the .zip was made. Install Inno Setup 6 for a setup.exe.')
    return made


def pack_macos(built):
    DIST.mkdir(exist_ok=True)
    app = built / 'Hyphae.app'
    name = 'Hyphae-{0}-macos-{1}'.format(Hyphae.__version__, machine())
    made = []
    target = DIST / (name + '.zip')
    subprocess.run(['ditto', '-c', '-k', '--keepParent', str(app), str(target)], check=True)
    made.append(target)
    if shutil.which('hdiutil'):
        stage = BUILD / 'dmg'
        stage.mkdir()
        shutil.copytree(app, stage / 'Hyphae.app', symlinks=True)
        (stage / 'Applications').symlink_to('/Applications')
        dmg = DIST / (name + '.dmg')
        dmg.unlink(missing_ok=True)
        subprocess.run(['hdiutil', 'create', '-quiet', '-volname', 'Hyphae', '-srcfolder', str(stage),
                        '-ov', '-format', 'UDZO', str(dmg)], check=True)
        made.append(dmg)
    return made


def main(argv=None):
    parser = argparse.ArgumentParser(description='Pack Hyphae into one program for this system.')
    parser.add_argument('--libmpv', help='a libmpv to put into the program (mpv-2.dll, libmpv.dylib, ...)')
    args = parser.parse_args(argv)
    built = pyinstaller(args.libmpv)
    if sys.platform == 'win32':
        made = pack_windows(built)
    elif sys.platform == 'darwin':
        made = pack_macos(built)
    else:
        made = pack_unix(built)
    for path in made:
        say('Made {0}'.format(path.relative_to(ROOT)))
    return 0


if __name__ == '__main__':
    sys.exit(main())
