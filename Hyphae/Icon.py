"""
The logo of the menu and of the windows.

Put the picture at  Hyphae/assets/hyphae-logo.png  (a PNG; Tk reads it without any extra package).
When the file is not there, nothing breaks: the windows simply have no logo.
"""

import tkinter as tk
from pathlib import Path

ASSETS = Path(__file__).resolve().parent / 'assets'
LOGO = ASSETS / 'hyphae-logo.png'


def load(size, path=LOGO):
    """The logo as a Tk image of about `size` pixels (Tk can only shrink by whole numbers). None when the
    file is missing or is not a picture that Tk can read."""
    try:
        image = tk.PhotoImage(file=str(path))
        factor = max(round(max(image.width(), image.height()) / size), 1)
        return image.subsample(factor) if factor > 1 else image
    except (tk.TclError, OSError):
        return None


def apply_icon(root, size=128):
    """Use the logo as the icon of the window (and of the windows opened from it). Returns the image or None.
    Any app can call it once after creating its root window:  Hyphae.Icon.apply_icon(root)"""
    image = load(size)
    if image is None:
        return None
    try:
        root.iconphoto(True, image)
    except tk.TclError:
        return None
    root.hyphae_icon = image                    # Tk forgets an image that Python no longer holds
    return image
