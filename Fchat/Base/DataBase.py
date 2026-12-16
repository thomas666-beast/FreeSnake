"""
FCP API in Python created by James Axl 2018 (cleaned-up version).

For FCP documentation, see https://wiki.freenetproject.org/FCPv2

SQLite storage. Rows are sqlite3.Row objects, so use row['name'] instead of row[1].

Tables:
  profile  your own settings (your display name)
  contact  one row per person: the channel you write to (out_*) and the one you read (in_*)
  message  every message, sent and received
"""

import sqlite3
from pathlib import Path

from .Core import DB_FILENAME
from .Logger import LOGGER
from .Protocol import to_utc_iso

DB_SCHEMA = """
CREATE TABLE IF NOT EXISTS profile (
    key                     TEXT PRIMARY KEY NOT NULL,
    value                   TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS contact (
    id                      INTEGER PRIMARY KEY AUTOINCREMENT NOT NULL,
    name                    TEXT UNIQUE NOT NULL,
    peer_name               TEXT,
    out_pub                 TEXT,
    out_prv                 TEXT,
    out_key                 TEXT,
    out_next                INTEGER NOT NULL DEFAULT 0,
    in_pub                  TEXT,
    in_key                  TEXT,
    in_next                 INTEGER NOT NULL DEFAULT 0,
    last_checked            TEXT,
    created_at              TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS message (
    id                      INTEGER PRIMARY KEY AUTOINCREMENT NOT NULL,
    contact_id              INTEGER NOT NULL,
    direction               TEXT NOT NULL CHECK (direction IN ('in', 'out')),
    seq                     INTEGER NOT NULL,
    text                    TEXT NOT NULL,
    sent_at                 TEXT NOT NULL,
    received_at             TEXT NOT NULL,
    is_read                 INTEGER NOT NULL DEFAULT 0,
    UNIQUE (contact_id, direction, seq),
    FOREIGN KEY(contact_id) REFERENCES contact(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS message_by_date ON message (contact_id, sent_at);
"""


def _casefold(value):
    return str(value).casefold() if value is not None else ''


def register_functions(con):
    """SQL function casefold(): case-insensitive search that also works for non-ASCII text."""
    con.create_function('casefold', 1, _casefold, deterministic=True)
    return con


def init_db_con(db_filename=DB_FILENAME):
    """Open the database, create missing tables and return the connection."""
    new_db = not Path(db_filename).exists()
    Path(db_filename).parent.mkdir(parents=True, exist_ok=True)

    con = sqlite3.connect(db_filename, check_same_thread=False, timeout=10)
    con.row_factory = sqlite3.Row
    register_functions(con)
    con.execute('PRAGMA foreign_keys = ON')
    con.executescript(DB_SCHEMA)
    if new_db:
        LOGGER.info('CHAT DATABASE HAS BEEN CREATED')
    return con


class _Model(object):
    def __init__(self, con):
        self.db_con = con

    def _execute(self, sql, params=()):
        with self.db_con:                          # commit, or roll back on error
            return self.db_con.execute(sql, params)

    def _one(self, sql, params=()):
        return self.db_con.execute(sql, params).fetchone()

    def _all(self, sql, params=()):
        return self.db_con.execute(sql, params).fetchall()


class ProfileModel(_Model):
    def get(self, key, default=None):
        row = self._one('SELECT value FROM profile WHERE key = ?;', (key,))
        return row['value'] if row else default

    def set(self, key, value):
        self._execute('INSERT INTO profile (key, value) VALUES (?, ?) '
                      'ON CONFLICT(key) DO UPDATE SET value = excluded.value;', (key, value))


class ContactModel(_Model):
    def create(self, name):
        self._execute('INSERT INTO contact (name) VALUES (?);', (name,))

    def get(self, name):
        return self._one('SELECT * FROM contact WHERE name = ?;', (name,))

    def select_all(self):
        return self._all('SELECT * FROM contact ORDER BY name COLLATE NOCASE;')

    def set_outbound(self, name, pub, prv, key):
        self._execute('UPDATE contact SET out_pub = ?, out_prv = ?, out_key = ?, out_next = 0 '
                      'WHERE name = ?;', (pub, prv, key, name))

    def set_inbound(self, name, peer_name, pub, key):
        """A new card; the numbering restarts only when the channel is a different one."""
        self._execute("""UPDATE contact
                         SET peer_name = ?, in_next = CASE WHEN in_pub IS ? THEN in_next ELSE 0 END,
                             in_pub = ?, in_key = ?
                         WHERE name = ?;""", (peer_name, pub, pub, key, name))

    def set_out_next(self, name, value):
        self._execute('UPDATE contact SET out_next = ? WHERE name = ?;', (value, name))

    def set_in_next(self, name, value, checked_at):
        self._execute('UPDATE contact SET in_next = ?, last_checked = ? WHERE name = ?;',
                      (value, checked_at, name))

    def touch_checked(self, name, checked_at):
        self._execute('UPDATE contact SET last_checked = ? WHERE name = ?;', (checked_at, name))

    def delete(self, name):
        cursor = self._execute('DELETE FROM contact WHERE name = ?;', (name,))
        LOGGER.info('CONTACT {0} HAS BEEN DELETED'.format(name))
        return cursor.rowcount


class MessageModel(_Model):
    def insert(self, contact_id, direction, seq, text, sent_at, received_at, is_read):
        self._execute("""INSERT INTO message
                         (contact_id, direction, seq, text, sent_at, received_at, is_read)
                         VALUES (?, ?, ?, ?, ?, ?, ?);""",
                      (contact_id, direction, seq, text, sent_at, received_at, int(is_read)))

    def select(self, contact_id, since=None, until=None, search='', limit=1000):
        """Messages of a conversation, oldest first.

        since / until : datetimes (aware, or naive = local time); since is included, until is not
        search        : words that must ALL appear in the text (case does not matter)
        limit         : the newest `limit` messages that match
        """
        where, params = ['contact_id = ?'], [contact_id]
        if since is not None:
            where.append('sent_at >= ?')
            params.append(to_utc_iso(since))
        if until is not None:
            where.append('sent_at < ?')
            params.append(to_utc_iso(until))
        for word in search.split():
            where.append('instr(casefold(text), ?) > 0')
            params.append(word.casefold())
        rows = self._all('SELECT * FROM (SELECT * FROM message WHERE {0} ORDER BY sent_at DESC, id DESC '
                         'LIMIT ?) ORDER BY sent_at, id;'.format(' AND '.join(where)), params + [limit])
        return rows

    def unread_counts(self):
        return {row['contact_id']: row['n'] for row in self._all(
            "SELECT contact_id, COUNT(*) AS n FROM message WHERE direction = 'in' AND is_read = 0 "
            'GROUP BY contact_id;')}

    def last_dates(self):
        return {row['contact_id']: row['last'] for row in self._all(
            'SELECT contact_id, MAX(sent_at) AS last FROM message GROUP BY contact_id;')}

    def mark_read(self, contact_id):
        self._execute("UPDATE message SET is_read = 1 WHERE contact_id = ? AND direction = 'in' "
                      'AND is_read = 0;', (contact_id,))
