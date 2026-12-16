"""
FCP API in Python created by James Axl 2018 (cleaned-up version).

For FCP documentation, see https://wiki.freenetproject.org/FCPv2

SQLite storage. Rows are sqlite3.Row objects, so use row['name'] instead of row[1].

Tables:
  video    the videos you publish
  library  videos of other people that you added by their public URI
"""

import sqlite3
from pathlib import Path

from .Core import DB_FILENAME
from .Logger import LOGGER

PAGE_SIZE = 10

DB_SCHEMA = """
CREATE TABLE IF NOT EXISTS video (
    identifier              TEXT PRIMARY KEY NOT NULL,
    name                    TEXT UNIQUE NOT NULL,
    title                   TEXT NOT NULL,
    path                    TEXT NOT NULL,
    size                    INTEGER NOT NULL,
    mime                    TEXT NOT NULL,
    description             TEXT NOT NULL DEFAULT '',
    prv                     TEXT UNIQUE NOT NULL,
    pub                     TEXT UNIQUE NOT NULL,
    video_chk               TEXT,
    description_chk         TEXT,
    published_at            TEXT,
    is_uploaded             INTEGER DEFAULT 0,
    version                 INTEGER NOT NULL DEFAULT 0,
    created_at              TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at              TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS library (
    id                      INTEGER PRIMARY KEY AUTOINCREMENT NOT NULL,
    uri                     TEXT UNIQUE NOT NULL,
    title                   TEXT NOT NULL,
    date                    TEXT NOT NULL,
    video_uri               TEXT NOT NULL,
    video_size              INTEGER NOT NULL,
    video_type              TEXT NOT NULL DEFAULT '',
    description_uri         TEXT NOT NULL,
    description_size        INTEGER NOT NULL,
    description             TEXT NOT NULL DEFAULT '',
    added_at                TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
"""


def _casefold(value):
    return str(value).casefold() if value is not None else ''


def register_functions(con):
    """SQL function casefold(): case-insensitive search that also works for non-ASCII text
    (SQLite's own LIKE only ignores the case of ASCII letters)."""
    con.create_function('casefold', 1, _casefold, deterministic=True)
    return con


def init_db_con(db_filename=DB_FILENAME):
    """Open the database, create missing tables and return the connection."""
    new_db = not Path(db_filename).exists()
    Path(db_filename).parent.mkdir(parents=True, exist_ok=True)

    con = sqlite3.connect(db_filename, check_same_thread=False)
    con.row_factory = sqlite3.Row
    register_functions(con)
    con.execute('PRAGMA foreign_keys = ON')
    con.executescript(DB_SCHEMA)                   # IF NOT EXISTS: safe on every start
    if new_db:
        LOGGER.info('VIDEO DATABASE HAS BEEN CREATED')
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


class VideoModel(_Model):
    def insert(self, identifier, name, title, path, size, mime, description, prv, pub, version):
        self._execute("""INSERT INTO video
                         (identifier, name, title, path, size, mime, description, prv, pub, version)
                         VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?);""",
                      (identifier, name, title, str(path), size, mime, description, prv, pub, version))

    def update_content(self, identifier, title, path, size, mime, description, version=None):
        self._execute("""UPDATE video
                         SET title = ?, path = ?, size = ?, mime = ?, description = ?,
                             version = COALESCE(?, version), updated_at = CURRENT_TIMESTAMP
                         WHERE identifier = ?;""",
                      (title, str(path), size, mime, description, version, identifier))

    def set_video_chk(self, identifier, video_chk):
        self._execute('UPDATE video SET video_chk = ? WHERE identifier = ?;', (video_chk, identifier))

    def update_upload(self, identifier, video_chk, description_chk, published_at):
        self._execute("""UPDATE video
                         SET video_chk = ?, description_chk = ?, published_at = ?, is_uploaded = 1,
                             updated_at = CURRENT_TIMESTAMP
                         WHERE identifier = ?;""",
                      (video_chk, description_chk, published_at, identifier))

    def select_all(self, page=1, query=''):
        """One page of videos. `query`: words that must ALL appear in the title, name, description
        or publication date (case does not matter), e.g. 'concert 2026-12'."""
        page = max(int(page), 1)
        words = [word.casefold() for word in query.split()]
        where = ' AND '.join(["instr(casefold(title || ' ' || name || ' ' || description || ' ' || "
                              "coalesce(published_at, '')), ?) > 0"] * len(words))
        return self._all('SELECT * FROM video {0} ORDER BY created_at, name LIMIT ? OFFSET ?;'.format(
            'WHERE ' + where if words else ''), words + [PAGE_SIZE, (page - 1) * PAGE_SIZE])

    def delete(self, name):
        cursor = self._execute('DELETE FROM video WHERE name = ?;', (name,))
        LOGGER.info('{0} HAS BEEN DELETED'.format(name))
        return cursor.rowcount

    def check_if_video_exist(self, name):
        return self._one('SELECT * FROM video WHERE name = ?;', (name,))

    def check_if_video_uploaded(self, name):
        return self._one('SELECT * FROM video WHERE name = ? AND is_uploaded = 1;', (name,))


class LibraryModel(_Model):
    def upsert(self, uri, index, description):
        """Add a video of somebody else (a VideoIndex), or refresh it."""
        self._execute("""INSERT INTO library
                         (uri, title, date, video_uri, video_size, video_type,
                          description_uri, description_size, description)
                         VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                         ON CONFLICT(uri) DO UPDATE SET
                             title = excluded.title, date = excluded.date,
                             video_uri = excluded.video_uri, video_size = excluded.video_size,
                             video_type = excluded.video_type,
                             description_uri = excluded.description_uri,
                             description_size = excluded.description_size,
                             description = excluded.description;""",
                      (uri, index.title, index.date, index.video.uri, index.video.size, index.video.type,
                       index.description.uri, index.description.size, description))

    def select_all(self, page=1):
        page = max(int(page), 1)
        return self._all('SELECT * FROM library ORDER BY added_at DESC, id DESC LIMIT ? OFFSET ?;',
                         (PAGE_SIZE, (page - 1) * PAGE_SIZE))

    def get(self, uri):
        return self._one('SELECT * FROM library WHERE uri = ?;', (uri,))

    def delete(self, uri):
        cursor = self._execute('DELETE FROM library WHERE uri = ?;', (uri,))
        return cursor.rowcount
