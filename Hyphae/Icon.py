"""
The logo of the menu, and the icon of every app.

    Hyphae/assets/hyphae-logo.png              the logo (the menu's header)
    Hyphae/assets/icons/<app>/<size>.png       the icons (made by tools/make_icons.py), app = hyphae (the
                                               menu), radio, site, tube, movie, chat, social, drive

Tk reads PNG without any extra package. When a file is not there, nothing breaks: the window simply has
no icon.

    from Hyphae import Icon
    Icon.apply_icon(root, 'chat')              once, after creating the root window
"""

import tkinter as tk
from pathlib import Path

ASSETS = Path(__file__).resolve().parent / 'assets'
LOGO = ASSETS / 'hyphae-logo.png'
ICONS = ASSETS / 'icons'
WINDOW_SIZES = (16, 32, 48, 64, 128, 256)


def icon_file(key, size):
    """The PNG of the icon of `key` closest to `size` pixels (a Path; it may not exist)."""
    folder = ICONS / key
    sizes = sorted(int(path.stem) for path in folder.glob('*.png') if path.stem.isdigit()) if folder.is_dir() else []
    if not sizes:
        return folder / '{0}.png'.format(size)
    best = min(sizes, key=lambda available: (abs(available - size), -available))
    return folder / '{0}.png'.format(best)


def load(size, path=LOGO):
    """A picture as a Tk image of about `size` pixels (Tk can only shrink by whole numbers). None when the
    file is missing or is not a picture that Tk can read."""
    try:
        image = tk.PhotoImage(file=str(path))
        factor = max(round(max(image.width(), image.height()) / size), 1)
        return image.subsample(factor) if factor > 1 else image
    except (tk.TclError, OSError):
        return None


def load_icon(key, size):
    """The icon of an app at about `size` pixels, or None."""
    return load(size, icon_file(key, size))


def apply_icon(root, key='hyphae'):
    """Use the icon of `key` for the window (and the windows opened from it). Returns the images or None."""
    images = [image for image in (load_icon(key, size) for size in WINDOW_SIZES) if image is not None]
    if not images:
        logo = load(128)
        images = [logo] if logo is not None else []
    if not images:
        return None
    try:
        root.iconphoto(True, *reversed(images))         # the biggest first: some window managers take the first
    except tk.TclError:
        return None
    root.hyphae_icons = images                          # Tk forgets an image that Python no longer holds
    return images
