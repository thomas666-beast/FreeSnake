"""
FCP API in Python created by James Axl 2018 (cleaned-up version).

For FCP documentation, see https://wiki.freenetproject.org/FCPv2

fproxy URLs that play. Nothing in this file needs Tkinter.

fproxy does not hand a video to a player straight away. For a file type it does not trust
it answers with a page, and the link on that page carries a `force=` token that fproxy
makes itself (it is tied to the key and to the time, so it cannot be calculated here):

    http://127.0.0.1:8888/freenet:CHK@.../name.mp4?type=video/mp4&max-size=SIZE&force=<64 hex>

resolve_playable_url() asks fproxy for the plain URL (type and max-size), waits until fproxy
offers the video, reads the token from the answer and returns the URL that plays.
"""

import re
import time
import urllib.error
import urllib.request

FORCE_RE = re.compile(r'[?&;]force=([0-9a-f]{64})')
PAGE_LIMIT = 512 * 1024             # bytes of an html answer that are read


class ResolveError(Exception):
    pass


def resolve_playable_url(url, timeout=300, interval=2.0, cancel=None, on_wait=None, request_timeout=30):
    """Return the URL that plays (with force=... when fproxy asks for it).

    timeout  seconds to wait until fproxy offers the video (it first has to find it in Freenet)
    cancel   threading.Event; set it to stop waiting
    on_wait  called with the seconds waited so far, once per try
    Raises ResolveError.
    """
    started = time.monotonic()
    last = 'no answer yet'
    while True:
        if cancel is not None and cancel.is_set():
            raise ResolveError('cancelled')
        try:
            kind, body = _ask(url, request_timeout)
        except urllib.error.URLError as error:
            raise ResolveError('fproxy does not answer ({0}). Is the node running and fproxy on the '
                               'address in Settings?'.format(getattr(error, 'reason', error))) from None
        except OSError as error:
            raise ResolveError('fproxy does not answer ({0})'.format(error)) from None

        if kind == 'media':
            return url                                       # fproxy serves the video directly
        match = FORCE_RE.search(body)
        if match:
            return '{0}&force={1}'.format(url, match.group(1))
        last = kind

        waited = time.monotonic() - started
        if on_wait:
            on_wait(waited)
        if waited >= timeout:
            raise ResolveError('fproxy did not offer the video within {0} seconds (last answer: {1}). '
                               'Is the video available in Freenet?'.format(int(timeout), last))
        if cancel is not None:
            if cancel.wait(interval):
                raise ResolveError('cancelled')
        else:
            time.sleep(interval)


def _ask(url, timeout):
    """('media', '') when fproxy serves data, else ('page <status>', html text).
    A media answer is not read: the connection is closed after the headers."""
    request = urllib.request.Request(url, headers={'Accept': 'text/html,*/*;q=0.5'})
    try:
        response = urllib.request.urlopen(request, timeout=timeout)
    except urllib.error.HTTPError as error:                  # fproxy answers pages with 4xx / 5xx too
        return 'page {0}'.format(error.code), error.read(PAGE_LIMIT).decode('utf-8', 'replace')
    with response:
        if response.headers.get_content_type() != 'text/html':
            return 'media', ''
        return 'page {0}'.format(response.status), response.read(PAGE_LIMIT).decode('utf-8', 'replace')
