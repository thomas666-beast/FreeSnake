"""
FCP API in Python created by James Axl 2018 (cleaned-up version).

For FCP documentation, see https://wiki.freenetproject.org/FCPv2

Drive: a vault of files in Hyphanet, with folders, search, sharing, checks and repair.

    drive = Drive()
    ids = drive.add_files(['/home/me/report.pdf'], folder_id=0)      # only in your list, nothing is sent yet
    drive.upload(ids[0])                                              # inserts it; the link is in the item
    drive.check(ids[0], 'quick')                                      # is it still there?
    drive.repair(ids[0])                                              # put it there again from your copy
    code = drive.make_share_code(item_ids=ids)                        # "hdrive1:..." for a friend
    drive.import_share(code)                                          # the friend's side
    key = drive.backup_index('a long passphrase')                     # the list of your files, encrypted, in the network

IMPORTANT: Hyphanet does not promise to keep a file. Data that nobody asks for fades away. That is why the
vault checks files and puts them there again. Removing a file from the vault removes it from YOUR LIST only:
nothing can be deleted from the network.
"""

import hashlib
import mimetypes
import os
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .Core import TEMP_DIR, Core
from .DataBase import FolderModel, ItemModel, SettingModel, init_db_con
from .Logger import LOGGER
from .Protocol import (HEALTH_TEXT, MAX_BLOB_BYTES, SHARE_PREFIX, ConnectionLost, DriveError, chk_base, clean_name,
                       clean_path, decrypt_index, encrypt_index, file_link, index_uri, is_private_ssk, now_iso,
                       now_utc, pack_key, pack_pointer, pack_share, share_blob, ssk_base, unique_name, unpack_key,
                       unpack_pointer, unpack_share, unpack_share_bytes)

SHARED_FOLDER = 'Shared with me'
QUICK_MAX_SIZE = 1024               # bytes: the quick check asks for this much only
QUICK_TIMEOUT = 180                 # seconds for the answer of a quick check
QUICK_RETRIES = 2                   # tries per block in a quick check (0 gave "not found" for files that are there)
CHECK_GRACE = 6 * 3600              # seconds after an upload before the automatic check looks at a file
YOUNG_AGE = 24 * 3600               # a quick check of a file younger than this never says "missing": new data needs time
KEY_TIMEOUT_BASE = 180              # seconds to compute the key of a file ... + size / KEY_SPEED
KEY_SPEED = 5 * 1000 * 1000         # bytes per second that the node needs, at least
FULL_TIMEOUT_BASE = 900             # seconds for a full check ... + size / FULL_SPEED
FULL_SPEED = 30 * 1000              # bytes per second that a download needs, at least
INSERT_MAX_SECONDS = 72 * 3600      # an insert that runs longer than this is given up
BLOB_PUT_TIMEOUT = 900
BLOB_GET_TIMEOUT = 600
POINTER_TIMEOUT = 300
PROBE_TIMEOUT = 60                  # seconds to wait for "there is no newer backup"
MAX_COLLISIONS = 20
MAX_PROBES = 20
MAX_ADD = 20000                     # files that one "add folder" may bring in
HASH_BLOCK = 1024 * 1024


class Cancelled(DriveError):
    """The user stopped it."""


class Collision(DriveError):
    """The insert met different data at the same key."""


def guess_mime(path):
    return mimetypes.guess_type(str(path))[0] or ''


class Drive(object):
    def __init__(self, core=None, connect=True, db_filename=None, temp_dir=None):
        self.core = core or Core()
        if connect and not self.core.is_connected:
            self.core.connect_to_node()

        self.temp_dir = Path(temp_dir or TEMP_DIR)
        self.db_con = init_db_con(db_filename) if db_filename else init_db_con()
        self.settings = SettingModel(self.db_con)
        self.folders = FolderModel(self.db_con)
        self.items = ItemModel(self.db_con)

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

    def recover(self):
        """Call it ONCE when the program starts: uploads that were running when it ended are marked as
        interrupted (Retry sends them again)."""
        count = self.items.fail_unfinished()
        if count:
            LOGGER.warning('%d unfinished upload(s) marked as interrupted', count)
        return count

    # ---- the node ---------------------------------------------------------
    def _require_connection(self):
        if not self.core.is_connected:
            raise ConnectionLost('not connected to the node')

    def _wait(self, job, timeout=None, cancel=None):
        """job.wait() in slices of one second, so a lost connection and a click on Cancel are noticed at once.
        timeout None: wait as long as it takes. Raises TimeoutError, Cancelled or ConnectionLost."""
        end = None if timeout is None else time.monotonic() + timeout
        while True:
            self._require_connection()
            if cancel is not None and cancel.is_set():
                job.cancel()
                raise Cancelled('stopped')
            try:
                return job.wait(1.0 if end is None else max(min(1.0, end - time.monotonic()), 0.05))
            except TimeoutError:
                if end is not None and time.monotonic() >= end:
                    raise

    @staticmethod
    def _describe(result):
        if isinstance(result, dict):
            text = result.get('CodeDescription') or result.get('header') or 'no answer from the node'
            extra = result.get('ExtraDescription')
            return '{0} ({1})'.format(text, extra) if extra else str(text)
        return ''

    @staticmethod
    def _progress_callback(on_progress):
        def callback(header, payload):
            if header == 'SimpleProgress' and on_progress is not None:
                try:
                    required, done = int(payload.get('Required', 0)), int(payload.get('Succeeded', 0))
                except (TypeError, ValueError):
                    return
                if required > 0:
                    on_progress(min(done * 100.0 / required, 100.0))
        return callback

    def _put_data(self, uri, data, timeout):
        job = self.node_request.put_data(uri=uri, data=data, global_queue=True,
                                         metadata_content_type='application/octet-stream',
                                         dont_compress=True, real_time_flag=True, priority_class=1)
        try:
            result = self._wait(job, timeout)
        except TimeoutError:
            job.cancel()
            raise DriveError('the node did not answer in time, nothing was sent') from None
        if not isinstance(result, dict) or result.get('header') != 'PutSuccessful':
            description = self._describe(result) or 'no answer from the node'
            if 'collid' in description.lower():
                raise Collision(description)
            raise DriveError('could not send: {0}'.format(description))
        return result

    def _try_get(self, uri, max_size, timeout, retries=0, cancel=None):
        """(bytes, '') or (None, why the node says it is not there). TimeoutError: no answer."""
        job = self.node_request.get_data(uri=uri, max_size=max_size, max_retries=retries, priority_class=1, global_queue=True)
        try:
            result = self._wait(job, timeout, cancel)
        except TimeoutError:
            job.cancel()
            raise
        if isinstance(result, dict):
            return None, self._describe(result)
        return bytes(result[0]), ''

    def _get_data(self, uri, max_size, timeout, retries=0, cancel=None):
        """The bytes at the address, or None when the node says it is not there. TimeoutError: no answer."""
        return self._try_get(uri, max_size, timeout, retries, cancel)[0]

    # ---- folders ----------------------------------------------------------
    def create_folder(self, parent_id, name):
        name = clean_name(name, '')
        if not name:
            raise DriveError('the name of the folder must not be empty')
        return self.folders.create(parent_id, name)

    def rename_folder(self, folder_id, name):
        name = clean_name(name, '')
        if not name:
            raise DriveError('the name must not be empty')
        self.folders.rename(folder_id, name)

    def move_folder(self, folder_id, new_parent):
        self.folders.move(folder_id, new_parent)

    def delete_folder(self, folder_id):
        """Removes the folder and everything in it from YOUR LIST. Returns (folders, items)."""
        return self.folders.delete_tree(folder_id)

    def ensure_path(self, parent_id, parts):
        for part in parts:
            parent_id = self.folders.ensure(parent_id, part)['id']
        return parent_id

    # ---- adding files -----------------------------------------------------
    def add_files(self, paths, folder_id=0):
        """Put files into the list (nothing is sent). Returns the ids of the new items."""
        ids = []
        for path in paths:
            path = Path(path)
            if not path.is_file() or path.is_symlink():
                LOGGER.warning('%s is not a file, skipped', path)
                continue
            try:
                size = path.stat().st_size
            except OSError as error:
                LOGGER.warning('%s: %s', path, error)
                continue
            ids.append(self.items.create(folder_id, clean_name(path.name), size, guess_mime(path), source_path=str(path.resolve())))
        return ids

    def add_folder(self, path, folder_id=0):
        """Put a folder with everything in it into the list as folders and files. Returns (ids, skipped)."""
        root = Path(path)
        if not root.is_dir():
            raise DriveError('{0} is not a folder'.format(root))
        top = self.folders.ensure(folder_id, clean_name(root.name))['id']
        ids, skipped = [], 0
        for dirpath, dirnames, filenames in os.walk(str(root), followlinks=False):
            dirnames.sort()
            relative = Path(dirpath).relative_to(root).parts
            here = self.ensure_path(top, [clean_name(part) for part in relative])
            for filename in sorted(filenames):
                full = Path(dirpath) / filename
                if full.is_symlink() or not full.is_file():
                    skipped += 1
                    continue
                if len(ids) >= MAX_ADD:
                    raise DriveError('more than {0} files: add the folder in parts'.format(MAX_ADD))
                try:
                    size = full.stat().st_size
                except OSError:
                    skipped += 1
                    continue
                ids.append(self.items.create(here, clean_name(filename), size, guess_mime(full), source_path=str(full.resolve())))
        return ids, skipped

    def rename_item(self, item_id, name):
        row = self.items.get(item_id)
        if not row:
            raise DriveError('unknown file')
        name = clean_name(name, '')
        if not name:
            raise DriveError('the name must not be empty')
        taken = [n for n in self.items.names_in(row['folder_id']) if n != row['name']]
        self.items.update(item_id, name=unique_name(name, taken))

    def move_items(self, item_ids, folder_id):
        if folder_id != 0 and not self.folders.get(folder_id):
            raise DriveError('unknown folder')
        for item_id in item_ids:
            row = self.items.get(item_id)
            if row and row['folder_id'] != folder_id:
                self.items.update(item_id, folder_id=folder_id, name=unique_name(row['name'], self.items.names_in(folder_id)))

    def set_note(self, item_id, note):
        self.items.update(item_id, note=str(note).strip()[:500])

    def remove_items(self, item_ids):
        """Removes files from YOUR LIST. They stay in the network until it forgets them."""
        return sum(self.items.delete(item_id) for item_id in item_ids)

    # ---- upload -----------------------------------------------------------
    @staticmethod
    def file_hash(path, cancel=None, on_progress=None):
        digest, done = hashlib.sha256(), 0
        total = max(os.path.getsize(str(path)), 1)
        with open(str(path), 'rb') as handle:
            while True:
                block = handle.read(HASH_BLOCK)
                if not block:
                    break
                digest.update(block)
                done += len(block)
                if cancel is not None and cancel.is_set():
                    raise Cancelled('stopped')
                if on_progress is not None:
                    on_progress(done * 100.0 / total)
        return digest.hexdigest()

    def _key_of(self, path, size, cancel):
        """The CHK of a file, computed by the node without sending anything."""
        job = self.node_request.put_file(uri='CHK@', file_path=str(path), global_queue=True, get_chk_only=True)
        try:
            result = self._wait(job, KEY_TIMEOUT_BASE + size / KEY_SPEED, cancel)
        except TimeoutError:
            job.cancel()
            raise DriveError('the node did not make the key of the file in time') from None
        if not isinstance(result, dict) or result.get('header') != 'PutSuccessful' or not result.get('URI'):
            raise DriveError('the node could not make the key: {0}'.format(self._describe(result)))
        return chk_base(result['URI'])

    def _insert_file(self, path, on_progress, cancel):
        job = self.node_request.put_file(callback=self._progress_callback(on_progress), uri='CHK@', file_path=str(path),
                                         global_queue=True)
        try:
            result = self._wait(job, INSERT_MAX_SECONDS, cancel)
        except TimeoutError:
            job.cancel()
            raise DriveError('the insert took more than {0} hours and was given up'.format(INSERT_MAX_SECONDS // 3600)) from None
        if not isinstance(result, dict) or result.get('header') != 'PutSuccessful':
            raise DriveError('the insert failed: {0}'.format(self._describe(result)))
        return chk_base(result['URI'])

    def upload(self, item_id, progress=None, cancel=None):
        """Insert a file into Hyphanet. progress(percent, text) is called from several threads.
        Raises Cancelled, ConnectionLost or DriveError; the item then shows "interrupted" or "failed" and
        can be tried again."""
        row = self.items.get(item_id)
        if row is None or row['origin'] != 'mine':
            raise DriveError('unknown file')
        if row['state'] == 'uploaded':
            return row

        last = [-10.0]

        def report(percent, text):
            if percent - last[0] >= 5 or percent >= 100:        # the window shows this from the database
                last[0] = percent
                self.items.update(item_id, progress=round(percent, 1))
            if progress is not None:
                progress(percent, text)

        path = Path(row['source_path'])
        try:
            self._require_connection()
            if not path.is_file():
                raise DriveError('the original file is gone: {0}'.format(path))
            self.items.update(item_id, state='uploading', progress=0, health_note='')
            size = path.stat().st_size
            report(0, 'reading')
            sha = self.file_hash(path, cancel, lambda percent: report(percent * 0.2, 'reading'))
            mime = guess_mime(path)
            try:
                import magic
                mime = magic.from_file(str(path), mime=True) or mime
            except Exception:                                    # python-magic is only a better guess
                pass
            self.items.update(item_id, size=size, sha256=sha, mime=mime)

            report(20, 'making the key')
            uri = self._key_of(path, size, cancel)
            self.items.update(item_id, uri=uri)
            twin = self.items.with_uri(uri, item_id)
            if twin:
                self.items.update(item_id, state='uploaded', progress=100, uploaded_at=now_iso(), health='unknown',
                                  health_note='same content as "{0}", already in the network'.format(twin[0]['name']))
                LOGGER.info('%s has the key of %s: nothing to send', row['name'], twin[0]['name'])
                return self.items.get(item_id)

            report(25, 'inserting')
            final = self._insert_file(path, lambda percent: report(25 + percent * 0.75, 'inserting'), cancel)
            if final != uri:
                LOGGER.warning('%s: the key changed from %s to %s', row['name'], uri, final)
            self.items.update(item_id, uri=final, state='uploaded', progress=100, uploaded_at=now_iso(),
                              health='fresh', health_note='', last_check=None)
            LOGGER.info('FILE %s IS INSERTED', row['name'])
            report(100, 'done')
        except Cancelled:
            self.items.update(item_id, state='interrupted', health_note='stopped by you')
            raise
        except ConnectionLost:
            self.items.update(item_id, state='interrupted', health_note='the connection to the node was lost')
            raise
        except DriveError as error:
            self.items.update(item_id, state='failed', health_note=str(error)[:300])
            raise
        except OSError as error:
            self.items.update(item_id, state='failed', health_note=str(error)[:300])
            raise DriveError(str(error)) from None
        return self.items.get(item_id)

    # ---- download ---------------------------------------------------------
    def download(self, item_id, dest_dir, progress=None, cancel=None):
        """Fetch a file into a folder. Returns (path, verified): verified is True when the content matches
        the fingerprint that the vault knows, None when there is no fingerprint (a file from a share)."""
        row = self.items.get(item_id)
        if row is None or not row['uri']:
            raise DriveError('this file has no link')
        self._require_connection()
        directory = Path(dest_dir)
        if not directory.is_dir():
            raise DriveError('{0} is not a folder'.format(directory))
        name = unique_name(clean_name(row['name']), [entry.name for entry in directory.iterdir()])
        target = directory / name
        path = self._fetch_to(row['uri'], target, row['size'], progress, cancel, timeout=None)
        if row['sha256']:
            if self.file_hash(path, cancel) != row['sha256']:
                path.unlink()
                raise DriveError('the file that arrived is not the file that was inserted (fingerprint differs); it was removed')
            return path, True
        return path, None

    def _fetch_to(self, uri, target, size, progress, cancel, timeout):
        def on_progress(percent):
            if progress is not None:
                progress(percent, 'downloading')

        try:
            job = self.node_request.get_file(callback=self._progress_callback(on_progress), uri=chk_base(uri),
                                             filename=str(target), global_queue=True)
        except Exception as error:                              # for example: the node can not write there (DDA)
            if isinstance(error, DriveError):
                raise
            raise DriveError('could not start the download: {0}'.format(error)) from None
        try:
            result = self._wait(job, timeout, cancel)
        except TimeoutError:
            job.cancel()
            raise
        except Cancelled:
            self._remove_partial(target)
            raise
        if isinstance(result, dict):
            self._remove_partial(target)
            raise DriveError('could not download: {0}'.format(self._describe(result)))
        if not target.is_file():
            raise DriveError('the node said it was done, but {0} is not there'.format(target))
        return target

    @staticmethod
    def _remove_partial(target):
        try:
            Path(target).unlink()
        except OSError:
            pass

    # ---- check and repair -------------------------------------------------
    def check(self, item_id, mode='quick', progress=None, cancel=None):
        """Is the file still in the network? mode 'quick': asks for the first block only (fast; "start found"
        does not prove that all of the file is there). mode 'full': downloads all of it into a temporary file
        and compares the fingerprint (slow, accurate; fetching also helps the network to heal the file).
        Returns the item. A node that does not answer in time changes nothing."""
        row = self.items.get(item_id)
        if row is None or not row['uri'] or row['state'] != 'uploaded':
            raise DriveError('this file is not in the network yet')
        self._require_connection()
        mode = 'full' if mode == 'full' else 'quick'
        if mode == 'quick':
            health, note = self._young_missing(row, *self._quick(row, cancel))
        else:
            health, note = self._full(row, progress, cancel)
        changes = {'last_check': now_iso(), 'health_note': note}
        if health:
            changes['health'] = health
        self.items.update(item_id, **changes)
        LOGGER.info('CHECK %s (%s): %s %s', row['name'], mode, health or 'unchanged', note)
        return self.items.get(item_id)

    def _quick(self, row, cancel):
        try:
            data, why = self._try_get(chk_base(row['uri']), QUICK_MAX_SIZE, QUICK_TIMEOUT, QUICK_RETRIES, cancel)
        except TimeoutError:
            return None, 'no answer in {0} seconds, try again later'.format(QUICK_TIMEOUT)
        if data is not None:
            if not row['size'] or len(data) >= row['size']:
                return 'ok', 'all of it was found'
            return 'likely', 'the start of the file was found'
        return self._classify_failure(why or 'not found')

    @staticmethod
    def _age(iso):
        """Seconds since an ISO date (None when there is no usable date)."""
        try:
            moment = datetime.fromisoformat(str(iso))
        except (TypeError, ValueError):
            return None
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=timezone.utc)
        return (datetime.now(timezone.utc) - moment).total_seconds()

    def _young_missing(self, row, health, note):
        """A file that was inserted a short time ago is not "missing" when the first look fails: the new data
        still has to spread through the network (and the node does not keep the blocks it inserted)."""
        if health != 'missing':
            return health, note
        age = self._age(row['uploaded_at'])
        if age is None or age >= YOUNG_AGE or age < 0:
            return health, note
        return 'fresh', 'not fetchable yet: it was inserted {0} minutes ago and new data needs time to spread. ' \
                        'The node said: {1}'.format(int(age // 60), note)

    @staticmethod
    def _classify_failure(description):
        """(health, note) from what the node answered when it could not find the file."""
        lowered = description.lower()
        if 'too big' in lowered or 'too_big' in lowered:
            return 'likely', 'the start of the file was found (it is bigger than the quick test)'
        if 'recently failed' in lowered:
            return None, 'the node remembers a recent failure; try again in half an hour'
        return 'missing', description

    def _full(self, row, progress, cancel):
        self.temp_dir.mkdir(parents=True, exist_ok=True)
        target = self.temp_dir / 'check-{0}'.format(uuid.uuid4().hex)
        timeout = min(FULL_TIMEOUT_BASE + (row['size'] or 0) / FULL_SPEED, 24 * 3600)
        try:
            self._fetch_to(row['uri'], target, row['size'], progress, cancel, timeout)
            if row['sha256'] and self.file_hash(target, cancel) != row['sha256']:
                return 'missing', 'the content that was fetched differs from what was inserted'
            return 'ok', 'all of it was fetched'
        except TimeoutError:
            return None, 'not all of it arrived in time (the network is slow, or part of it is gone)'
        except DriveError as error:
            if isinstance(error, (Cancelled, ConnectionLost)):
                raise
            text = str(error).replace('could not download: ', '')
            if 'recently failed' in text.lower():
                return None, 'the node remembers a recent failure; try again in half an hour'
            return 'missing', text
        finally:
            self._remove_partial(target)

    def repair(self, item_id, progress=None, cancel=None):
        """Put the file there again. From your original when you still have it (the fingerprint must match);
        otherwise by fetching it (which also heals it) when parts of it are still there."""
        row = self.items.get(item_id)
        if row is None or not row['uri'] or row['state'] != 'uploaded':
            raise DriveError('this file is not in the network yet')
        self._require_connection()
        source = Path(row['source_path']) if row['source_path'] else None
        if row['origin'] == 'mine' and source and source.is_file() and (not row['sha256'] or self.file_hash(source, cancel) == row['sha256']):
            def report(percent):
                if progress is not None:
                    progress(percent, 'inserting again')
            final = self._insert_file(source, report, cancel)
            note = 'inserted again from your original'
            if final != chk_base(row['uri']):
                note = 'inserted again, BUT THE LINK CHANGED: the old link may not work'
                LOGGER.warning('%s: the key changed from %s to %s', row['name'], row['uri'], final)
            self.items.update(item_id, uri=final, health='fresh', health_note=note, last_repair=now_iso(), last_check=None)
            return self.items.get(item_id)
        health, note = self._full(row, progress, cancel)
        if health == 'ok':
            self.items.update(item_id, health='ok', health_note='no original, but all of it was fetched, which heals it',
                              last_repair=now_iso(), last_check=now_iso())
            return self.items.get(item_id)
        self.items.update(item_id, health=health or row['health'], health_note=note, last_check=now_iso())
        raise DriveError('can not repair: {0}. {1}'.format(
            'the original file is not there (or is not the same any more)' if row['origin'] == 'mine' else 'this file came from a share, you have no copy',
            note))

    def due_for_check(self, days, limit=50):
        """Uploaded files that were not checked for `days` days (or never), the oldest first. Files that were
        uploaded less than CHECK_GRACE seconds ago are left out."""
        before = (now_utc() - timedelta(days=days)).isoformat()
        ready = []
        for entry in self.items.due_for_check(before, limit + 500):
            try:
                age = self._age(entry['uploaded_at'])
            except (TypeError, IndexError, KeyError):
                age = None
            if age is None or age >= CHECK_GRACE:               # files that were just uploaded wait a few hours
                ready.append(entry)
        return ready[:limit]

    # ---- search and read ---------------------------------------------------
    def search(self, text, limit=1000):
        return self.items.search(text, limit)

    def folder_path(self, folder_id):
        return self.folders.path(folder_id)

    def stats(self):
        return self.items.stats()

    # ---- share ------------------------------------------------------------
    def _share_items(self, item_ids=None, folder_id=None):
        """[(path, uri, size)] of what is uploaded, and the number of files that are not (skipped)."""
        rows, base = [], ''
        if folder_id is not None:
            ids = self.folders.descendants(folder_id) | {folder_id}
            rows = self.items.in_tree(ids)
            base_row = self.folders.get(folder_id)
            parent_path = self.folders.path(base_row['parent_id']) if base_row else ''
            base = parent_path
        else:
            rows = [self.items.get(item_id) for item_id in (item_ids or [])]
        out, skipped = [], 0
        for row in rows:
            if row is None:
                continue
            if row['state'] != 'uploaded' or not row['uri']:
                skipped += 1
                continue
            folder = self.folders.path(row['folder_id'])
            if base and folder.startswith(base + '/'):
                folder = folder[len(base) + 1:]
            elif base and folder == base:
                folder = ''
            out.append(('/'.join(part for part in (folder, row['name']) if part), row['uri'], row['size']))
        return out, skipped

    def make_share_code(self, item_ids=None, folder_id=None, name=None):
        """The text to give to people who use Hyphae Drive. Returns (code, number of files, number skipped)."""
        items, skipped = self._share_items(item_ids, folder_id)
        if not items:
            raise DriveError('nothing to share: the files must be uploaded first')
        if name is None:
            name = self.folders.get(folder_id)['name'] if folder_id else 'Share'
        return pack_share(name, items), len(items), skipped

    def links_text(self, item_ids=None, folder_id=None):
        """Plain text, one line per file: 'path   link' for people who do not use Hyphae Drive."""
        items, skipped = self._share_items(item_ids, folder_id)
        if not items:
            raise DriveError('nothing to share: the files must be uploaded first')
        return '\n'.join('{0}\n{1}\n'.format(path, file_link(uri, path.rsplit('/', 1)[-1])) for path, uri, _size in items), skipped

    def publish_share(self, code):
        """A long share code is inserted once; the result is a short code ('hdrive1:CHK@...')."""
        blob = share_blob(code)
        if len(blob) > MAX_BLOB_BYTES:
            raise DriveError('the share is too big to publish ({0} bytes)'.format(len(blob)))
        self._require_connection()
        result = self._put_data('CHK@', blob, BLOB_PUT_TIMEOUT)
        return SHARE_PREFIX + chk_base(result['URI'])

    def import_share(self, text):
        """Make a folder in "Shared with me" from a share code, a published share, or links of files.
        Returns (folder_id, added, skipped)."""
        text = text.strip()
        compact = ''.join(text.split())
        if compact.startswith(SHARE_PREFIX + 'CHK@'):
            self._require_connection()
            uri = chk_base(compact[len(SHARE_PREFIX):])
            try:
                raw = self._get_data(uri, MAX_BLOB_BYTES + 4096, BLOB_GET_TIMEOUT, 2)
            except TimeoutError:
                raise DriveError('the share did not arrive in time') from None
            if raw is None:
                raise DriveError('the share was not found in the network')
            name, entries = unpack_share_bytes(raw)
        elif compact.startswith(SHARE_PREFIX):
            name, entries = unpack_share(compact)
        else:
            name, entries = self._parse_links(text)
        top = self.folders.ensure(0, SHARED_FOLDER)['id']
        folder_id = self.folders.ensure(top, name)['id']
        added = skipped = 0
        for parts, uri, size in entries:
            parent = self.ensure_path(folder_id, parts[:-1])
            if any(row['uri'] == uri for row in self.items.in_folder(parent)):
                skipped += 1
                continue
            self.items.create(parent, parts[-1], size, guess_mime(parts[-1]), uri=uri, origin='shared', state='uploaded')
            added += 1
        return folder_id, added, skipped

    @staticmethod
    def _parse_links(text):
        from urllib.parse import unquote
        entries = []
        for token in text.split():
            if not token.startswith('CHK@'):
                continue
            try:
                uri = chk_base(token)
            except DriveError:
                continue
            name = unquote(token.split('/', 1)[1]) if '/' in token else uri[4:12]
            entries.append((clean_path(name) or [uri[4:12]], uri, 0))
        if not entries:
            raise DriveError('there is no share code and no link of a file (CHK@...) in this text')
        return 'Links', entries

    # ---- backup of the list -----------------------------------------------
    def _export_index(self):
        return {'v': 1, 'date': now_iso(),
                'folders': [{'id': row['id'], 'p': row['parent_id'], 'n': row['name']} for row in self.folders.all()],
                'items': [{'f': row['folder_id'], 'n': row['name'], 's': row['size'], 'u': row['uri'], 'h': row['sha256'],
                           'm': row['mime'], 'o': row['origin'], 't': row['uploaded_at'], 'c': row['note'],
                           'sp': row['source_path']}
                          for row in self.items.all() if row['state'] == 'uploaded' and row['uri']]}

    def has_backup_key(self):
        return bool(self.settings.get('bk_pub') and self.settings.get('bk_prv'))

    def backup_index(self, passphrase):
        """Insert the list of your files, encrypted, and a pointer to it under your key. Returns the restore
        code (secret!) to keep somewhere safe."""
        self._require_connection()
        if not self.has_backup_key():
            pub, prv = self.node_request.generate_keys(name='drive')
            self.settings.set('bk_pub', ssk_base(pub))
            self.settings.set('bk_prv', prv.split('/')[0])
            self.settings.set('bk_next', 0)
        blob = encrypt_index(passphrase, self._export_index())
        chk = chk_base(self._put_data('CHK@', blob, BLOB_PUT_TIMEOUT)['URI'])
        prv, number = self.settings.get('bk_prv'), int(self.settings.get('bk_next', 0))
        for _ in range(MAX_COLLISIONS):
            try:
                self._put_data(index_uri(prv, number), pack_pointer(chk, number), POINTER_TIMEOUT)
            except Collision:
                number += 1
                continue
            self.settings.set('bk_next', number + 1)
            self.settings.set('bk_last', now_iso())
            LOGGER.info('BACKUP %d OF THE LIST IS INSERTED', number)
            return pack_key(self.settings.get('bk_pub'), prv, number)
        raise DriveError('could not find a free number for the backup')

    def restore_code(self):
        """The restore code of the newest backup of this vault ('' when there is none)."""
        if not self.has_backup_key() or int(self.settings.get('bk_next', 0)) == 0:
            return ''
        return pack_key(self.settings.get('bk_pub'), self.settings.get('bk_prv'), int(self.settings.get('bk_next')) - 1)

    def restore_index(self, code, passphrase):
        """Bring the files and folders of a backup into this vault (nothing is overwritten). Returns
        (added files, skipped files)."""
        pub, prv, number = unpack_key(code)
        self._require_connection()
        newest = None                                           # (number, link of the backup)
        for step in range(MAX_PROBES):
            wanted = number + step
            try:
                raw = self._get_data(index_uri(pub, wanted), 4096, PROBE_TIMEOUT if step else BLOB_GET_TIMEOUT, 1)
            except TimeoutError:
                raw = None
            if raw is None:
                break
            try:
                chk, _pointer_number = unpack_pointer(raw)
            except DriveError:
                break
            newest = (wanted, chk)
        if newest is None:
            raise DriveError('the backup was not found in the network (it may need more time, or the code is wrong)')
        latest_number, chk = newest
        try:
            blob = self._get_data(chk, MAX_BLOB_BYTES + 4096, BLOB_GET_TIMEOUT, 2)
        except TimeoutError:
            raise DriveError('the backup did not arrive in time') from None
        if blob is None:
            raise DriveError('the pointer was found, but the backup itself is not in the network any more')
        data = decrypt_index(passphrase, blob)

        mapping, pending = {0: 0}, list(data.get('folders', []))
        for _ in range(MAX_PROBES * 2):                              # parents come before their children
            rest = []
            for folder in pending:
                try:
                    parent, name = mapping.get(int(folder['p'])), clean_name(folder['n'])
                    if parent is None:
                        rest.append(folder)
                        continue
                    mapping[int(folder['id'])] = self.folders.ensure(parent, name)['id']
                except (KeyError, TypeError, ValueError):
                    continue
            if not rest or len(rest) == len(pending):
                break
            pending = rest
        added = skipped = 0
        for entry in data.get('items', []):
            try:
                folder_id = mapping.get(int(entry['f']), 0)
                uri, name = chk_base(entry['u']), clean_name(entry['n'])
                size = max(int(entry.get('s', 0)), 0)
            except (KeyError, TypeError, ValueError, DriveError):
                skipped += 1
                continue
            if any(row['uri'] == uri and row['name'] == name for row in self.items.in_folder(folder_id)):
                skipped += 1
                continue
            source = str(entry.get('sp') or '')
            source = source if source and Path(source).is_file() else ''
            origin = 'shared' if entry.get('o') == 'shared' or not source else 'mine'
            item_id = self.items.create(folder_id, name, size, str(entry.get('m') or ''), uri=uri,
                                        sha256=str(entry.get('h') or '') if origin == 'mine' else '',
                                        source_path=source if origin == 'mine' else '', origin=origin, state='uploaded')
            self.items.update(item_id, uploaded_at=entry.get('t') or now_iso(), note=str(entry.get('c') or '')[:500])
            added += 1
        if not self.has_backup_key():
            self.settings.set('bk_pub', pub)
            self.settings.set('bk_prv', prv)
            self.settings.set('bk_next', latest_number + 1)
        return added, skipped
