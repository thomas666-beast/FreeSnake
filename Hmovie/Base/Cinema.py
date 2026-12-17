"""
FCP API in Python created by James Axl 2018 (cleaned-up version).

For FCP documentation, see https://wiki.freenetproject.org/FCPv2

Cinema: publish movies and series in Freenet, and read those of other people.

    cinema = Cinema()
    name = cinema.create_movie('My movie', '/path/movie.mkv', 'About the movie', year='1991')
    link = cinema.publish(name)                         # SSK@.../my-movie-0   <- give this link to your friends

    name = cinema.create_series('My series', 'About the series')
    cinema.add_episodes(name, ['/path/S01E01.mkv', '/path/S01E02.mkv'])        # numbers come from the file names
    cinema.add_folder(name, '/path/Season 2')                                  # a whole season at once
    link = cinema.publish(name)                         # only the new videos are uploaded; the next revision

    base, title = cinema.add_to_library(link)           # somebody else's title
    cinema.check_updates()                              # new episodes?

What is inserted:   every video -> CHK@.../name.mkv          (a movie is just that)
                    the index    -> SSK@.../name-<revision>   (title, description, the CHKs; see Index.py)

All methods block until the node has finished; call them from a worker thread when a GUI must stay responsive.
"""

import re
from pathlib import Path

from .Core import Core
from .DataBase import (MOVIE_KEY, LibraryModel, MediaModel, WatchedModel, WorkModel, init_db_con)
from .Index import (MAX_INDEX_SIZE, Episode, FileRef, MovieError, Title, episode_label, normalise_uri,
                    now_iso, split_version)
from .Logger import LOGGER
from .Naming import guess_episode, is_video_name, natural_key, slugify

FETCH_RETRIES = 2
PROBE_TIMEOUT = 45          # seconds to wait for "is there a newer revision?"
SEASON_IN_FOLDER = re.compile(r'(?:season|сезон|s)[ ._-]*(\d{1,2})\b', re.IGNORECASE)


def _mime(path):
    try:
        import magic
    except ModuleNotFoundError:
        raise ModuleNotFoundError('magic module is required')
    return magic.from_file(str(path), mime=True)


def build_local_title(work, rows):
    """(Title, {(season, number): local path}) from rows of the work and media tables.
    A video that is not uploaded yet has an empty uri. Pure: any connection can read the rows."""
    paths = {(row['season'], row['number']): row['path'] for row in rows}
    refs = {(row['season'], row['number']): FileRef(row['chk'] or '', row['size'], row['mime']) for row in rows}
    date = work['published_at'] or now_iso()
    if work['kind'] == 'movie':
        title = Title('movie', work['title'], work['year'], work['description'], date,
                      video=refs.get(MOVIE_KEY, FileRef('', 0)))
    else:
        title = Title('series', work['title'], work['year'], work['description'], date,
                      episodes=tuple(Episode(row['season'], row['number'], row['title'], row['description'],
                                             refs[(row['season'], row['number'])]) for row in rows))
    return title, paths


class _Progress(object):
    """Calls progress(text, percent) when the whole percent of a job changes."""

    def __init__(self, label, progress=None):
        self.label, self.progress, self.last = label, progress, -1

    def __call__(self, event, payload):
        if event == 'SimpleProgress':
            percent = int(int(payload['Succeeded']) / max(int(payload['Required']), 1) * 100)
            if percent != self.last:
                self.last = percent
                LOGGER.info('%s: %d%%', self.label, percent)
                if self.progress:
                    self.progress(self.label, percent)


class Cinema(object):
    def __init__(self, core=None, connect=True, db_filename=None):
        self.core = core or Core()
        if connect and not self.core.is_connected:
            self.core.connect_to_node()

        self.db_con = init_db_con(db_filename) if db_filename else init_db_con()
        self.work_model = WorkModel(self.db_con)
        self.media_model = MediaModel(self.db_con)
        self.library_model = LibraryModel(self.db_con)
        self.watched_model = WatchedModel(self.db_con)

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

    # ---- create -----------------------------------------------------------
    def create_movie(self, title, video_path, description='', year=''):
        """A new movie (nothing is uploaded yet). Returns its name."""
        path, size, mime = self._inspect(video_path)
        name = self._new_work('movie', title, description, year)
        work = self.work_model.get(name)
        self.media_model.add(work['id'], *MOVIE_KEY, '', '', path, size, mime)
        return name

    def create_series(self, title, description='', year=''):
        """A new, empty series: add episodes, then publish. Returns its name."""
        return self._new_work('series', title, description, year)

    def _new_work(self, kind, title, description, year):
        title = title.strip()
        if not title:
            raise MovieError('the title must not be empty')
        name, number = slugify(title), 1
        while self.work_model.get(name):
            number += 1
            name = '{0}-{1}'.format(slugify(title), number)
        pub, prv = self.node_request.generate_keys(name=name)
        self.work_model.create(name, kind, title, year.strip(), description, pub, prv)
        LOGGER.info('NEW %s "%s" (%s)', kind.upper(), title, name)
        return name

    def update_work(self, name, title=None, description=None, year=None):
        work = self._work(name)
        title = work['title'] if title is None else title.strip()
        if not title:
            raise MovieError('the title must not be empty')
        self.work_model.update_meta(name, title, work['year'] if year is None else year.strip(),
                                    work['description'] if description is None else description)

    def delete_work(self, name):
        """Forget the work and its keys. What is in Freenet stays there."""
        return self.work_model.delete(name)

    # ---- episodes ---------------------------------------------------------
    def add_episode(self, name, path, season, number, title='', description=''):
        work = self._series(name)
        path, size, mime = self._inspect(path)
        if self.media_model.get(work['id'], season, number):
            raise MovieError('{0} already exists'.format(episode_label(season, number)))
        self.media_model.add(work['id'], season, number, title.strip() or 'Episode {0}'.format(number),
                             description, path, size, mime)
        self.work_model.mark_dirty(name)

    def add_episodes(self, name, paths, season=None):
        """Add video files in natural order. The season and the number come from the file name
        (S02E05, 1x04, "Episode 3", "03 - ...") and otherwise follow the last episode.
        `season` is used for files that do not say their season (default: the last season, or 1).
        Returns [(label, file name)] of what was added; files that are already in are skipped."""
        work = self._series(name)
        known = {row['path'] for row in self.media_model.select_work(work['id'])}
        default_season = season if season is not None else (max(self.media_model.seasons(work['id']), default=1))
        added = []
        for path in sorted((str(p) for p in paths), key=natural_key):
            if str(Path(path)) in known or not is_video_name(path):
                continue
            guessed_season, guessed_number, guessed_title = guess_episode(Path(path).name)
            target = guessed_season if guessed_season is not None else default_season
            used = set(self.media_model.numbers(work['id'], target))
            number = guessed_number if guessed_number and guessed_number not in used else max(used, default=0) + 1
            self.add_episode(name, path, target, number, guessed_title or 'Episode {0}'.format(number))
            added.append((episode_label(target, number), Path(path).name))
        return added

    def add_folder(self, name, folder, season=None):
        """Add every video of a folder (not the subfolders). A folder called "Season 2" sets the season."""
        folder = Path(folder)
        if not folder.is_dir():
            raise MovieError('{0} is not a folder'.format(folder))
        if season is None:
            match = SEASON_IN_FOLDER.search(folder.name)
            season = int(match.group(1)) if match else None
        return self.add_episodes(name, [p for p in folder.iterdir() if p.is_file()], season)

    def edit_episode(self, name, season, number, new_season=None, new_number=None, title=None, description=None):
        work = self._work(name)
        row = self.media_model.get(work['id'], season, number)
        if not row:
            raise MovieError('{0} does not exist'.format(episode_label(season, number)))
        new_season = season if new_season is None else new_season
        new_number = number if new_number is None else new_number
        if (new_season, new_number) != (season, number) and self.media_model.get(work['id'], new_season, new_number):
            raise MovieError('{0} already exists'.format(episode_label(new_season, new_number)))
        self.media_model.update(row['id'], new_season, new_number,
                                row['title'] if title is None else title.strip(),
                                row['description'] if description is None else description)
        self.work_model.mark_dirty(name)

    def remove_episode(self, name, season, number):
        work = self._series(name)
        row = self.media_model.get(work['id'], season, number)
        if row:
            self.media_model.delete(row['id'])
            self.work_model.mark_dirty(name)

    def replace_video(self, name, video_path, season=0, number=0):
        """A different video file for a movie (or an episode): it is uploaded again."""
        work = self._work(name)
        row = self.media_model.get(work['id'], season, number)
        if not row:
            raise MovieError('there is no such video')
        path, size, mime = self._inspect(video_path)
        self.media_model.set_file(row['id'], path, size, mime)
        self.work_model.mark_dirty(name)

    # ---- read my works ----------------------------------------------------
    def works(self):
        return self.work_model.select_all()

    def work(self, name):
        return self._work(name)

    def media(self, name):
        return self.media_model.select_work(self._work(name)['id'])

    def share_uri(self, name):
        """The link of the last published revision, or None."""
        work = self._work(name)
        return '{0}-{1}'.format(work['pub'], work['version']) if work['version'] >= 0 else None

    def local_title(self, name):
        """(Title, {(season, number): local path}) of a work, also before it is published."""
        work = self._work(name)
        return build_local_title(work, self.media_model.select_work(work['id']))

    # ---- publish ----------------------------------------------------------
    def publish(self, name, progress=None):
        """Upload the videos that are not in Freenet yet, then insert the next revision of the index.
        Returns the link. An interrupted upload continues where it stopped (every finished video is kept).
        progress(text, percent) is called while it runs."""
        work = self._work(name)
        rows = self.media_model.select_work(work['id'])
        self._check_ready(work, rows)
        if not work['dirty'] and work['version'] >= 0:
            LOGGER.info('%s: NOTHING TO PUBLISH', name)
            return self.share_uri(name)

        todo = [row for row in rows if not row['chk']]
        for number, row in enumerate(todo, 1):
            label = 'video {0}/{1}: {2}'.format(number, len(todo), self._label(work, row))
            chk = self._put_file(Path(row['path']), label, progress)
            self.media_model.set_chk(row['id'], chk)

        title, _paths = self.local_title(name)
        index = Title(title.kind, title.title, title.year, title.description, now_iso(),
                      title.video, title.episodes)
        version = work['version'] + 1
        if progress:
            progress('publishing the index', None)
        uri = self._put_data('{0}-{1}'.format(work['prv'], version), index.to_json().encode('utf-8'),
                             'application/json', 'INDEX')
        self.work_model.set_published(name, version, index.date)
        LOGGER.info('"%s" IS PUBLISHED: %s', work['title'], uri)
        return uri

    @staticmethod
    def _label(work, row):
        return work['title'] if work['kind'] == 'movie' else '{0} {1}'.format(
            episode_label(row['season'], row['number']), row['title'])

    @staticmethod
    def _check_ready(work, rows):
        if not rows:
            raise MovieError('add at least one video first')
        if work['kind'] == 'movie' and len(rows) != 1:
            raise MovieError('a movie has exactly one video')
        for row in rows:
            if not row['chk'] and not Path(row['path']).is_file():
                raise MovieError('the file is missing: {0}'.format(row['path']))

    # ---- library ----------------------------------------------------------
    def fetch_title(self, uri, timeout=None, retries=FETCH_RETRIES):
        """Download and check the index at an SSK link (with revision)."""
        data = self._fetch(normalise_uri(uri), MAX_INDEX_SIZE, timeout, retries)
        return Title.from_json(data.decode('utf-8', 'replace'))

    def add_to_library(self, link, timeout=None, probe_timeout=PROBE_TIMEOUT):
        """Keep somebody's title. A link without a revision starts at 0; newer revisions are looked for.
        Returns (base, Title)."""
        uri = normalise_uri(link)
        if not uri.upper().startswith('SSK@'):
            raise MovieError('a movie or series is shared as an SSK link (SSK@...)')
        base, version = split_version(uri)
        version = 0 if version is None else version
        title = self.fetch_title('{0}-{1}'.format(base, version), timeout)
        title, version = self._newest(base, title, version, probe_timeout)
        self.library_model.upsert(base, version, title, now_iso())
        LOGGER.info('"%s" ADDED TO THE LIBRARY (revision %d)', title.title, version)
        return base, title

    def check_updates(self, base=None, probe_timeout=PROBE_TIMEOUT):
        """Look for newer revisions of one title, or of all. Returns [(base, Title, old revision, new revision)]."""
        rows = [self.library_model.get(base)] if base else self.library_model.select_all()
        found = []
        for row in rows:
            if not row:
                continue
            title = Title.from_json(row['content'])
            newer, version = self._newest(row['base'], title, row['version'], probe_timeout)
            if version != row['version']:
                self.library_model.upsert(row['base'], version, newer, now_iso())
                found.append((row['base'], newer, row['version'], version))
                LOGGER.info('"%s": NEW REVISION %d', newer.title, version)
            else:
                self.library_model.touch(row['base'], now_iso())
        return found

    def _newest(self, base, title, version, probe_timeout):
        """Follow the revisions: base-(version+1), base-(version+2) ... until one is not there."""
        while True:
            try:
                newer = self.fetch_title('{0}-{1}'.format(base, version + 1), probe_timeout, retries=0)
            except (MovieError, TimeoutError):
                return title, version
            title, version = newer, version + 1

    def remove_from_library(self, base):
        return self.library_model.delete(base)

    # ---- what you have seen -----------------------------------------------
    def mark_watched(self, base, season, number, done=True):
        self.watched_model.set_done(base, season, number, done, now_iso())

    def save_position(self, base, season, number, seconds):
        self.watched_model.set_position(base, season, number, float(seconds), now_iso())

    # ---- internals --------------------------------------------------------
    def _work(self, name):
        work = self.work_model.get(name)
        if not work:
            raise MovieError('unknown work: {0}'.format(name))
        return work

    def _series(self, name):
        work = self._work(name)
        if work['kind'] != 'series':
            raise MovieError('{0} is a movie, not a series'.format(work['title']))
        return work

    @staticmethod
    def _inspect(video_path):
        path = Path(video_path)
        if not path.is_file():
            raise FileNotFoundError('{0} does not exist'.format(video_path))
        mime = _mime(path)
        if not mime.startswith('video/'):
            raise MovieError('{0} is not a video file ({1})'.format(path.name, mime))
        return path, path.stat().st_size, mime

    def _put_file(self, path, label, progress):
        job = self.node_request.put_file(uri='CHK@', global_queue=True, file_path=path.as_posix(),
                                         callback=_Progress(label, progress))
        return self._put_result(job.wait(), label)

    def _put_data(self, uri, data, content_type, label):
        job = self.node_request.put_data(uri=uri, data=data, metadata_content_type=content_type,
                                         global_queue=True, callback=_Progress(label))
        return self._put_result(job.wait(), label)

    @staticmethod
    def _put_result(result, label):
        if not isinstance(result, dict) or result.get('header') != 'PutSuccessful':
            result = result if isinstance(result, dict) else {}
            raise MovieError('{0} upload failed: code={1} {2} {3}'.format(
                label, result.get('Code'), result.get('CodeDescription'), result.get('ExtraDescription', '')).strip())
        return result['URI']

    def _fetch(self, uri, max_size, timeout, retries=FETCH_RETRIES):
        job = self.node_request.get_data(uri=uri, max_size=max_size, max_retries=retries, global_queue=True)
        try:
            result = job.wait(timeout)
        except TimeoutError:
            job.cancel()
            raise MovieError('no answer for {0} in {1} seconds'.format(uri, timeout)) from None
        if isinstance(result, dict):                             # GetFailed / ProtocolError / ConnectionLost
            raise MovieError('could not fetch {0}: {1} {2}'.format(
                uri, result.get('CodeDescription') or result.get('header'), result.get('ExtraDescription', '')).strip())
        return bytes(result[0])
