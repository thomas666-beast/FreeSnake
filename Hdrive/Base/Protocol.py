"""
FCP API in Python created by James Axl 2018 (cleaned-up version).

For FCP documentation, see https://wiki.freenetproject.org/FCPv2

The formats of Hyphae Drive. Nothing in this file talks to the node.

What is stored where
--------------------
* A file is inserted as a CHK (the address is made from the content). The node encrypts it, and the key
  is part of the address: whoever has the link can read the file, nobody else can.
* A share code ("hdrive1:...") is a list of files (path, link, size). Pasted into another Hyphae Drive it
  makes a folder with those files. Small lists travel as text; a big list is inserted once as a CHK and
  the code is the link of it.
* The backup of your list of files is encrypted with your passphrase (scrypt + AES-GCM) and inserted as
  a CHK; a small document under your SSK key points to the newest one. The "restore code"
  ("hdrive-key1:...") holds that key. KEEP IT SECRET: with it and your passphrase everybody can read
  your list, and write new backups.
"""

import base64
import json
import os
import re
import unicodedata
import zlib
from datetime import datetime, timezone

SHARE_PREFIX = 'hdrive1:'
KEY_PREFIX = 'hdrive-key1:'
INDEX_NAME = 'index'                    # <private>/index-N   the pointers to the backups
INDEX_FORMAT = 'hdrive-index-1'
MAX_POINTER_SIZE = 1000                 # bytes of the small document under the SSK
MAX_BLOB_BYTES = 1024 * 1024            # the biggest backup or published share (after compression and encryption)
MAX_INLINE_SHARE_CHARS = 30000          # a longer share code is published as a CHK
MAX_SHARE_ITEMS = 20000
MAX_NAME_CHARS = 120
MAX_DEPTH = 12

BIDI = {chr(code) for code in list(range(0x202A, 0x202F)) + list(range(0x2066, 0x206A))}
CHK_RE = re.compile(r'^CHK@[A-Za-z0-9~\-]+,[A-Za-z0-9~\-]+,[A-Za-z0-9~\-]+$')
SSK_RE = re.compile(r'^SSK@[A-Za-z0-9~\-]+,[A-Za-z0-9~\-]+,[A-Za-z0-9~\-]+$')
PRIVATE_EXTRA = 'AQECAAE'               # the end of the key of an SSK that you can WRITE to
HEALTH_TEXT = {'unknown': 'not checked', 'fresh': 'just inserted', 'ok': 'found (all of it)',
               'likely': 'start found', 'missing': 'NOT FOUND'}


class DriveError(Exception):
    pass


class ConnectionLost(DriveError):
    """The connection to the node is gone (the reactor stopped)."""


def now_utc():
    return datetime.now(timezone.utc).replace(microsecond=0)


def now_iso():
    return now_utc().isoformat()


# ---- names ---------------------------------------------------------------------------------------------
def clean_name(name, fallback='unnamed'):
    """A name that is safe as a file or folder name: no path separators, no control characters."""
    out = []
    for char in unicodedata.normalize('NFC', str(name)):
        if char in BIDI:
            continue
        if char in '/\\':
            out.append('_')
        elif unicodedata.category(char) in ('Cc', 'Cs', 'Co', 'Cn'):
            continue
        else:
            out.append(char)
    text = ''.join(out).strip().strip('.').strip()
    return text[:MAX_NAME_CHARS].strip() or fallback


def clean_path(path):
    """'a/b\\c/../d' -> ['a', 'b', 'c', 'd']  (every part cleaned; '' '.' '..' dropped; at most MAX_DEPTH)."""
    parts = []
    for part in re.split(r'[\\/]+', str(path)):
        if part.strip() in ('', '.', '..'):
            continue
        parts.append(clean_name(part))
    return parts[:MAX_DEPTH]


def unique_name(name, taken):
    """'a.txt' -> 'a (2).txt' when 'a.txt' is taken (comparison ignores case)."""
    lowered = {item.casefold() for item in taken}
    if name.casefold() not in lowered:
        return name
    stem, dot, extension = name.rpartition('.')
    if not dot or not stem:
        stem, extension = name, ''
    else:
        extension = '.' + extension
    number = 2
    while True:
        candidate = '{0} ({1}){2}'.format(stem, number, extension)
        if candidate.casefold() not in lowered:
            return candidate
        number += 1


def human_size(number):
    size = float(number)
    for unit in ('B', 'KB', 'MB', 'GB', 'TB'):
        if size < 1000 or unit == 'TB':
            return '{0:.0f} {1}'.format(size, unit) if unit == 'B' else '{0:.1f} {1}'.format(size, unit)
        size /= 1000


# ---- links ---------------------------------------------------------------------------------------------
def chk_base(uri):
    """'CHK@a,b,c/name' -> 'CHK@a,b,c'. Raises DriveError when it is not a CHK."""
    base = ''.join(str(uri).split()).split('/')[0]
    if not CHK_RE.match(base):
        raise DriveError('this is not a link of a file (CHK@...)')
    return base


def file_link(uri, name):
    """The link that you give to people: CHK@.../name (the name is only a hint for the browser)."""
    from urllib.parse import quote
    return '{0}/{1}'.format(chk_base(uri), quote(clean_name(name), safe=''))


def ssk_base(uri):
    base = ''.join(str(uri).split()).split('/')[0]
    if not SSK_RE.match(base):
        raise DriveError('this is not the address of a key (SSK@...)')
    return base


def is_private_ssk(base):
    return base.endswith(',' + PRIVATE_EXTRA)


def index_uri(base, number):
    return '{0}/{1}-{2}'.format(base, INDEX_NAME, int(number))


# ---- share codes ---------------------------------------------------------------------------------------
def _b64(raw):
    return base64.urlsafe_b64encode(raw).decode().rstrip('=')


def _unb64(text):
    return base64.urlsafe_b64decode(text + '=' * (-len(text) % 4))


def pack_share(name, items):
    """items = [(path 'a/b/file.ext', uri, size)] -> 'hdrive1:...' (the whole code, for people to paste)."""
    if not items:
        raise DriveError('nothing to share')
    if len(items) > MAX_SHARE_ITEMS:
        raise DriveError('too many files in one share ({0}, at most {1})'.format(len(items), MAX_SHARE_ITEMS))
    data = {'v': 1, 'name': clean_name(name, 'Share'), 'date': now_iso(),
            'items': [{'p': '/'.join(clean_path(path)), 'u': chk_base(uri), 's': max(int(size), 0)} for path, uri, size in items]}
    raw = zlib.compress(json.dumps(data, ensure_ascii=False, separators=(',', ':')).encode('utf-8'), 9)
    return SHARE_PREFIX + _b64(raw)


def share_blob(code):
    """The compressed bytes of a share code (what is inserted when a big share is published)."""
    code = ''.join(str(code).split())
    if not code.startswith(SHARE_PREFIX):
        raise DriveError('this is not a Hyphae Drive share code (it starts with "{0}")'.format(SHARE_PREFIX))
    return _unb64(code[len(SHARE_PREFIX):])


def is_share_text(text):
    text = ''.join(str(text).split())
    return text.startswith(SHARE_PREFIX)


def unpack_share_bytes(raw):
    """The compressed bytes -> (name, [(clean path parts, base uri, size)]). Everything is checked and cleaned."""
    try:
        decoder = zlib.decompressobj()
        text = decoder.decompress(bytes(raw), 8 * MAX_BLOB_BYTES)
        if decoder.unconsumed_tail:
            raise DriveError('the share is too big')
        data = json.loads(text.decode('utf-8'))
    except (zlib.error, ValueError, UnicodeDecodeError):
        raise DriveError('the share code is damaged') from None
    if not isinstance(data, dict) or data.get('v') != 1 or not isinstance(data.get('items'), list):
        raise DriveError('unknown share version')
    items = []
    for entry in data['items'][:MAX_SHARE_ITEMS]:
        try:
            parts = clean_path(entry['p'])
            uri = chk_base(entry['u'])
            size = max(int(entry.get('s', 0)), 0)
        except (KeyError, TypeError, ValueError, DriveError):
            continue                                        # one bad entry does not spoil the others
        if parts:
            items.append((parts, uri, size))
    if not items:
        raise DriveError('the share has no usable files')
    return clean_name(data.get('name', 'Share'), 'Share'), items


def unpack_share(code):
    return unpack_share_bytes(share_blob(code))


# ---- restore code --------------------------------------------------------------------------------------
def pack_key(pub, prv, number):
    raw = json.dumps({'v': 1, 'pub': ssk_base(pub), 'prv': ssk_base(prv), 'n': int(number)}, separators=(',', ':'))
    return KEY_PREFIX + _b64(raw.encode())


def unpack_key(code):
    code = ''.join(str(code).split())
    if not code.startswith(KEY_PREFIX):
        raise DriveError('this is not a restore code (it starts with "{0}")'.format(KEY_PREFIX))
    try:
        data = json.loads(_unb64(code[len(KEY_PREFIX):]).decode('utf-8'))
        pub, prv, number = ssk_base(data['pub']), ssk_base(data['prv']), max(int(data.get('n', 0)), 0)
    except (ValueError, KeyError, TypeError, UnicodeDecodeError):
        raise DriveError('the restore code is damaged') from None
    if not is_private_ssk(prv) or is_private_ssk(pub):
        raise DriveError('the restore code does not hold a pair of keys')
    return pub, prv, number


# ---- encrypted index -------------------------------------------------------------------------------------
MAGIC = b'HDRV1'


def _cipher(passphrase, salt):
    try:
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        from cryptography.hazmat.primitives.kdf.scrypt import Scrypt
    except ModuleNotFoundError:
        raise DriveError('the "cryptography" package is needed for backups (pip install cryptography)') from None
    key = Scrypt(salt=salt, length=32, n=2 ** 15, r=8, p=1).derive(passphrase.encode('utf-8'))
    return AESGCM(key)


def encrypt_index(passphrase, data):
    """data (dict) -> bytes: compressed, then encrypted with a key made from the passphrase."""
    if len(passphrase) < 8:
        raise DriveError('the passphrase must have at least 8 characters')
    raw = zlib.compress(json.dumps(data, ensure_ascii=False, separators=(',', ':')).encode('utf-8'), 9)
    salt, nonce = os.urandom(16), os.urandom(12)
    blob = MAGIC + salt + nonce + _cipher(passphrase, salt).encrypt(nonce, raw, MAGIC)
    if len(blob) > MAX_BLOB_BYTES:
        raise DriveError('the list of files is too big for one backup ({0} bytes, at most {1})'.format(len(blob), MAX_BLOB_BYTES))
    return blob


def decrypt_index(passphrase, blob):
    blob = bytes(blob)
    if not blob.startswith(MAGIC) or len(blob) < len(MAGIC) + 16 + 12 + 16:
        raise DriveError('this is not a backup of Hyphae Drive')
    salt, nonce, body = blob[5:21], blob[21:33], blob[33:]
    try:
        raw = _cipher(passphrase, salt).decrypt(nonce, body, MAGIC)
        decoder = zlib.decompressobj()
        text = decoder.decompress(raw, 16 * MAX_BLOB_BYTES)
        if decoder.unconsumed_tail:
            raise DriveError('the backup is too big')
        data = json.loads(text.decode('utf-8'))
    except DriveError:
        raise
    except Exception:
        raise DriveError('wrong passphrase, or the backup is damaged') from None
    if not isinstance(data, dict) or data.get('v') != 1:
        raise DriveError('unknown backup version')
    return data


def pack_pointer(chk, number):
    raw = json.dumps({'f': INDEX_FORMAT, 'n': int(number), 'u': chk_base(chk), 'd': now_iso()}, separators=(',', ':')).encode()
    if len(raw) > MAX_POINTER_SIZE:
        raise DriveError('pointer too big')
    return raw


def unpack_pointer(raw):
    try:
        data = json.loads(bytes(raw).decode('utf-8'))
        if data.get('f') != INDEX_FORMAT:
            raise ValueError
        return chk_base(data['u']), int(data['n'])
    except (ValueError, KeyError, TypeError, DriveError, UnicodeDecodeError):
        raise DriveError('not a pointer to a backup') from None
