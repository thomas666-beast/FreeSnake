"""
The start of the packed program (PyInstaller, see tools/package.py). It is the same as  python -m Hyphae:

    Hyphae               the menu
    Hyphae --run chat    one app (this is how the menu starts the apps in the packed program)
"""

import os
import sys

if getattr(sys, 'frozen', False):
    bundle = getattr(sys, '_MEIPASS', os.path.dirname(sys.executable))
    # libmpv (mpv-2.dll on Windows, libmpv.dylib on macOS) may be put next to the program; let it be found
    os.environ['PATH'] = bundle + os.pathsep + os.environ.get('PATH', '')
    if hasattr(os, 'add_dll_directory'):
        os.add_dll_directory(bundle)

from Hyphae.__main__ import main  # noqa: E402

if __name__ == '__main__':
    sys.exit(main())
