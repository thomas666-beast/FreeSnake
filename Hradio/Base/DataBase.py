"""
FCP API in Python created by James Axl 2018 (cleaned-up version).

For FCP documentation, see https://wiki.freenetproject.org/FCPv2

SQLite storage for radios and their tracks. Rows are sqlite3.Row objects,
so use row['name'] instead of row[1].
"""

import sqlite3
from pathlib import Path

from .Core import DB_FILENAME
from .Logger import LOGGER

PAGE_SIZE = 10

DB_SCHEMA = """
CREATE TABLE IF NOT EXISTS radio (
    identifier              TEXT PRIMARY KEY NOT NULL,
    name                    TEXT UNIQUE NOT NULL,
    path                    TEXT NOT NULL,
    size                    INTEGER NOT NULL,
    prv                     TEXT UNIQUE NOT NULL,
    pub                     TEXT UNIQUE NOT NULL,
    is_uploaded             INTEGER DEFAULT 0,
    description             TEXT NOT NULL DEFAULT 'N/A',
    version                 INTEGER NOT NULL DEFAULT 0,
    created_at              TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at              TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS track (
    id                      INTEGER PRIMARY KEY AUTOINCREMENT NOT NULL,
    name                    TEXT NOT NULL,
    metadata_content_type   TEXT NOT NULL,
    size                    INTEGER NOT NULL,
    chk                     TEXT NOT NULL,
    version                 INTEGER NOT NULL DEFAULT 0,
    is_uploaded             INTEGER DEFAULT 0,
    radio_id                TEXT NOT NULL,
    created_at              TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at              TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY(radio_id) REFERENCES radio(identifier) ON DELETE CASCADE ON UPDATE CASCADE
);
"""


def init_db_con(db_filename=DB_FILENAME):
    """Open the database, create missing tables and return the connection."""
    new_db = not Path(db_filename).exists()
    Path(db_filename).parent.mkdir(parents=True, exist_ok=True)

    con = sqlite3.connect(db_filename, check_same_thread=False)
    con.row_factory = sqlite3.Row
    con.execute('PRAGMA foreign_keys = ON')       # needed for ON DELETE CASCADE
    con.executescript(DB_SCHEMA)                   # IF NOT EXISTS: safe on every start
    if new_db:
        LOGGER.info('RADIO DATABASE HAS BEEN CREATED')
    return con


def dir_size(path_dir):
    """Total size in bytes of all files below path_dir."""
    return sum(f.stat().st_size for f in Path(path_dir).glob('**/*') if f.is_file())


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


class RadioModel(_Model):
    def insert(self, identifier, name, path_dir, prv, pub, version, description=''):
        self._execute("""INSERT INTO radio
                         (identifier, name, path, size, prv, pub, version, description)
                         VALUES (?, ?, ?, ?, ?, ?, ?, ?);""",
                      (identifier, name, str(path_dir), dir_size(path_dir),
                       prv, pub, version, description or 'N/A'))

    def update(self, path_dir, prv, pub, version, name, description=None):
        self._execute("""UPDATE radio
                         SET path = ?, prv = ?, pub = ?, version = ?, size = ?,
                             description = COALESCE(?, description),
                             updated_at = CURRENT_TIMESTAMP
                         WHERE name = ?;""",
                      (str(path_dir), prv, pub, version, dir_size(path_dir), description, name))

    def update_upload(self, identifier):
        self._execute('UPDATE radio SET is_uploaded = 1, updated_at = CURRENT_TIMESTAMP '
                      'WHERE identifier = ?;', (identifier,))

    def select_all(self, page=1):
        page = max(int(page), 1)
        return self._all('SELECT * FROM radio ORDER BY created_at, name LIMIT ? OFFSET ?;',
                         (PAGE_SIZE, (page - 1) * PAGE_SIZE))

    def delete(self, name):
        cursor = self._execute('DELETE FROM radio WHERE name = ?;', (name,))
        LOGGER.info('{0} HAS BEEN DELETED'.format(name))
        return cursor.rowcount                     # 0 when nothing matched

    def check_if_radio_exist(self, name):
        return self._one('SELECT * FROM radio WHERE name = ?;', (name,))

    def check_if_radio_uploaded(self, name):
        return self._one('SELECT * FROM radio WHERE name = ? AND is_uploaded = 1;', (name,))


class TrackModel(_Model):
    def insert(self, name, metadata_content_type, size, uri, identifier):
        self._execute("""INSERT INTO track (name, metadata_content_type, size, chk, radio_id)
                         VALUES (?, ?, ?, ?, ?);""",
                      (name, metadata_content_type, size, uri, identifier))

    def update_upload(self, chk, identifier=None):
        """Mark a track as uploaded. Give the radio identifier when the same CHK can
        belong to more than one radio."""
        if identifier is None:
            self._execute('UPDATE track SET is_uploaded = 1 WHERE chk = ?;', (chk,))
        else:
            self._execute('UPDATE track SET is_uploaded = 1 WHERE chk = ? AND radio_id = ?;',
                          (chk, identifier))

    def check_if_chk_exist(self, chk, identifier):
        return self._one('SELECT * FROM track WHERE chk = ? AND radio_id = ?;', (chk, identifier))

    def select_belong_to_radio(self, radio_id):
        return self._all('SELECT * FROM track WHERE radio_id = ?;', (radio_id,))

    def delete(self, name, radio_id):
        self._execute('DELETE FROM track WHERE name = ? AND radio_id = ?;', (name, radio_id))
        LOGGER.info('TRACK HAS BEEN DELETED')

    def delete_missing(self, radio_id, keep_chks):
        """Delete tracks of a radio whose CHK is not in keep_chks (removed or changed files)."""
        keep_chks = list(keep_chks)
        marks = ','.join('?' * len(keep_chks)) or "''"
        cursor = self._execute('DELETE FROM track WHERE radio_id = ? AND chk NOT IN ({0});'.format(marks),
                               [radio_id] + keep_chks)
        return cursor.rowcount
