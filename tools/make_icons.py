"""
Draw the icons of the apps:  python tools/make_icons.py   (needs Pillow: pip install pillow)

Writes, for every app (hyphae = the menu, radio, site, tube, movie, chat, social, drive):

    Hyphae/assets/icons/<app>/<size>.png    16 24 32 48 64 128 256 512  (the windows, Linux and BSD menus)
    Hyphae/assets/icons/<app>.ico           Windows
    Hyphae/assets/icons/<app>.icns          macOS

The icons are kept in the repository, so nobody needs Pillow to build or run Hyphae. Run this again
only after changing a drawing below. The icon of the menu is made from Hyphae/assets/hyphae-logo.png.
"""

import math
import sys
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / 'Hyphae' / 'assets'
OUT = ASSETS / 'icons'
SIZES = (16, 24, 32, 48, 64, 128, 256, 512)
W = 1024                                    # every icon is drawn at 1024 px and made smaller

BG_TOP = (16, 33, 52)
BG_BOTTOM = (8, 18, 30)
DOT = (247, 178, 56)                        # the yellow-orange tips of the hyphae in the logo
STEM = (46, 160, 105)                       # the green of the snake in the logo


def background():
    image = Image.new('RGBA', (W, W), (0, 0, 0, 0))
    gradient = Image.new('RGBA', (W, W))
    pixels = gradient.load()
    for y in range(W):
        t = y / (W - 1)
        color = tuple(round(a + (b - a) * t) for a, b in zip(BG_TOP, BG_BOTTOM)) + (255,)
        for x in range(W):
            pixels[x, y] = color
    mask = Image.new('L', (W, W), 0)
    ImageDraw.Draw(mask).rounded_rectangle((24, 24, W - 24, W - 24), radius=210, fill=255)
    image.paste(gradient, (0, 0), mask)
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((24, 24, W - 24, W - 24), radius=210, outline=(255, 255, 255, 34), width=10)
    return image


def hyphae(draw, color):
    """The thin branches with a dot at each tip, in the corners, like the logo."""
    branches = (((150, 880), (250, 760), (330, 800)), ((150, 880), (215, 735), (185, 640)),
                ((874, 150), (774, 262), (700, 222)), ((874, 150), (810, 290), (842, 382)))
    for points in branches:
        draw.line(points, fill=color + (150,), width=16, joint='curve')
        x, y = points[-1]
        draw.ellipse((x - 22, y - 22, x + 22, y + 22), fill=DOT + (255,))


def radio(draw, c):
    cx, cy = 512, 560
    draw.ellipse((cx - 70, cy - 70, cx + 70, cy + 70), fill=c)
    for radius in (180, 290):
        box = (cx - radius, cy - radius, cx + radius, cy + radius)
        draw.arc(box, 205, 335, fill=c, width=56)
    draw.line(((cx, cy + 60), (cx, cy + 250)), fill=c, width=56)
    draw.line(((cx - 120, cy + 250), (cx + 120, cy + 250)), fill=c, width=56)


def site(draw, c):
    cx, cy, r = 512, 512, 290
    draw.ellipse((cx - r, cy - r, cx + r, cy + r), outline=c, width=50)
    draw.ellipse((cx - 120, cy - r, cx + 120, cy + r), outline=c, width=40)
    draw.line(((cx, cy - r), (cx, cy + r)), fill=c, width=40)
    draw.line(((cx - r, cy), (cx + r, cy)), fill=c, width=40)
    for dy in (-150, 150):
        half = math.sqrt(r * r - dy * dy)
        draw.line(((cx - half + 20, cy + dy), (cx + half - 20, cy + dy)), fill=c, width=34)


def tube(draw, c):
    draw.rounded_rectangle((212, 300, 812, 724), radius=110, fill=c)
    draw.polygon(((452, 400), (452, 624), (636, 512)), fill=BG_BOTTOM + (255,))


def movie(draw, c):
    draw.rounded_rectangle((232, 430, 792, 770), radius=40, fill=c)
    draw.polygon(((222, 300), (770, 220), (790, 340), (242, 420)), fill=c)
    dark = BG_BOTTOM + (255,)
    for i in range(4):
        x = 300 + i * 125
        draw.polygon(((x, 300 - i * 18), (x + 60, 292 - i * 18), (x + 20, 410 - i * 18), (x - 40, 418 - i * 18)),
                     fill=dark)
    draw.rectangle((232, 500, 792, 524), fill=dark)


def chat(draw, c):
    draw.rounded_rectangle((200, 250, 824, 690), radius=150, fill=c)
    draw.polygon(((320, 640), (300, 830), (480, 680)), fill=c)
    dark = BG_BOTTOM + (255,)
    for x in (372, 512, 652):
        draw.ellipse((x - 44, 426, x + 44, 514), fill=dark)


def social(draw, c):
    nodes = ((512, 330), (300, 640), (724, 640))
    for a in range(3):
        for b in range(a + 1, 3):
            draw.line((nodes[a], nodes[b]), fill=c, width=40)
    for x, y in nodes:
        draw.ellipse((x - 105, y - 105, x + 105, y + 105), fill=c)
        draw.ellipse((x - 40, y - 62, x + 40, y + 18), fill=BG_BOTTOM + (255,))
        draw.pieslice((x - 70, y + 10, x + 70, y + 130), 180, 360, fill=BG_BOTTOM + (255,))


def drive(draw, c):
    for box in ((240, 430, 520, 710), (420, 330, 760, 670), (600, 470, 830, 700)):
        draw.ellipse(box, fill=c)
    draw.rounded_rectangle((300, 560, 790, 710), radius=70, fill=c)
    dark = BG_BOTTOM + (255,)
    draw.polygon(((512, 410), (622, 540), (556, 540), (556, 650), (468, 650), (468, 540), (402, 540)), fill=dark)


APPS = {
    'radio': (radio, (247, 165, 36)),
    'site': (site, (45, 196, 182)),
    'tube': (tube, (239, 68, 68)),
    'movie': (movie, (168, 85, 247)),
    'chat': (chat, (52, 199, 107)),
    'social': (social, (59, 130, 246)),
    'drive': (drive, (56, 189, 248)),
}


def draw_app(key):
    function, color = APPS[key]
    image = background()
    draw = ImageDraw.Draw(image)
    hyphae(draw, STEM)
    function(draw, color + (255,))
    return image


def draw_menu():
    logo = Image.open(ASSETS / 'hyphae-logo.png').convert('RGBA')
    return logo.resize((W, W), Image.LANCZOS)


def save(key, image):
    folder = OUT / key
    folder.mkdir(parents=True, exist_ok=True)
    for size in SIZES:
        image.resize((size, size), Image.LANCZOS).save(folder / '{0}.png'.format(size), optimize=True)
    image.save(OUT / '{0}.ico'.format(key), sizes=[(s, s) for s in (16, 24, 32, 48, 64, 128, 256)])
    image.resize((512, 512), Image.LANCZOS).save(OUT / '{0}.icns'.format(key))


def main():
    save('hyphae', draw_menu())
    for key in APPS:
        save(key, draw_app(key))
    print('icons written to {0}'.format(OUT.relative_to(ROOT)))
    return 0


if __name__ == '__main__':
    sys.exit(main())
