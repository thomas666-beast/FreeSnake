"""
FCP API in Python created by James Axl 2018 (cleaned-up version).

For FCP documentation, see https://wiki.freenetproject.org/FCPv2

SQLite storage. Rows are sqlite3.Row objects, so use row['name'] instead of row[1].

Tables:
  setting  your settings and the keys of your backup
  folder   the folders of your vault (they exist only here; folder 0 is the top)
  item     the files of your vault: name, link, where the original is, how it was when last checked
"""

import sqlite3
from pathlib import Path

from .Core import DB_FILENAME
from .Logger import LOGGER
from .Protocol import DriveError, now_iso, unique_name

DB_SCHEMA = """
CREATE TABLE IF NOT EXISTS setting (
    key                     TEXT PRIMARY KEY NOT NULL,
    value                   TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS folder (
    id                      INTEGER PRIMARY KEY AUTOINCREMENT NOT NULL,
    parent_id               INTEGER NOT NULL DEFAULT 0,
    name                    TEXT NOT NULL,
    created_at              TEXT NOT NULL,
    UNIQUE (parent_id, name)
);

CREATE TABLE IF NOT EXISTS item (
    id                      INTEGER PRIMARY KEY AUTOINCREMENT NOT NULL,
    folder_id               INTEGER NOT NULL DEFAULT 0,
    name                    TEXT NOT NULL,
    size                    INTEGER NOT NULL DEFAULT 0,
    mime                    TEXT NOT NULL DEFAULT '',
    uri                     TEXT NOT NULL DEFAULT '',
    sha256                  TEXT NOT NULL DEFAULT '',
    source_path             TEXT NOT NULL DEFAULT '',
    origin                  TEXT NOT NULL DEFAULT 'mine' CHECK (origin IN ('mine', 'shared')),
    state                   TEXT NOT NULL DEFAULT 'new'
                                CHECK (state IN ('new', 'uploading', 'uploaded', 'failed', 'interrupted')),
    progress                REAL NOT NULL DEFAULT 0,
    note                    TEXT NOT NULL DEFAULT '',
    created_at              TEXT NOT NULL,
    uploaded_at             TEXT,
    last_check              TEXT,
    health                  TEXT NOT NULL DEFAULT 'unknown'
                                CHECK (health IN ('unknown', 'fresh', 'ok', 'likely', 'missing')),
    health_note             TEXT NOT NULL DEFAULT '',
    last_repair             TEXT,
    UNIQUE (folder_id, name)
);

CREATE INDEX IF NOT EXISTS item_by_uri ON item (uri);
CREATE INDEX IF NOT EXISTS item_by_folder ON item (folder_id);
"""


def _casefold(value):
    return str(value).casefold() if value is not None else ''


def init_db_con(db_filename=DB_FILENAME):
    """Open the database, create missing tables and return the connection."""
    new_db = not Path(db_filename).exists()
    Path(db_filename).parent.mkdir(parents=True, exist_ok=True)

    con = sqlite3.connect(db_filename, check_same_thread=False, timeout=10)
    con.row_factory = sqlite3.Row
    con.create_function('casefold', 1, _casefold, deterministic=True)
    con.execute('PRAGMA foreign_keys = ON')
    con.execute('PRAGMA journal_mode = WAL')           # the window reads while the workers write
    con.executescript(DB_SCHEMA)
    if new_db:
        LOGGER.info('DRIVE DATABASE HAS BEEN CREATED')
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


class SettingModel(_Model):
    def get(self, key, default=None):
        row = self._one('SELECT value FROM setting WHERE key = ?;', (key,))
        return row['value'] if row else default

    def set(self, key, value):
        self._execute('INSERT INTO setting (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value;',
                      (key, str(value)))


class FolderModel(_Model):
    def get(self, folder_id):
        return self._one('SELECT * FROM folder WHERE id = ?;', (folder_id,))

    def children(self, parent_id):
        return self._all('SELECT * FROM folder WHERE parent_id = ? ORDER BY name COLLATE NOCASE;', (parent_id,))

    def all(self):
        return self._all('SELECT * FROM folder ORDER BY name COLLATE NOCASE;')

    def find(self, parent_id, name):
        return self._one('SELECT * FROM folder WHERE parent_id = ? AND name = ? COLLATE NOCASE;', (parent_id, name))

    def create(self, parent_id, name):
        """A new folder; returns its row. An existing folder of that name is an error."""
        if parent_id != 0 and not self.get(parent_id):
            raise DriveError('unknown folder')
        if self.find(parent_id, name):
            raise DriveError('there already is a folder called "{0}" here'.format(name))
        self._execute('INSERT INTO folder (parent_id, name, created_at) VALUES (?, ?, ?);', (parent_id, name, now_iso()))
        return self.find(parent_id, name)

    def ensure(self, parent_id, name):
        """The folder of that name, made when it is not there."""
        return self.find(parent_id, name) or self.create(parent_id, name)

    def rename(self, folder_id, name):
        row = self.get(folder_id)
        if not row:
            raise DriveError('unknown folder')
        other = self.find(row['parent_id'], name)
        if other and other['id'] != folder_id:
            raise DriveError('there already is a folder called "{0}" here'.format(name))
        self._execute('UPDATE folder SET name = ? WHERE id = ?;', (name, folder_id))

    def ancestors(self, folder_id):
        """[the folder itself, its parent, ..., ] (ids), the top is not included."""
        chain = []
        while folder_id and folder_id not in chain:
            chain.append(folder_id)
            row = self.get(folder_id)
            folder_id = row['parent_id'] if row else 0
        return chain

    def move(self, folder_id, new_parent):
        row = self.get(folder_id)
        if not row:
            raise DriveError('unknown folder')
        if new_parent != 0 and not self.get(new_parent):
            raise DriveError('unknown folder')
        if new_parent in self.descendants(folder_id) | {folder_id}:
            raise DriveError('a folder can not be moved into itself')
        other = self.find(new_parent, row['name'])
        if other and other['id'] != folder_id:
            raise DriveError('there already is a folder called "{0}" there'.format(row['name']))
        self._execute('UPDATE folder SET parent_id = ? WHERE id = ?;', (new_parent, folder_id))

    def descendants(self, folder_id):
        found, todo = set(), [folder_id]
        while todo:
            for child in self.children(todo.pop()):
                if child['id'] not in found:
                    found.add(child['id'])
                    todo.append(child['id'])
        return found

    def path(self, folder_id):
        """'Photos/2026' for a folder id ('' for the top)."""
        names = []
        for ancestor in self.ancestors(folder_id):
            row = self.get(ancestor)
            if row:
                names.append(row['name'])
        return '/'.join(reversed(names))

    def delete_tree(self, folder_id):
        """Remove the folder, the folders in it and their files from the vault (not from the network).
        Returns (folders, items)."""
        ids = self.descendants(folder_id) | {folder_id}
        marks = ','.join('?' * len(ids))
        with self.db_con:
            items = self.db_con.execute('DELETE FROM item WHERE folder_id IN ({0});'.format(marks), tuple(ids)).rowcount
            folders = self.db_con.execute('DELETE FROM folder WHERE id IN ({0});'.format(marks), tuple(ids)).rowcount
        return folders, items


class ItemModel(_Model):
    COLUMNS = ('i.*, COALESCE(f.name, \'\') AS folder_name')

    def _select(self, where='', params=(), tail=''):
        return self._all('SELECT {0} FROM item i LEFT JOIN folder f ON f.id = i.folder_id {1} {2};'.format(
            self.COLUMNS, where, tail), params)

    def get(self, item_id):
        rows = self._select('WHERE i.id = ?', (item_id,))
        return rows[0] if rows else None

    def names_in(self, folder_id):
        return [row['name'] for row in self._all('SELECT name FROM item WHERE folder_id = ?;', (folder_id,))]

    def create(self, folder_id, name, size=0, mime='', uri='', sha256='', source_path='', origin='mine', state='new'):
        """A new item; the name is made unique in the folder. Returns its id."""
        name = unique_name(name, self.names_in(folder_id))
        cursor = self._execute(
            'INSERT INTO item (folder_id, name, size, mime, uri, sha256, source_path, origin, state, created_at) '
            'VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?);',
            (folder_id, name, size, mime, uri, sha256, source_path, origin, state, now_iso()))
        return cursor.lastrowid

    def in_folder(self, folder_id):
        return self._select('WHERE i.folder_id = ?', (folder_id,), 'ORDER BY i.name COLLATE NOCASE')

    def in_tree(self, folder_ids):
        ids = tuple(folder_ids)
        return self._select('WHERE i.folder_id IN ({0})'.format(','.join('?' * len(ids))), ids, 'ORDER BY i.id')

    def all(self):
        return self._select('', (), 'ORDER BY i.id')

    def search(self, text, limit=1000):
        """Items whose name, folder or note contain every word (case does not matter)."""
        where, params = [], []
        for word in text.split():
            where.append("instr(casefold(i.name || ' ' || COALESCE(f.name, '') || ' ' || i.note || ' ' || i.mime), ?) > 0")
            params.append(word.casefold())
        return self._select('WHERE ' + ' AND '.join(where) if where else '', params,
                            'ORDER BY i.name COLLATE NOCASE LIMIT {0}'.format(int(limit)))

    def with_uri(self, uri, exclude_id=None):
        return self._select('WHERE i.uri = ? AND i.id != ? AND i.state = ?', (uri, exclude_id or 0, 'uploaded'))

    def due_for_check(self, before_iso, limit=50):
        """Uploaded items that were never checked or not since `before_iso`, the oldest first."""
        return self._select("WHERE i.state = 'uploaded' AND i.uri != '' AND (i.last_check IS NULL OR i.last_check < ?)",
                            (before_iso,), 'ORDER BY COALESCE(i.last_check, \'\') LIMIT {0}'.format(int(limit)))

    def update(self, item_id, **fields):
        allowed = {'name', 'folder_id', 'size', 'mime', 'uri', 'sha256', 'source_path', 'origin', 'state', 'progress',
                   'note', 'uploaded_at', 'last_check', 'health', 'health_note', 'last_repair'}
        unknown = set(fields) - allowed
        if unknown:
            raise ValueError('unknown fields: {0}'.format(', '.join(sorted(unknown))))
        if not fields:
            return
        self._execute('UPDATE item SET {0} WHERE id = ?;'.format(', '.join('{0} = ?'.format(key) for key in fields)),
                      tuple(fields.values()) + (item_id,))

    def delete(self, item_id):
        return self._execute('DELETE FROM item WHERE id = ?;', (item_id,)).rowcount

    def fail_unfinished(self):
        """Uploads that were running when the program ended."""
        return self._execute("UPDATE item SET state = 'interrupted' WHERE state = 'uploading';").rowcount

    def stats(self):
        row = self._one("SELECT COUNT(*) AS n, COALESCE(SUM(size), 0) AS size, "
                        "SUM(CASE WHEN state = 'uploaded' THEN 1 ELSE 0 END) AS uploaded, "
                        "SUM(CASE WHEN state IN ('failed', 'interrupted') THEN 1 ELSE 0 END) AS failed, "
                        "SUM(CASE WHEN state = 'uploaded' AND health = 'missing' THEN 1 ELSE 0 END) AS missing, "
                        "SUM(CASE WHEN state = 'uploaded' AND last_check IS NULL AND health != 'fresh' THEN 1 ELSE 0 END) AS unchecked "
                        "FROM item;")
        return {key: row[key] or 0 for key in row.keys()}
