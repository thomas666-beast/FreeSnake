"""
FCP API in Python created by James Axl 2018 (cleaned-up version).

For FCP documentation, see https://wiki.freenetproject.org/FCPv2

SQLite storage. Rows are sqlite3.Row objects, so use row['name'] instead of row[1].

Tables:
  me         your own settings (name, bio, keys, next post number, profile revision)
  following  the people you follow: where you read them and how far you have read
  post       every post: yours (author_id 0) and the ones of the people you follow
"""

import sqlite3
from pathlib import Path

from .Core import DB_FILENAME
from .Logger import LOGGER

DB_SCHEMA = """
CREATE TABLE IF NOT EXISTS me (
    key                     TEXT PRIMARY KEY NOT NULL,
    value                   TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS following (
    id                      INTEGER PRIMARY KEY AUTOINCREMENT NOT NULL,
    name                    TEXT UNIQUE NOT NULL,
    pub                     TEXT UNIQUE NOT NULL,
    peer_name               TEXT NOT NULL DEFAULT '',
    bio                     TEXT NOT NULL DEFAULT '',
    profile_rev             INTEGER NOT NULL DEFAULT -1,
    profile_checked         TEXT,
    next_seq                INTEGER NOT NULL DEFAULT 0,
    last_checked            TEXT,
    created_at              TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS post (
    id                      INTEGER PRIMARY KEY AUTOINCREMENT NOT NULL,
    author_id               INTEGER NOT NULL,
    seq                     INTEGER,
    date                    TEXT NOT NULL,
    received_at             TEXT NOT NULL,
    text                    TEXT NOT NULL,
    ref_uri                 TEXT NOT NULL DEFAULT '',
    ref_title               TEXT NOT NULL DEFAULT '',
    state                   TEXT NOT NULL DEFAULT 'sent' CHECK (state IN ('sending', 'sent', 'failed')),
    is_read                 INTEGER NOT NULL DEFAULT 0,
    UNIQUE (author_id, seq)
);

CREATE INDEX IF NOT EXISTS post_by_date ON post (date);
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
    con.execute('PRAGMA journal_mode = WAL')           # the window reads while the workers write
    con.executescript(DB_SCHEMA)
    if new_db:
        LOGGER.info('SOCIAL DATABASE HAS BEEN CREATED')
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


class MeModel(_Model):
    def get(self, key, default=None):
        row = self._one('SELECT value FROM me WHERE key = ?;', (key,))
        return row['value'] if row else default

    def set(self, key, value):
        self._execute('INSERT INTO me (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value;',
                      (key, str(value)))


class FollowModel(_Model):
    def create(self, name, pub):
        self._execute('INSERT INTO following (name, pub) VALUES (?, ?);', (name, pub))
        return self.get_by_pub(pub)

    def get(self, follow_id):
        return self._one('SELECT * FROM following WHERE id = ?;', (follow_id,))

    def get_by_pub(self, pub):
        return self._one('SELECT * FROM following WHERE pub = ?;', (pub,))

    def get_by_name(self, name):
        return self._one('SELECT * FROM following WHERE name = ?;', (name,))

    def select_all(self):
        return self._all('SELECT * FROM following ORDER BY name COLLATE NOCASE;')

    def set_next(self, follow_id, next_seq, checked):
        self._execute('UPDATE following SET next_seq = ?, last_checked = ? WHERE id = ?;', (next_seq, checked, follow_id))

    def touch_checked(self, follow_id, checked):
        self._execute('UPDATE following SET last_checked = ? WHERE id = ?;', (checked, follow_id))

    def set_profile(self, follow_id, peer_name, bio, revision, checked):
        self._execute('UPDATE following SET peer_name = ?, bio = ?, profile_rev = ?, profile_checked = ? WHERE id = ?;',
                      (peer_name, bio, revision, checked, follow_id))

    def touch_profile(self, follow_id, checked):
        self._execute('UPDATE following SET profile_checked = ? WHERE id = ?;', (checked, follow_id))

    def delete(self, follow_id):
        with self.db_con:
            self.db_con.execute('DELETE FROM post WHERE author_id = ?;', (follow_id,))
            return self.db_con.execute('DELETE FROM following WHERE id = ?;', (follow_id,)).rowcount


class PostModel(_Model):
    COLUMNS = ("p.*, COALESCE(f.name, 'Me') AS author_name")

    def add_pending(self, date, text, ref_uri, ref_title):
        """A post of yours that is not sent yet (no number)."""
        cursor = self._execute("INSERT INTO post (author_id, seq, date, received_at, text, ref_uri, ref_title, state, is_read) "
                               "VALUES (0, NULL, ?, ?, ?, ?, ?, 'sending', 1);", (date, date, text, ref_uri, ref_title))
        return cursor.lastrowid

    def get(self, post_id):
        return self._one('SELECT {0} FROM post p LEFT JOIN following f ON f.id = p.author_id AND p.author_id != 0 '
                         'WHERE p.id = ?;'.format(self.COLUMNS), (post_id,))

    def set_state(self, post_id, state):
        self._execute('UPDATE post SET state = ? WHERE id = ?;', (state, post_id))

    def mark_sent(self, post_id, seq):
        self._execute("UPDATE post SET state = 'sent', seq = ? WHERE id = ?;", (seq, post_id))

    def fail_unfinished(self):
        """Posts that were being sent when the program ended: they may or may not have arrived."""
        return self._execute("UPDATE post SET state = 'failed' WHERE author_id = 0 AND state = 'sending';").rowcount

    def delete_own(self, post_id):
        return self._execute("DELETE FROM post WHERE id = ? AND author_id = 0 AND state != 'sent';", (post_id,)).rowcount

    def insert_received(self, author_id, seq, date, received_at, text, ref_uri, ref_title):
        self._execute("INSERT INTO post (author_id, seq, date, received_at, text, ref_uri, ref_title, state, is_read) "
                      "VALUES (?, ?, ?, ?, ?, ?, ?, 'sent', 0);",
                      (author_id, seq, date, received_at, text, ref_uri, ref_title))
        return self._one("SELECT {0} FROM post p LEFT JOIN following f ON f.id = p.author_id AND p.author_id != 0 "
                         "WHERE p.author_id = ? AND p.seq = ?;".format(self.COLUMNS), (author_id, seq))

    def adopt_own(self, seq, date, text, ref_uri, ref_title):
        """A post of yours that is already in the network (found again): remember it as sent."""
        try:
            self._execute("INSERT INTO post (author_id, seq, date, received_at, text, ref_uri, ref_title, state, is_read) "
                          "VALUES (0, ?, ?, ?, ?, ?, ?, 'sent', 1);", (seq, date, date, text, ref_uri, ref_title))
        except sqlite3.IntegrityError:
            pass

    def select(self, author_id=None, search='', unread_only=False, limit=500):
        """The feed, newest first. author_id: None = everybody, 0 = you, else a followed person."""
        where, params = [], []
        if author_id is not None:
            where.append('p.author_id = ?')
            params.append(author_id)
        if unread_only:
            where.append('p.is_read = 0')
        for word in search.split():
            where.append("instr(casefold(p.text || ' ' || p.ref_title || ' ' || COALESCE(f.name, 'Me')), ?) > 0")
            params.append(word.casefold())
        return self._all('SELECT {0} FROM post p LEFT JOIN following f ON f.id = p.author_id AND p.author_id != 0 {1} '
                         'ORDER BY p.date DESC, p.id DESC LIMIT ?;'.format(
                             self.COLUMNS, 'WHERE ' + ' AND '.join(where) if where else ''), params + [limit])

    def counts(self):
        """{author_id: (posts, unread)}"""
        return {row['author_id']: (row['total'], row['unread']) for row in self._all(
            'SELECT author_id, COUNT(*) AS total, SUM(CASE WHEN is_read = 0 THEN 1 ELSE 0 END) AS unread '
            'FROM post GROUP BY author_id;')}

    def unread_total(self):
        return self._one('SELECT COUNT(*) AS n FROM post WHERE is_read = 0;')['n']

    def mark_read(self, author_id=None):
        if author_id is None:
            self._execute('UPDATE post SET is_read = 1 WHERE is_read = 0;')
        else:
            self._execute('UPDATE post SET is_read = 1 WHERE author_id = ? AND is_read = 0;', (author_id,))

    def mark_post_read(self, post_id):
        self._execute('UPDATE post SET is_read = 1 WHERE id = ? AND is_read = 0;', (post_id,))
