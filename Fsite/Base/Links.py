"""
FCP API in Python created by James Axl 2018 (cleaned-up version).

For FCP documentation, see https://wiki.freenetproject.org/FCPv2

Links between the files of a site.

Files that do not fit in the manifest are uploaded on their own and get a CHK.
Every link to such a file in html / css must then be replaced by that CHK.
"""

import re
from dataclasses import dataclass
from graphlib import CycleError, TopologicalSorter
from pathlib import Path
from typing import List, Optional
from urllib.parse import quote

# files that can contain links to other files
LINKING_TYPES = ('text/html', 'application/xhtml+xml', 'text/css')


class SiteError(Exception):
    pass


@dataclass
class SiteFile:
    name: str
    size: int
    path: str
    metadata_content_type: str
    chk: Optional[str] = None
    uploaded: bool = False

    @property
    def is_linking(self):
        return self.metadata_content_type in LINKING_TYPES


def _patterns(name):
    alternatives = '|'.join(sorted({re.escape(name), re.escape(quote(name))}, key=len, reverse=True))
    attribute = re.compile(r'(\b(?:href|src|poster|data)\s*=\s*)(["\'])(?:\./)?(' + alternatives + r')\2',
                           re.IGNORECASE)
    css_url = re.compile(r'(\burl\(\s*)(["\']?)(?:\./)?(' + alternatives + r')\2(\s*\))', re.IGNORECASE)
    return attribute, css_url


def _read(path):
    # surrogateescape: files that are not valid utf-8 survive the round trip unchanged
    return Path(path).read_bytes().decode('utf-8', 'surrogateescape')


def count_references(path, name):
    """How many links to `name` does the file at `path` contain."""
    attribute, css_url = _patterns(name)
    text = _read(path)
    return len(attribute.findall(text)) + len(css_url.findall(text))


def rewrite_links(path, name, uri):
    """Replace every link to `name` in the file at `path` by `uri`. Returns the number of links changed."""
    attribute, css_url = _patterns(name)
    text = _read(path)

    text, count_a = attribute.subn(lambda m: m.group(1) + m.group(2) + uri + m.group(2), text)
    text, count_b = css_url.subn(lambda m: m.group(1) + m.group(2) + uri + m.group(2) + m.group(4), text)

    if count_a + count_b:
        Path(path).write_bytes(text.encode('utf-8', 'surrogateescape'))
    return count_a + count_b


def order_for_chk(files: List[SiteFile]) -> List[SiteFile]:
    """Order in which the CHKs must be generated.

    Plain files (images, ...) first, then html / css files so that a page is only hashed
    after every link inside it points to its final CHK. Two pages that link to each other
    cannot be solved (a hash cannot contain itself) and raise SiteError.
    """
    plain = sorted((f for f in files if not f.is_linking), key=lambda f: f.size, reverse=True)
    linking = sorted((f for f in files if f.is_linking), key=lambda f: f.size, reverse=True)

    graph = {f.name: {g.name for g in linking if g is not f and count_references(f.path, g.name)}
             for f in linking}
    try:
        order = list(TopologicalSorter(graph).static_order())
    except CycleError as error:
        raise SiteError('pages link to each other, keep them in the manifest or remove the cycle: {0}'
                        .format(', '.join(error.args[1]))) from None

    by_name = {f.name: f for f in linking}
    return plain + [by_name[name] for name in order]
