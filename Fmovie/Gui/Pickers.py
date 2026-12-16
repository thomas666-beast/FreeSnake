"""
File choosers. The built-in Tk file dialog is a Tk window that is created and destroyed inside your program,
which is where X11 errors such as BadWindow / X_QueryTree show up on some systems. zenity (GTK) and kdialog (KDE)
run in their own process and look like the rest of your desktop, so they are used when they are installed
(Arch Linux: sudo pacman -S zenity). Without them the Tk dialog is used.
"""

import os
import shutil
import subprocess
from pathlib import Path


def _native():
    for name in ('zenity', 'kdialog'):
        if shutil.which(name):
            return name
    return None


def _run(command):
    """The text the chooser printed, or '' when it was cancelled."""
    try:
        result = subprocess.run(command, capture_output=True, text=True)
    except OSError:
        return ''
    return result.stdout.strip('\n') if result.returncode == 0 else ''


def _patterns(filetypes):
    """[('Video files', '*.mp4 *.mkv'), ('All files', '*')] -> [('Video files', ['*.mp4', '*.mkv']), ...]"""
    return [(name, pattern.split()) for name, pattern in (filetypes or [])]


def open_files(parent, title, filetypes=None):
    """Several files. Returns a list of paths (empty when cancelled)."""
    tool = _native()
    if tool == 'zenity':
        command = ['zenity', '--file-selection', '--multiple', '--separator=|', '--title=' + title]
        command += ['--file-filter={0} | {1}'.format(name, ' '.join(patterns)) for name, patterns in _patterns(filetypes)]
        text = _run(command)
        return [path for path in text.split('|') if path] if text else []
    if tool == 'kdialog':
        filters = '\n'.join('{0} ({1})'.format(name, ' '.join(patterns)) for name, patterns in _patterns(filetypes))
        text = _run(['kdialog', '--title', title, '--multiple', '--separate-output', '--getopenfilename',
                     str(Path.home()), filters])
        return [path for path in text.split('\n') if path]
    from tkinter import filedialog
    return list(filedialog.askopenfilenames(parent=parent, title=title, filetypes=filetypes or []))


def open_file(parent, title, filetypes=None):
    """One file. Returns the path ('' when cancelled)."""
    paths = open_files(parent, title, filetypes) if _native() else None
    if paths is not None:
        return paths[0] if paths else ''
    from tkinter import filedialog
    return filedialog.askopenfilename(parent=parent, title=title, filetypes=filetypes or [])


def open_folder(parent, title, initialdir=None):
    """A folder. Returns the path ('' when cancelled)."""
    start = initialdir or os.path.expanduser('~')
    tool = _native()
    if tool == 'zenity':
        return _run(['zenity', '--file-selection', '--directory', '--title=' + title])
    if tool == 'kdialog':
        return _run(['kdialog', '--title', title, '--getexistingdirectory', start])
    from tkinter import filedialog
    return filedialog.askdirectory(parent=parent, title=title, initialdir=start)
