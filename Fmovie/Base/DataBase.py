"""
FCP API in Python created by James Axl 2018 (cleaned-up version).

For FCP documentation, see https://wiki.freenetproject.org/FCPv2

SQLite storage. Rows are sqlite3.Row objects, so use row['title'] instead of row[1].

Tables:
  work     the movies and series you publish (keys, revision, what changed since the last publish)
  media    the video files of a work: one row for a movie, one per episode for a series
  library  the titles of other people (and your own) that you keep: the last index we read
  watched  what you have seen: done flag and the position to resume from
"""

import sqlite3
from pathlib import Path

from .Core import DB_FILENAME
from .Logger import LOGGER

DB_SCHEMA = """
CREATE TABLE IF NOT EXISTS work (
    id                      INTEGER PRIMARY KEY AUTOINCREMENT NOT NULL,
    name                    TEXT UNIQUE NOT NULL,
    kind                    TEXT NOT NULL CHECK (kind IN ('movie', 'series')),
    title                   TEXT NOT NULL,
    year                    TEXT NOT NULL DEFAULT '',
    description             TEXT NOT NULL DEFAULT '',
    pub                     TEXT NOT NULL,
    prv                     TEXT NOT NULL,
    version                 INTEGER NOT NULL DEFAULT -1,
    published_at            TEXT,
    dirty                   INTEGER NOT NULL DEFAULT 1,
    created_at              TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS media (
    id                      INTEGER PRIMARY KEY AUTOINCREMENT NOT NULL,
    work_id                 INTEGER NOT NULL,
    season                  INTEGER NOT NULL,
    number                  INTEGER NOT NULL,
    title                   TEXT NOT NULL DEFAULT '',
    description             TEXT NOT NULL DEFAULT '',
    path                    TEXT NOT NULL,
    size                    INTEGER NOT NULL,
    mime                    TEXT NOT NULL,
    chk                     TEXT,
    UNIQUE (work_id, season, number),
    FOREIGN KEY(work_id) REFERENCES work(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS library (
    base                    TEXT PRIMARY KEY NOT NULL,
    version                 INTEGER NOT NULL,
    kind                    TEXT NOT NULL,
    title                   TEXT NOT NULL,
    year                    TEXT NOT NULL DEFAULT '',
    description             TEXT NOT NULL DEFAULT '',
    date                    TEXT NOT NULL,
    content                 TEXT NOT NULL,
    added_at                TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    checked_at              TEXT
);

CREATE TABLE IF NOT EXISTS watched (
    base                    TEXT NOT NULL,
    season                  INTEGER NOT NULL,
    number                  INTEGER NOT NULL,
    done                    INTEGER NOT NULL DEFAULT 0,
    position                REAL NOT NULL DEFAULT 0,
    updated_at              TEXT,
    PRIMARY KEY (base, season, number)
);
"""

MOVIE_KEY = (0, 0)              # the (season, number) of a movie


def init_db_con(db_filename=DB_FILENAME):
    """Open the database, create missing tables and return the connection."""
    new_db = not Path(db_filename).exists()
    Path(db_filename).parent.mkdir(parents=True, exist_ok=True)

    con = sqlite3.connect(db_filename, check_same_thread=False, timeout=10)
    con.row_factory = sqlite3.Row
    con.execute('PRAGMA foreign_keys = ON')
    con.executescript(DB_SCHEMA)
    if new_db:
        LOGGER.info('MOVIE DATABASE HAS BEEN CREATED')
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


class WorkModel(_Model):
    def create(self, name, kind, title, year, description, pub, prv):
        self._execute('INSERT INTO work (name, kind, title, year, description, pub, prv) '
                      'VALUES (?, ?, ?, ?, ?, ?, ?);', (name, kind, title, year, description, pub, prv))
        return self.get(name)

    def get(self, name):
        return self._one('SELECT * FROM work WHERE name = ?;', (name,))

    def select_all(self):
        return self._all('SELECT * FROM work ORDER BY title COLLATE NOCASE;')

    def update_meta(self, name, title, year, description):
        self._execute('UPDATE work SET title = ?, year = ?, description = ?, dirty = 1 WHERE name = ?;',
                      (title, year, description, name))

    def mark_dirty(self, name):
        self._execute('UPDATE work SET dirty = 1 WHERE name = ?;', (name,))

    def set_published(self, name, version, date):
        self._execute('UPDATE work SET version = ?, published_at = ?, dirty = 0 WHERE name = ?;',
                      (version, date, name))

    def delete(self, name):
        cursor = self._execute('DELETE FROM work WHERE name = ?;', (name,))
        LOGGER.info('WORK %s HAS BEEN DELETED', name)
        return cursor.rowcount


class MediaModel(_Model):
    def add(self, work_id, season, number, title, description, path, size, mime):
        self._execute('INSERT INTO media (work_id, season, number, title, description, path, size, mime) '
                      'VALUES (?, ?, ?, ?, ?, ?, ?, ?);',
                      (work_id, season, number, title, description, str(path), size, mime))

    def get(self, work_id, season, number):
        return self._one('SELECT * FROM media WHERE work_id = ? AND season = ? AND number = ?;',
                         (work_id, season, number))

    def select_work(self, work_id):
        return self._all('SELECT * FROM media WHERE work_id = ? ORDER BY season, number;', (work_id,))

    def numbers(self, work_id, season):
        return [row['number'] for row in self._all(
            'SELECT number FROM media WHERE work_id = ? AND season = ?;', (work_id, season))]

    def seasons(self, work_id):
        return [row['season'] for row in self._all(
            'SELECT DISTINCT season FROM media WHERE work_id = ? ORDER BY season;', (work_id,))]

    def update(self, media_id, season, number, title, description):
        self._execute('UPDATE media SET season = ?, number = ?, title = ?, description = ? WHERE id = ?;',
                      (season, number, title, description, media_id))

    def set_file(self, media_id, path, size, mime):
        """A different file: it has to be uploaded again."""
        self._execute('UPDATE media SET path = ?, size = ?, mime = ?, chk = NULL WHERE id = ?;',
                      (str(path), size, mime, media_id))

    def set_chk(self, media_id, chk):
        self._execute('UPDATE media SET chk = ? WHERE id = ?;', (chk, media_id))

    def delete(self, media_id):
        self._execute('DELETE FROM media WHERE id = ?;', (media_id,))


class LibraryModel(_Model):
    def upsert(self, base, version, index, checked_at):
        self._execute("""INSERT INTO library (base, version, kind, title, year, description, date, content, checked_at)
                         VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                         ON CONFLICT(base) DO UPDATE SET version = excluded.version, kind = excluded.kind,
                             title = excluded.title, year = excluded.year, description = excluded.description,
                             date = excluded.date, content = excluded.content, checked_at = excluded.checked_at;""",
                      (base, version, index.kind, index.title, index.year, index.description, index.date,
                       index.to_json(), checked_at))

    def touch(self, base, checked_at):
        self._execute('UPDATE library SET checked_at = ? WHERE base = ?;', (checked_at, base))

    def get(self, base):
        return self._one('SELECT * FROM library WHERE base = ?;', (base,))

    def select_all(self):
        return self._all('SELECT * FROM library ORDER BY title COLLATE NOCASE;')

    def delete(self, base):
        cursor = self._execute('DELETE FROM library WHERE base = ?;', (base,))
        self._execute('DELETE FROM watched WHERE base = ?;', (base,))
        return cursor.rowcount


class WatchedModel(_Model):
    def select_base(self, base):
        """{(season, number): row}"""
        return {(row['season'], row['number']): row for row in self._all(
            'SELECT * FROM watched WHERE base = ?;', (base,))}

    def counts(self):
        """{base: number of episodes that are done}"""
        return {row['base']: row['n'] for row in self._all(
            'SELECT base, COUNT(*) AS n FROM watched WHERE done = 1 GROUP BY base;')}

    def set_done(self, base, season, number, done, updated_at):
        self._execute("""INSERT INTO watched (base, season, number, done, position, updated_at)
                         VALUES (?, ?, ?, ?, 0, ?)
                         ON CONFLICT(base, season, number) DO UPDATE SET done = excluded.done, position = 0,
                             updated_at = excluded.updated_at;""", (base, season, number, int(done), updated_at))

    def set_position(self, base, season, number, position, updated_at):
        self._execute("""INSERT INTO watched (base, season, number, done, position, updated_at)
                         VALUES (?, ?, ?, 0, ?, ?)
                         ON CONFLICT(base, season, number) DO UPDATE SET position = excluded.position,
                             updated_at = excluded.updated_at WHERE done = 0;""",
                      (base, season, number, position, updated_at))
