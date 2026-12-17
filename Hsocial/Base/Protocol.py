"""
FCP API in Python created by James Axl 2018 (cleaned-up version).

For FCP documentation, see https://wiki.freenetproject.org/FCPv2

The wire format of Hyphae Social. Nothing in this file talks to the node.

How it works
------------
Everybody has ONE SSK key pair. Under it two kinds of documents are inserted:

    <private>/posts-N      post number N   (N = 0, 1, 2, ...  no gaps)
    <private>/profile-R    revision R of the profile (name and a few lines about you)

Everybody who has the PUBLIC half can read them:  <public>/posts-N , <public>/profile-R .
Nobody else can write under your key, so a reply is simply a post of your own.

To follow somebody you need his *profile link*: one line of text with his name and his public
address. It holds no secret, so you may publish it anywhere. (Posts are public.)

A post is a small JSON document (at most MAX_WIRE_SIZE bytes: an SSK holds about 1 KiB):

    {"f":"fsocial-1","n":3,"d":"2026-12-17T10:00:00+00:00","t":"text","r":{"u":"SSK@.../name-2","t":"a title"}}

"r" is optional: a title (Hyphae Tube, Hyphae Movie, a freesite) that the post shares.
Every text that comes from the network is cleaned (control characters and text-direction tricks
are removed) before it is stored or shown, and it is shown as plain text only.
"""

import base64
import json
import re
import unicodedata
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

LINK_PREFIX = 'fsocial1:'
FORMAT = 'fsocial-1'
MAX_WIRE_SIZE = 1000            # bytes of one inserted document
MAX_NAME_CHARS = 40
MAX_BIO_CHARS = 280
MAX_TITLE_CHARS = 100
MAX_REF_CHARS = 250
CLOCK_TOLERANCE = timedelta(minutes=10)

POSTS_NAME = 'posts'
PROFILE_NAME = 'profile'

PUBLIC_SSK = re.compile(r'^SSK@[A-Za-z0-9~\-]+,[A-Za-z0-9~\-]+,[A-Za-z0-9~\-]+$')
PRIVATE_EXTRA = 'AQECAAE'      # the last part of the key of an SSK that you can WRITE to
REF_RE = re.compile(r'^(?:SSK|CHK|USK)@\S+$')
BIDI = {chr(code) for code in list(range(0x202A, 0x202F)) + list(range(0x2066, 0x206A))}


class SocialError(Exception):
    pass


class ConnectionLost(SocialError):
    """The connection to the node is gone (the reactor stopped)."""


def now_utc():
    return datetime.now(timezone.utc).replace(microsecond=0)


def to_utc_iso(moment):
    """datetime (aware, or naive = local time) or ISO text -> 'YYYY-MM-DDTHH:MM:SS+00:00'."""
    if isinstance(moment, str):
        moment = datetime.fromisoformat(moment)
    return moment.astimezone(timezone.utc).replace(microsecond=0).isoformat()


def clean_text(text, multiline=True):
    """Remove control characters and text-direction tricks. Line breaks are kept (or become spaces)."""
    out = []
    for char in str(text):
        if char in BIDI:
            continue
        if char in '\n\r':
            out.append('\n' if multiline else ' ')
        elif char == '\t':
            out.append(' ')
        elif unicodedata.category(char) in ('Cc', 'Cs', 'Co', 'Cn'):
            continue
        else:
            out.append(char)
    return re.sub(r'\n{3,}', '\n\n', ''.join(out)).strip()


def check_ref(uri, title):
    """The title that a post shares: returns the cleaned (uri, title). Both empty = nothing shared."""
    uri = ''.join(str(uri).split())
    title = clean_text(title, multiline=False)
    if not uri and not title:
        return '', ''
    if not REF_RE.match(uri) or len(uri) > MAX_REF_CHARS:
        raise SocialError('the shared link must be a Hyphanet key (SSK@..., CHK@... or USK@...), at most {0} characters'.format(
            MAX_REF_CHARS))
    if '@' in uri and uri.split('/')[0].count(',') >= 2 and uri.split('/')[0].endswith(PRIVATE_EXTRA):
        raise SocialError('this looks like a PRIVATE key: never share it')
    if not title:
        raise SocialError('give the shared title a name')
    if len(title) > MAX_TITLE_CHARS:
        raise SocialError('the name of the shared title is too long (at most {0} characters)'.format(MAX_TITLE_CHARS))
    return uri, title


# ---- addresses -------------------------------------------------------------
def normalise_base(uri):
    """'SSK@a,b,AQACAAE/anything' -> 'SSK@a,b,AQACAAE'. Raises SocialError for anything else,
    and for a private key."""
    base = str(uri).strip().split('/')[0]
    if not PUBLIC_SSK.match(base):
        raise SocialError('this is not the public address of a profile')
    if base.endswith(',' + PRIVATE_EXTRA):
        raise SocialError('this is a PRIVATE key: never share it, and it cannot be followed')
    return base


def post_uri(base, number):
    return '{0}/{1}-{2}'.format(base, POSTS_NAME, int(number))


def profile_uri(base, revision):
    return '{0}/{1}-{2}'.format(base, PROFILE_NAME, int(revision))


# ---- profile link ------------------------------------------------------------
@dataclass(frozen=True)
class ProfileLink:
    name: str
    uri: str                    # SSK@a,b,AQACAAE  (public, no document name)

    def encode(self):
        raw = json.dumps({'v': 1, 'name': self.name, 'uri': self.uri}, ensure_ascii=False, separators=(',', ':'))
        return LINK_PREFIX + base64.urlsafe_b64encode(raw.encode('utf-8')).decode().rstrip('=')

    @classmethod
    def decode(cls, text):
        text = ''.join(str(text).split())                  # pasted links may be wrapped
        if not text.startswith(LINK_PREFIX):
            raise SocialError('this is not a Hyphae Social profile link (it starts with "{0}")'.format(LINK_PREFIX))
        body = text[len(LINK_PREFIX):]
        try:
            data = json.loads(base64.urlsafe_b64decode(body + '=' * (-len(body) % 4)).decode('utf-8'))
        except (ValueError, UnicodeDecodeError):
            raise SocialError('the link is damaged') from None
        if not isinstance(data, dict) or data.get('v') != 1:
            raise SocialError('unknown link version')
        name = clean_text(data.get('name', ''), multiline=False)[:MAX_NAME_CHARS]
        if not name:
            raise SocialError('the link has no name')
        return cls(name, normalise_base(data.get('uri', '')))


# ---- documents ---------------------------------------------------------------
def _pack(data):
    raw = json.dumps(data, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    if len(raw) > MAX_WIRE_SIZE:
        raise SocialError('too long: {0} bytes, the limit is {1}'.format(len(raw), MAX_WIRE_SIZE))
    return raw


def _unpack(raw):
    try:
        data = json.loads(bytes(raw).decode('utf-8'))
    except (ValueError, UnicodeDecodeError):
        raise SocialError('not a Hyphae Social document') from None
    if not isinstance(data, dict) or data.get('f') != FORMAT:
        raise SocialError('not a Hyphae Social document')
    return data


def _check_date(value):
    try:
        return to_utc_iso(str(value))
    except ValueError:
        raise SocialError('bad date') from None


@dataclass(frozen=True)
class Post:
    seq: int
    date: str                   # made by Python, UTC
    text: str
    ref_uri: str = ''
    ref_title: str = ''

    def pack(self):
        data = {'f': FORMAT, 'n': self.seq, 'd': self.date, 't': self.text}
        if self.ref_uri:
            data['r'] = {'u': self.ref_uri, 't': self.ref_title}
        return _pack(data)

    @classmethod
    def unpack(cls, raw, seq):
        data = _unpack(raw)
        if data.get('n') != seq:
            raise SocialError('wrong number')
        text = data.get('t')
        if not isinstance(text, str):
            raise SocialError('no text')
        text = clean_text(text)
        ref_uri = ref_title = ''
        if 'r' in data:
            ref = data['r']
            if not isinstance(ref, dict):
                raise SocialError('bad shared title')
            try:
                ref_uri, ref_title = check_ref(ref.get('u', ''), ref.get('t', ''))
            except SocialError:
                ref_uri = ref_title = ''                   # a bad shared title is dropped, the text stays
        if not text and not ref_uri:
            raise SocialError('empty post')
        return cls(seq, _check_date(data.get('d')), text, ref_uri, ref_title)


@dataclass(frozen=True)
class Profile:
    name: str
    bio: str
    date: str

    def pack(self):
        return _pack({'f': FORMAT, 'k': 'profile', 'name': self.name, 'bio': self.bio, 'd': self.date})

    @classmethod
    def unpack(cls, raw):
        data = _unpack(raw)
        if data.get('k') != 'profile':
            raise SocialError('not a profile')
        name = clean_text(data.get('name', ''), multiline=False)[:MAX_NAME_CHARS]
        if not name:
            raise SocialError('the profile has no name')
        return cls(name, clean_text(data.get('bio', ''))[:MAX_BIO_CHARS], _check_date(data.get('d')))


def bytes_left(text, ref_uri='', ref_title=''):
    """How many bytes of the post are still free (negative: too long). Counts what is really sent."""
    probe = {'f': FORMAT, 'n': 99999, 'd': '2026-12-17T00:00:00+00:00', 't': text}
    if ref_uri:
        probe['r'] = {'u': ref_uri, 't': ref_title}
    return MAX_WIRE_SIZE - len(json.dumps(probe, ensure_ascii=False, separators=(',', ':')).encode('utf-8'))
