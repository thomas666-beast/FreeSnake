"""
FCP API in Python created by James Axl 2018 (cleaned-up version).

For FCP documentation, see https://wiki.freenetproject.org/FCPv2

Chat: private messages between two people over Hyphanet.

    alice = Chat();  alice.set_name('Alice')
    card = alice.my_card('Bob')              # Alice gives this line to Bob (a trusted channel)
    alice.import_card('Bob', bobs_card)      # ... and imports the card Bob gave her
    alice.send('Bob', 'Hello Bob')           # one small encrypted SSK insert per message

    bob = Chat();    bob.set_name('Bob')
    bob.import_card('Alice', card)
    bob.check()                              # looks for new messages of every contact
    bob.messages('Alice', since=datetime(2026, 12, 15))      # filtered by date

Sizes: up to 600 bytes is one SSK message, up to 2400 bytes a few of them, up to 1 MiB one
encrypted CHK that a small SSK message points to. Messages are slow, not instant.
See Protocol.py for the wire format.
"""

import sqlite3
import time

from .Core import Core
from .Crypto import decrypt, encrypt, new_key
from .DataBase import ContactModel, MessageModel, ProfileModel, init_db_con
from .Logger import LOGGER
from .Protocol import (CLOCK_TOLERANCE, MAX_BLOB_BYTES, MAX_WIRE_SIZE, Card, ChatError, ConnectionLost,
                       WireMessage, now_utc, plan, split_text, to_utc_iso)

LOOKAHEAD = 1               # numbers asked for at the same time: one request is the safest for the reactor
MAX_ROUNDS = 200            # numbers per check and contact (it goes on while messages are found)
SEND_TIMEOUT = 300          # seconds to wait for one small insert
BLOB_SEND_TIMEOUT = 900     # seconds to wait for the insert of a big message
BLOB_TIMEOUT = 300          # seconds to wait for the fetch of a big message
COLLISION_TIMEOUT = 30      # seconds to read what is at a taken number
CHECK_TIMEOUT = 90          # seconds to wait for the answers of one check
MAX_COLLISIONS = 20         # taken numbers in a row before giving up
MAX_BLOB_TRIES = 5          # checks that may fail on a big message before it is given up
CHANNEL_NAME = 'chat'       # document name of the SSK


class Collision(ChatError):
    """The insert met different data at the same key."""


class Pending(Exception):
    """A message is there but its big part is not: try again at the next check."""


class Chat(object):
    def __init__(self, core=None, connect=True, db_filename=None):
        self.core = core or Core()
        if connect and not self.core.is_connected:
            self.core.connect_to_node()

        self.db_con = init_db_con(db_filename) if db_filename else init_db_con()
        self.profile = ProfileModel(self.db_con)
        self.contact_model = ContactModel(self.db_con)
        self.message_model = MessageModel(self.db_con)
        self._blob_failures = {}

    @property
    def node_request(self):
        return self.core.node.node_request

    def close(self):
        if self.core.is_connected:
            self.core.disconnect_from_node()
        self.db_con.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    # ---- the node ---------------------------------------------------------
    def _require_connection(self):
        if not self.core.is_connected:
            raise ConnectionLost('not connected to the node')

    def _wait(self, job, timeout):
        """job.wait() in slices of one second, so a lost connection is noticed at once, not after the
        timeout. Raises TimeoutError, or ConnectionLost when the reactor has stopped."""
        end = time.monotonic() + timeout
        while True:
            self._require_connection()
            try:
                return job.wait(max(min(1.0, end - time.monotonic()), 0.05))
            except TimeoutError:
                if time.monotonic() >= end:
                    raise

    # ---- you --------------------------------------------------------------
    @property
    def name(self):
        return self.profile.get('name')

    def set_name(self, name):
        name = name.strip()
        if not name:
            raise ChatError('your name must not be empty')
        self.profile.set('name', name)

    def _require_name(self):
        if not self.name:
            raise ChatError('set your name first')
        return self.name

    # ---- contacts and cards -----------------------------------------------
    def contacts(self):
        return self.contact_model.select_all()

    def add_contact(self, name):
        name = name.strip()
        if not name:
            raise ChatError('the name of the contact must not be empty')
        if self.contact_model.get(name):
            raise ChatError('there already is a contact called {0}'.format(name))
        self.contact_model.create(name)
        return self.contact_model.get(name)

    def delete_contact(self, name):
        """Forget a contact and the messages of the conversation."""
        return self.contact_model.delete(name)

    def my_card(self, name):
        """The card for `name`: where he reads you and the secret key. The channel is made on first use."""
        contact = self.contact_model.get(name) or self.add_contact(name)
        if not contact['out_pub']:
            self._require_connection()
            pub, prv = self.node_request.generate_keys(name=CHANNEL_NAME)
            self.contact_model.set_outbound(name, pub, prv, new_key())
            contact = self._contact(name)
        return Card(self._require_name(), contact['out_pub'], contact['out_key'],
                    now_utc().isoformat()).encode()

    def import_card(self, name, card_text):
        """The card `name` gave you: where you read him. The contact is created when it is new."""
        card = Card.decode(card_text)
        if not self.contact_model.get(name):
            self.add_contact(name)
        self.contact_model.set_inbound(name, card.name, card.uri, card.key)
        LOGGER.info('CARD OF %s (%s) IMPORTED', name, card.name)

    def _contact(self, name):
        contact = self.contact_model.get(name)
        if not contact:
            raise ChatError('unknown contact: {0}'.format(name))
        return contact

    # ---- send -------------------------------------------------------------
    def send(self, name, text):
        """Send a text; returns the sent texts. A text of up to 2400 bytes can become a few messages,
        up to 1 MiB it is one big message. When an insert fails, the messages before it are sent
        and ChatError is raised."""
        sender = self._require_name()
        contact = self._contact(name)
        if not contact['out_pub']:
            raise ChatError('give {0} your card first (My card)'.format(name))
        self._require_connection()

        kind, _count = plan(text)
        if kind == 'empty':
            raise ChatError('the message is empty')
        if kind == 'too long':
            raise ChatError('the message is too long (the limit is {0} KiB)'.format(MAX_BLOB_BYTES // 1024))
        parts = [text.strip()] if kind == 'big' else split_text(text)

        sent = []
        for part in parts:
            for _ in range(MAX_COLLISIONS):
                contact = self._contact(name)
                seq = contact['out_next']
                try:
                    self._insert(contact, seq, sender, part, big=(kind == 'big'))
                except Collision:
                    # The number is taken: an earlier try of ours landed although it reported an error
                    # (a key cannot be overwritten). Keep what is there, go on with the next number.
                    earlier = self._adopt(contact, seq)
                    self.contact_model.set_out_next(name, seq + 1)
                    LOGGER.warning('%s: number %d was taken, using the next one', name, seq)
                    if earlier == part:                      # it is this very text: already delivered
                        break
                    continue
                break
            else:
                raise ChatError('could not find a free number for the message')
            sent.append(part)
        return sent

    def _put(self, uri, data, timeout, **options):
        job = self.node_request.put_data(uri=uri, data=data, global_queue=True,
                                         metadata_content_type='application/octet-stream',
                                         dont_compress=True, **options)
        try:
            result = self._wait(job, timeout)
        except TimeoutError:
            job.cancel()                                   # do not let it finish later under this number
            raise ChatError('the node did not answer in time, nothing was sent') from None
        if not isinstance(result, dict) or result.get('header') != 'PutSuccessful':
            result = result if isinstance(result, dict) else {}
            description = result.get('CodeDescription') or 'no answer from the node'
            if 'collid' in description.lower():
                raise Collision(description)
            raise ChatError('could not send: {0} {1}'.format(description, result.get('ExtraDescription', '')).strip())
        return result

    def _insert(self, contact, seq, sender, part, big=False):
        address = '{0}-{1}'.format(contact['out_pub'], seq)
        date = now_utc().isoformat()
        if big:                                            # the text goes into a CHK, the message points to it
            blob = encrypt(contact['out_key'], part.encode('utf-8'), address + '/blob')
            result = self._put('CHK@', blob, BLOB_SEND_TIMEOUT, priority_class=2)
            wire = WireMessage(seq, date, sender, '', str(result['URI']), len(blob))
        else:
            wire = WireMessage(seq, date, sender, part)
        data = encrypt(contact['out_key'], wire.pack(), address)
        if len(data) > MAX_WIRE_SIZE:
            raise ChatError('the message is too long ({0} bytes)'.format(len(data)))

        self._put('{0}-{1}'.format(contact['out_prv'], seq), data, SEND_TIMEOUT,
                  real_time_flag=True, priority_class=1)
        self.message_model.insert(contact['id'], 'out', seq, part, date, date, True)
        self.contact_model.set_out_next(contact['name'], seq + 1)   # only now: no gap when an insert fails
        LOGGER.info('MESSAGE %d SENT TO %s', seq, contact['name'])

    def _adopt(self, contact, seq):
        """Read the message that is already at this number. When it is ours, remember it as sent.
        Returns its text, or None (nothing readable there: the receiver skips it too)."""
        address = '{0}-{1}'.format(contact['out_pub'], seq)
        try:
            job = self.node_request.get_data(uri=address, max_size=MAX_WIRE_SIZE, max_retries=0,
                                             priority_class=1, global_queue=True)
            result = self._wait(job, COLLISION_TIMEOUT)
            if isinstance(result, dict):
                return None
            wire = WireMessage.unpack(decrypt(contact['out_key'], bytes(result[0]), address), seq)
            text = wire.text
            if wire.blob_uri:
                text = self._read_blob(contact['out_key'], address, wire)
        except (TimeoutError, ChatError, Pending):
            return None
        try:
            self.message_model.insert(contact['id'], 'out', seq, text, wire.date, wire.date, True)
        except sqlite3.IntegrityError:
            pass
        return text

    # ---- receive ----------------------------------------------------------
    def check(self, name=None, timeout=CHECK_TIMEOUT):
        """Look for new messages of one contact, or of all of them.
        Returns the new messages (rows of the message table, oldest first).
        Raises ConnectionLost when the node connection is gone."""
        self._require_connection()
        contacts = [self._contact(name)] if name else self.contact_model.select_all()
        pending = [contact for contact in contacts if contact['in_pub']]
        deadline = time.monotonic() + timeout

        new = []
        for _ in range(MAX_ROUNDS):                            # goes on while there are messages
            started = [(contact, self._start_window(contact)) for contact in pending]
            pending = []
            for contact, jobs in started:
                messages, window_full = self._collect(contact, jobs, deadline)
                new.extend(messages)
                if window_full:
                    pending.append(self._contact(contact['name']))
            if not pending or time.monotonic() >= deadline:
                break
        return new

    def _start_window(self, contact):
        first = contact['in_next']
        return {seq: self.node_request.get_data(uri='{0}-{1}'.format(contact['in_pub'], seq),
                                                max_size=MAX_WIRE_SIZE, max_retries=0, priority_class=1,
                                                global_queue=True)
                for seq in range(first, first + LOOKAHEAD)}

    def _collect(self, contact, jobs, deadline):
        """Returns (new messages, True when all numbers of the window were there)."""
        data = {}
        for seq, job in jobs.items():
            try:
                result = self._wait(job, max(deadline - time.monotonic(), 0.1))
            except TimeoutError:
                job.cancel()
                continue
            if not isinstance(result, dict):                   # a dict is "not found" / failed
                data[seq] = bytes(result[0])

        name, next_seq, new = contact['name'], contact['in_next'], []
        while next_seq in data:                                # only in order: a gap waits
            try:
                message = self._accept(contact, next_seq, data[next_seq])
            except Pending:
                break                                          # the big part is not there yet
            if message:
                new.append(message)
            next_seq += 1

        received = now_utc().isoformat()
        if next_seq != contact['in_next']:
            self.contact_model.set_in_next(name, next_seq, received)
        else:
            self.contact_model.touch_checked(name, received)
        if data and next_seq not in data and any(seq > next_seq for seq in data):
            LOGGER.info('%s: message %d is still missing, later ones wait for it', name, next_seq)
        return new, next_seq - contact['in_next'] == LOOKAHEAD

    def _accept(self, contact, seq, data):
        """Decrypt, check and store one message. A broken message is skipped, never blocks the rest.
        Raises Pending when a big message cannot be read yet."""
        address = '{0}-{1}'.format(contact['in_pub'], seq)
        try:
            wire = WireMessage.unpack(decrypt(contact['in_key'], data, address), seq)
            text = self._read_blob(contact['in_key'], address, wire) if wire.blob_uri else wire.text
        except ChatError as error:
            LOGGER.warning('%s: message %d skipped: %s', contact['name'], seq, error)
            return None
        except Pending:
            key = (contact['id'], seq)
            self._blob_failures[key] = self._blob_failures.get(key, 0) + 1
            if self._blob_failures[key] < MAX_BLOB_TRIES:
                raise
            LOGGER.warning('%s: big message %d could not be fetched, skipped', contact['name'], seq)
            return None

        received = now_utc()
        sent = wire.date
        if sent > to_utc_iso(received + CLOCK_TOLERANCE):      # his clock is ahead: do not order it in the future
            LOGGER.warning('%s: message %d is dated in the future (%s), using the arrival date',
                           contact['name'], seq, sent)
            sent = received.isoformat()

        self.message_model.insert(contact['id'], 'in', seq, text, sent, received.isoformat(), False)
        LOGGER.info('MESSAGE %d RECEIVED FROM %s', seq, contact['name'])
        return self.message_model.db_con.execute(
            "SELECT * FROM message WHERE contact_id = ? AND direction = 'in' AND seq = ?;",
            (contact['id'], seq)).fetchone()

    def _read_blob(self, key, address, wire):
        """The text of a big message. Pending: not there yet. ChatError: there, but not readable."""
        job = self.node_request.get_data(uri=wire.blob_uri, max_size=wire.blob_size + 1024, max_retries=2,
                                         priority_class=2, global_queue=True)
        try:
            result = self._wait(job, BLOB_TIMEOUT)
        except TimeoutError:
            job.cancel()
            raise Pending() from None
        if isinstance(result, dict):
            raise Pending()
        try:
            return decrypt(key, bytes(result[0]), address + '/blob').decode('utf-8')
        except UnicodeDecodeError:
            raise ChatError('the big message is not text') from None

    # ---- read -------------------------------------------------------------
    def messages(self, name, since=None, until=None, search='', limit=1000):
        """The conversation with `name`, oldest first, filtered by date (since is included,
        until is not) and by words that must all appear in the text."""
        return self.message_model.select(self._contact(name)['id'], since, until, search, limit)

    def unread(self):
        """{contact name: number of unread messages}"""
        counts = self.message_model.unread_counts()
        return {c['name']: counts[c['id']] for c in self.contact_model.select_all() if c['id'] in counts}

    def mark_read(self, name):
        self.message_model.mark_read(self._contact(name)['id'])
