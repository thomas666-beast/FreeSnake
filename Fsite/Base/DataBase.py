"""
FCP API in Python created by James Axl 2018 (cleaned-up version).

For FCP documentation, see https://wiki.freenetproject.org/FCPv2

SQLite storage for websites and their files. Rows are sqlite3.Row objects,
so use row['name'] instead of row[1].

Tables:
  website        one row per site
  file_manifest  files inserted with the manifest
  file_separate  files inserted on their own (CHK)
"""

import sqlite3
from pathlib import Path

from .Core import DB_FILENAME
from .Logger import LOGGER

PAGE_SIZE = 10

DB_SCHEMA = """
CREATE TABLE IF NOT EXISTS website (
    identifier              TEXT PRIMARY KEY NOT NULL,
    name                    TEXT UNIQUE NOT NULL,
    default_index           TEXT NOT NULL,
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

CREATE TABLE IF NOT EXISTS file_manifest (
    id                      INTEGER PRIMARY KEY AUTOINCREMENT NOT NULL,
    name                    TEXT NOT NULL,
    metadata_content_type   TEXT NOT NULL,
    size                    INTEGER NOT NULL,
    prv                     TEXT NOT NULL,
    pub                     TEXT NOT NULL,
    version                 INTEGER NOT NULL DEFAULT 0,
    is_uploaded             INTEGER DEFAULT 0,
    website_id              TEXT NOT NULL,
    created_at              TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at              TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY(website_id) REFERENCES website(identifier) ON DELETE CASCADE ON UPDATE CASCADE
);

CREATE TABLE IF NOT EXISTS file_separate (
    id                      INTEGER PRIMARY KEY AUTOINCREMENT NOT NULL,
    name                    TEXT NOT NULL,
    metadata_content_type   TEXT NOT NULL,
    size                    INTEGER NOT NULL,
    chk                     TEXT NOT NULL,
    is_uploaded             INTEGER DEFAULT 0,
    website_id              TEXT NOT NULL,
    created_at              TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at              TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY(website_id) REFERENCES website(identifier) ON DELETE CASCADE ON UPDATE CASCADE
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
        LOGGER.info('WEBSITE DATABASE HAS BEEN CREATED')
    return con


def dir_size(path_dir):
    """Total size in bytes of all files below path_dir."""
    return sum(f.stat().st_size for f in Path(path_dir).glob('**/*') if f.is_file())


def _marks(values):
    return ','.join('?' * len(values)) or "''"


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


class WebsiteModel(_Model):
    def insert(self, identifier, name_of_site, default_index, path_dir, prv, pub, version, description=''):
        self._execute("""INSERT INTO website
                         (identifier, name, default_index, path, size, prv, pub, version, description)
                         VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?);""",
                      (identifier, name_of_site, default_index, str(path_dir), dir_size(path_dir),
                       prv, pub, version, description or 'N/A'))

    def update(self, path_dir, prv, pub, version, default_index, name_of_site, description=None):
        self._execute("""UPDATE website
                         SET path = ?, prv = ?, pub = ?, version = ?, default_index = ?, size = ?,
                             description = COALESCE(?, description),
                             updated_at = CURRENT_TIMESTAMP
                         WHERE name = ?;""",
                      (str(path_dir), prv, pub, version, default_index, dir_size(path_dir),
                       description, name_of_site))

    def update_upload(self, identifier):
        self._execute('UPDATE website SET is_uploaded = 1, updated_at = CURRENT_TIMESTAMP '
                      'WHERE identifier = ?;', (identifier,))

    def select_all(self, page=1):
        page = max(int(page), 1)
        return self._all('SELECT * FROM website ORDER BY created_at, name LIMIT ? OFFSET ?;',
                         (PAGE_SIZE, (page - 1) * PAGE_SIZE))

    def delete(self, name_of_site):
        cursor = self._execute('DELETE FROM website WHERE name = ?;', (name_of_site,))
        LOGGER.info('{0} HAS BEEN DELETED'.format(name_of_site))
        return cursor.rowcount                     # 0 when nothing matched

    def check_if_website_exist(self, name_of_site):
        return self._one('SELECT * FROM website WHERE name = ?;', (name_of_site,))

    def check_if_website_uploaded(self, name_of_site):
        return self._one('SELECT * FROM website WHERE name = ? AND is_uploaded = 1;', (name_of_site,))


class ManifestModel(_Model):
    def insert(self, name, metadata_content_type, size, prv, pub, identifier, version):
        self._execute("""INSERT INTO file_manifest
                         (name, metadata_content_type, size, prv, pub, website_id, version)
                         VALUES (?, ?, ?, ?, ?, ?, ?);""",
                      (name, metadata_content_type, size, prv, pub, identifier, version))

    def update(self, identifier, name, version, size, metadata_content_type=None):
        self._execute("""UPDATE file_manifest
                         SET version = ?, size = ?, is_uploaded = 0,
                             metadata_content_type = COALESCE(?, metadata_content_type),
                             updated_at = CURRENT_TIMESTAMP
                         WHERE website_id = ? AND name = ?;""",
                      (version, size, metadata_content_type, identifier, name))

    def update_upload(self, identifier):
        """The manifest is inserted as one piece: mark all its files as uploaded."""
        self._execute('UPDATE file_manifest SET is_uploaded = 1 WHERE website_id = ?;', (identifier,))

    def check_if_manifest_exist(self, name, identifier):
        return self._one('SELECT * FROM file_manifest WHERE name = ? AND website_id = ?;',
                         (name, identifier))

    def select_belong_to_website(self, website_id):
        return self._all('SELECT * FROM file_manifest WHERE website_id = ?;', (website_id,))

    def delete(self, name, website_id):
        self._execute('DELETE FROM file_manifest WHERE name = ? AND website_id = ?;', (name, website_id))
        LOGGER.info('ORPHAN MANIFEST FILE HAS BEEN DELETED')

    def delete_missing(self, website_id, keep_names):
        """Delete rows of files that are no longer in the manifest."""
        keep_names = list(keep_names)
        cursor = self._execute('DELETE FROM file_manifest WHERE website_id = ? AND name NOT IN ({0});'
                               .format(_marks(keep_names)), [website_id] + keep_names)
        return cursor.rowcount


class SeparateModel(_Model):
    def insert(self, name, metadata_content_type, size, uri, identifier):
        self._execute("""INSERT INTO file_separate (name, metadata_content_type, size, chk, website_id)
                         VALUES (?, ?, ?, ?, ?);""",
                      (name, metadata_content_type, size, uri, identifier))

    def update_upload(self, chk, identifier=None):
        if identifier is None:
            self._execute('UPDATE file_separate SET is_uploaded = 1 WHERE chk = ?;', (chk,))
        else:
            self._execute('UPDATE file_separate SET is_uploaded = 1 WHERE chk = ? AND website_id = ?;',
                          (chk, identifier))

    def check_if_chk_exist(self, chk, identifier):
        return self._one('SELECT * FROM file_separate WHERE chk = ? AND website_id = ?;', (chk, identifier))

    def select_belong_to_website(self, website_id):
        return self._all('SELECT * FROM file_separate WHERE website_id = ?;', (website_id,))

    def delete(self, name, website_id):
        self._execute('DELETE FROM file_separate WHERE name = ? AND website_id = ?;', (name, website_id))
        LOGGER.info('ORPHAN SEPARATE FILE HAS BEEN DELETED')

    def delete_missing(self, website_id, keep_chks):
        """Delete rows of files that were removed or changed (their CHK is not in keep_chks)."""
        keep_chks = list(keep_chks)
        cursor = self._execute('DELETE FROM file_separate WHERE website_id = ? AND chk NOT IN ({0});'
                               .format(_marks(keep_chks)), [website_id] + keep_chks)
        return cursor.rowcount
