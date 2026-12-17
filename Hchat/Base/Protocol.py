"""
FCP API in Python created by James Axl 2018 (cleaned-up version).

For FCP documentation, see https://wiki.freenetproject.org/FCPv2

The wire format of Hyphae Chat. Nothing in this file talks to the node.

How Alice writes to Bob
-----------------------
Every direction of a conversation is one *channel*: an SSK key pair that only the sender
holds the private half of, plus a secret key for AES-GCM.

    Alice -> Bob   channel made by Alice.   Bob needs its public URI and the secret key.
    Bob -> Alice   channel made by Bob.     Alice needs its public URI and the secret key.

Both pieces travel in a *card*, one line of text that the two people exchange once, over a
channel they trust (a Darknet friend, another encrypted chat, ...).

Message number n of a channel is inserted at     <private uri>-n   and fetched at   <public uri>-n.
Its content is the encrypted JSON of a WireMessage: the sequence number, the date made by Python
(UTC), the name of the sender and the text. One message is one small SSK insert.
"""

import base64
import json
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

CARD_PREFIX = 'freechat1:'
MAX_WIRE_SIZE = 1000            # bytes of one inserted message: an SSK holds about 1 KiB
MAX_TEXT_BYTES = 600            # bytes of text per message (JSON escapes and the encryption need room)
SPLIT_LIMIT_BYTES = 2400        # up to this size a text is sent as a few small messages
MAX_BLOB_BYTES = 1024 * 1024    # a bigger text (up to 1 MiB) is sent as one encrypted CHK; the message points to it
CLOCK_TOLERANCE = timedelta(minutes=10)

KEY_RE = re.compile(r'^[0-9a-f]{64}$')


class ChatError(Exception):
    pass


class ConnectionLost(ChatError):
    """The connection to the node is gone (the reactor stopped)."""


def now_utc():
    return datetime.now(timezone.utc).replace(microsecond=0)


def to_utc_iso(moment):
    """datetime (aware, or naive = local time) or ISO text -> 'YYYY-MM-DDTHH:MM:SS+00:00'."""
    if isinstance(moment, str):
        moment = datetime.fromisoformat(moment)
    return moment.astimezone(timezone.utc).replace(microsecond=0).isoformat()


# ---- cards ----------------------------------------------------------------
@dataclass(frozen=True)
class Card:
    name: str                   # who made the channel
    uri: str                    # SSK@<public>/chat   (message n is  <uri>-n)
    key: str                    # AES-256 key, 64 hex characters
    created: str                # ISO date

    def encode(self):
        raw = json.dumps({'v': 1, 'name': self.name, 'uri': self.uri, 'key': self.key,
                          'created': self.created}, ensure_ascii=False, separators=(',', ':'))
        return CARD_PREFIX + base64.urlsafe_b64encode(raw.encode('utf-8')).decode().rstrip('=')

    @classmethod
    def decode(cls, text):
        text = ''.join(text.split())                       # pasted cards may be wrapped
        if not text.startswith(CARD_PREFIX):
            raise ChatError('this is not a Hyphae Chat card')
        body = text[len(CARD_PREFIX):]
        try:
            data = json.loads(base64.urlsafe_b64decode(body + '=' * (-len(body) % 4)).decode('utf-8'))
        except (ValueError, UnicodeDecodeError):
            raise ChatError('the card is damaged') from None
        if not isinstance(data, dict) or data.get('v') != 1:
            raise ChatError('unknown card version')

        name, uri, key = data.get('name'), data.get('uri'), data.get('key')
        if not isinstance(name, str) or not name.strip():
            raise ChatError('the card has no name')
        if not isinstance(uri, str) or not uri.startswith('SSK@'):
            raise ChatError('the card has no SSK address')
        if not isinstance(key, str) or not KEY_RE.match(key):
            raise ChatError('the card has no valid secret key')
        return cls(name.strip(), uri, key, str(data.get('created', '')))


# ---- messages -------------------------------------------------------------
@dataclass(frozen=True)
class WireMessage:
    seq: int
    date: str                   # made by Python, UTC
    sender: str
    text: str = ''
    blob_uri: str = ''          # a big text lives in this CHK (encrypted); text is empty then
    blob_size: int = 0

    def pack(self):
        item = {'v': 1, 'seq': self.seq, 'date': self.date, 'from': self.sender}
        if self.blob_uri:
            item['blob'] = {'uri': self.blob_uri, 'size': self.blob_size}
        else:
            item['text'] = self.text
        return json.dumps(item, ensure_ascii=False, separators=(',', ':')).encode('utf-8')

    @classmethod
    def unpack(cls, data, expected_seq):
        try:
            item = json.loads(data.decode('utf-8'))
            seq, date, sender = item['seq'], item['date'], item['from']
            if item.get('v') != 1 or seq != expected_seq:
                raise ValueError('wrong number')
            if not all(isinstance(value, str) for value in (date, sender)):
                raise ValueError('wrong types')
            blob = item.get('blob')
            if blob is not None:
                uri, size = blob['uri'], blob['size']
                if not (isinstance(uri, str) and uri.startswith('CHK@') and isinstance(size, int)
                        and 0 < size <= MAX_BLOB_BYTES + 64):
                    raise ValueError('wrong big message')
                return cls(seq, to_utc_iso(date), sender, '', uri, size)
            if not isinstance(item['text'], str):
                raise ValueError('wrong types')
            return cls(seq, to_utc_iso(date), sender, item['text'])
        except (ValueError, KeyError, TypeError, UnicodeDecodeError) as error:
            raise ChatError('invalid message {0}: {1}'.format(expected_seq, error)) from None


def plan(text):
    """How a text will be sent: ('one'|'split'|'big'|'too long', number of messages)."""
    size = len(text.strip().encode('utf-8'))
    if size == 0:
        return 'empty', 0
    if size <= MAX_TEXT_BYTES and _size(text.strip()) <= MAX_TEXT_BYTES:
        return 'one', 1
    if size <= SPLIT_LIMIT_BYTES:
        return 'split', len(split_text(text))
    if size <= MAX_BLOB_BYTES:
        return 'big', 1
    return 'too long', 0


def _size(text):
    return len(json.dumps(text, ensure_ascii=False).encode('utf-8')) - 2


def split_text(text, limit=MAX_TEXT_BYTES):
    """Cut a long text into pieces that each fit in one message, at spaces or line breaks when possible."""
    text, parts = text.strip(), []
    while text:
        if _size(text) <= limit:
            parts.append(text)
            break
        low, high = 1, len(text)                           # longest prefix that fits
        while low < high:
            middle = (low + high + 1) // 2
            low, high = (middle, high) if _size(text[:middle]) <= limit else (low, middle - 1)
        cut = max(text.rfind('\n', 0, low), text.rfind(' ', 0, low))
        cut = cut if cut > low * 0.5 else low             # do not make tiny pieces
        parts.append(text[:cut].strip())
        text = text[cut:].strip()
    return parts
