"""
FCP API in Python created by James Axl 2018 (cleaned-up version).

For FCP documentation, see https://wiki.freenetproject.org/FCPv2

Social: public posts, and the people you follow, over Hyphanet.

    me = Social();  me.create_profile('Alice', 'I make videos')
    link = me.my_link()                       # give this line to anybody who may follow you
    me.publish_post('Hello!')                 # one small SSK insert
    me.publish_post('New video', 'SSK@.../video-0', 'My video')      # shares a title

    bob = Social();  bob.create_profile('Bob')
    bob.follow(link)                          # you only see people you chose to follow
    bob.check()                               # looks for new posts of everybody you follow
    bob.feed(search='video')                  # newest first

Posts are public and slow (seconds to minutes), at most about 1 KB of JSON each.
See Protocol.py for the wire format.
"""

import sqlite3
import time
from datetime import datetime

from .Core import Core
from .DataBase import FollowModel, MeModel, PostModel, init_db_con
from .Logger import LOGGER
from .Protocol import (CLOCK_TOLERANCE, MAX_BIO_CHARS, MAX_NAME_CHARS, MAX_WIRE_SIZE, ConnectionLost, Post, Profile,
                       ProfileLink, SocialError, bytes_left, check_ref, clean_text, normalise_base, now_utc,
                       post_uri, profile_uri, to_utc_iso)

SEND_TIMEOUT = 300              # seconds to wait for one small insert
COLLISION_TIMEOUT = 30          # seconds to read what is at a taken number
CHECK_TIMEOUT = 90              # seconds for the answers of one check
MAX_COLLISIONS = 20             # taken numbers in a row before giving up
MAX_ROUNDS = 60                 # posts per person and check (it goes on while posts are found)
BATCH = 30                      # requests that are asked for at the same time
PROFILE_INTERVAL = 6 * 3600     # seconds between two looks for a new profile revision
PROFILE_RETRY = 30 * 60         # ... when the person has no profile yet
MAX_PROFILE_STEPS = 3           # profile revisions that one check follows


class Collision(SocialError):
    """The insert met different data at the same key."""


class Social(object):
    def __init__(self, core=None, connect=True, db_filename=None):
        self.core = core or Core()
        if connect and not self.core.is_connected:
            self.core.connect_to_node()

        self.db_con = init_db_con(db_filename) if db_filename else init_db_con()
        self.me = MeModel(self.db_con)
        self.follow_model = FollowModel(self.db_con)
        self.post_model = PostModel(self.db_con)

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
        """Call it ONCE when the program starts: posts that were being sent when it ended are marked as
        failed. Retrying them is safe, a post that did arrive is recognised."""
        count = self.post_model.fail_unfinished()
        if count:
            LOGGER.warning('%d unfinished post(s) marked as failed; press Retry', count)
        return count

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

    def _put(self, uri, data, timeout):
        job = self.node_request.put_data(uri=uri, data=data, global_queue=True,
                                         metadata_content_type='application/octet-stream',
                                         dont_compress=True, real_time_flag=True, priority_class=1)
        try:
            result = self._wait(job, timeout)
        except TimeoutError:
            job.cancel()                                   # do not let it finish later under this number
            raise SocialError('the node did not answer in time, nothing was sent') from None
        if not isinstance(result, dict) or result.get('header') != 'PutSuccessful':
            result = result if isinstance(result, dict) else {}
            description = result.get('CodeDescription') or 'no answer from the node'
            if 'collid' in description.lower():
                raise Collision(description)
            raise SocialError('could not send: {0} {1}'.format(description, result.get('ExtraDescription', '')).strip())
        return result

    def _fetch_many(self, uris, deadline):
        """{uri: bytes} of the documents that exist. Everything is asked for at the same time (in batches),
        so waiting for many people costs one timeout, not one each."""
        found, uris = {}, list(uris)
        for start in range(0, len(uris), BATCH):
            if time.monotonic() >= deadline:
                break
            jobs = {uri: self.node_request.get_data(uri=uri, max_size=MAX_WIRE_SIZE, max_retries=0, priority_class=1,
                                                    global_queue=True) for uri in uris[start:start + BATCH]}
            for uri, job in jobs.items():
                try:
                    result = self._wait(job, max(deadline - time.monotonic(), 0.1))
                except TimeoutError:
                    job.cancel()
                    continue
                if not isinstance(result, dict):               # a dict is "not found" / failed
                    found[uri] = bytes(result[0])
        return found

    # ---- you --------------------------------------------------------------
    @property
    def name(self):
        return self.me.get('name')

    @property
    def bio(self):
        return self.me.get('bio', '')

    @property
    def pub(self):
        return self.me.get('pub')

    @property
    def has_profile(self):
        return bool(self.me.get('pub') and self.me.get('prv'))

    def _need_profile(self):
        if not self.has_profile:
            raise SocialError('create your profile first')

    @staticmethod
    def _check_profile_text(name, bio):
        name, bio = clean_text(name, multiline=False), clean_text(bio)
        if not name:
            raise SocialError('your name must not be empty')
        if len(name) > MAX_NAME_CHARS:
            raise SocialError('your name is too long (at most {0} characters)'.format(MAX_NAME_CHARS))
        if len(bio) > MAX_BIO_CHARS:
            raise SocialError('the text about you is too long (at most {0} characters)'.format(MAX_BIO_CHARS))
        return name, bio

    def create_profile(self, name, bio=''):
        """Make your key pair and publish revision 0 of your profile."""
        if self.has_profile:
            raise SocialError('you already have a profile')
        name, bio = self._check_profile_text(name, bio)
        self._require_connection()
        pub, prv = self.node_request.generate_keys(name='social')
        self.me.set('pub', normalise_base(pub))
        self.me.set('prv', prv.split('/')[0])
        self.me.set('name', name)
        self.me.set('bio', bio)
        self.me.set('next_post', 0)
        self.me.set('profile_rev', -1)
        LOGGER.info('PROFILE "%s" CREATED', name)
        self.publish_profile()

    def update_profile(self, name, bio=''):
        """Change your name and text about you and publish the next revision of the profile."""
        self._need_profile()
        name, bio = self._check_profile_text(name, bio)
        self.me.set('name', name)
        self.me.set('bio', bio)
        self.publish_profile()

    def publish_profile(self):
        """Insert the next revision of your profile (also the way to try again when it failed)."""
        self._need_profile()
        self._require_connection()
        data = Profile(self.name, self.bio, now_utc().isoformat()).pack()
        revision = int(self.me.get('profile_rev', -1)) + 1
        for _ in range(MAX_COLLISIONS):
            try:
                self._put(profile_uri(self.me.get('prv'), revision), data, SEND_TIMEOUT)
            except Collision:
                revision += 1
                continue
            self.me.set('profile_rev', revision)
            LOGGER.info('PROFILE REVISION %d PUBLISHED', revision)
            return revision
        raise SocialError('could not find a free revision for the profile')

    def my_link(self):
        """Give this line to people who may follow you. It holds no secret."""
        self._need_profile()
        return ProfileLink(self.name, self.pub).encode()

    # ---- your posts -------------------------------------------------------
    def add_pending(self, text, ref_uri='', ref_title=''):
        """Check a post and keep it in the database as "sending". Returns its id. Fast, no node needed."""
        self._need_profile()
        text = clean_text(text)
        ref_uri, ref_title = check_ref(ref_uri, ref_title)
        if not text and not ref_uri:
            raise SocialError('the post is empty')
        if bytes_left(text, ref_uri, ref_title) < 0:
            raise SocialError('the post is too long ({0} bytes too many)'.format(-bytes_left(text, ref_uri, ref_title)))
        return self.post_model.add_pending(now_utc().isoformat(), text, ref_uri, ref_title)

    def send(self, post_id):
        """Insert a post that add_pending made. On a failure the post stays as "failed" and can be tried
        again (retry) or removed (discard)."""
        self._need_profile()
        row = self.post_model.get(post_id)
        if row is None or row['author_id'] != 0:
            raise SocialError('unknown post')
        if row['state'] == 'sent':
            return row
        try:
            self._require_connection()
            self.post_model.set_state(post_id, 'sending')
            self._send(row)
        except SocialError:
            self.post_model.set_state(post_id, 'failed')
            raise
        return self.post_model.get(post_id)

    def _send(self, row):
        prv = self.me.get('prv')
        for _ in range(MAX_COLLISIONS):
            seq = int(self.me.get('next_post', 0))
            data = Post(seq, row['date'], row['text'], row['ref_uri'], row['ref_title']).pack()
            try:
                self._put(post_uri(prv, seq), data, SEND_TIMEOUT)
            except Collision:
                # The number is taken: an earlier try of ours landed although it reported an error (a key
                # cannot be overwritten). Keep what is there, go on with the next number.
                earlier = self._read_own(seq)
                self.me.set('next_post', seq + 1)
                LOGGER.warning('post number %d was taken, using the next one', seq)
                if earlier and earlier.date == row['date'] and earlier.text == row['text']:
                    self.post_model.mark_sent(row['id'], seq)             # it is this very post
                    return
                if earlier:
                    self.post_model.adopt_own(seq, earlier.date, earlier.text, earlier.ref_uri, earlier.ref_title)
                continue
            self.post_model.mark_sent(row['id'], seq)
            self.me.set('next_post', seq + 1)                    # only now: no gap when an insert fails
            LOGGER.info('POST %d PUBLISHED', seq)
            return
        raise SocialError('could not find a free number for the post')

    def _read_own(self, seq):
        try:
            job = self.node_request.get_data(uri=post_uri(self.pub, seq), max_size=MAX_WIRE_SIZE, max_retries=0,
                                             priority_class=1, global_queue=True)
            result = self._wait(job, COLLISION_TIMEOUT)
            if isinstance(result, dict):
                return None
            return Post.unpack(bytes(result[0]), seq)
        except (TimeoutError, SocialError):
            return None

    def publish_post(self, text, ref_uri='', ref_title=''):
        """add_pending + send. Returns the stored post."""
        post_id = self.add_pending(text, ref_uri, ref_title)
        return self.send(post_id)

    def discard(self, post_id):
        """Remove a post that was not sent (state sending or failed) from the list."""
        return self.post_model.delete_own(post_id)

    # ---- the people you follow --------------------------------------------
    def follow(self, link_text, alias=None):
        """Follow the person that the profile link belongs to. Returns the row."""
        link = ProfileLink.decode(link_text)
        if self.pub and link.uri == self.pub:
            raise SocialError('this is your own profile link')
        existing = self.follow_model.get_by_pub(link.uri)
        if existing:
            raise SocialError('you already follow {0}'.format(existing['name']))
        name = clean_text(alias or link.name, multiline=False)[:MAX_NAME_CHARS] or link.name
        base, number = name, 2
        while self.follow_model.get_by_name(name):
            name = '{0} ({1})'.format(base, number)
            number += 1
        row = self.follow_model.create(name, link.uri)
        LOGGER.info('NOW FOLLOWING %s', name)
        return row

    def unfollow(self, follow_id):
        """Stop following and forget the posts of this person."""
        return self.follow_model.delete(follow_id)

    def link_of(self, follow_id):
        row = self.follow_model.get(follow_id)
        if not row:
            raise SocialError('unknown person')
        return ProfileLink(row['name'], row['pub']).encode()

    def following(self):
        return self.follow_model.select_all()

    # ---- receive ----------------------------------------------------------
    def check(self, timeout=CHECK_TIMEOUT):
        """Look for new posts of everybody you follow (and for new profile revisions now and then).
        Returns the new posts, oldest first. Raises ConnectionLost when the node connection is gone."""
        self._require_connection()
        deadline = time.monotonic() + timeout
        self._refresh_profiles(deadline)

        new = []
        active = [row['id'] for row in self.follow_model.select_all()]
        for _ in range(MAX_ROUNDS):
            authors = [self.follow_model.get(follow_id) for follow_id in active]
            authors = [author for author in authors if author]
            wanted = {author['id']: post_uri(author['pub'], author['next_seq']) for author in authors}
            found = self._fetch_many(wanted.values(), deadline)
            active = []
            for author in authors:
                data = found.get(wanted[author['id']])
                checked = now_utc().isoformat()
                if data is None:
                    self.follow_model.touch_checked(author['id'], checked)
                    continue
                post = self._accept(author, data)
                if post is not None:
                    new.append(post)
                self.follow_model.set_next(author['id'], author['next_seq'] + 1, checked)
                active.append(author['id'])                  # there may be more
            if not active or time.monotonic() >= deadline:
                break
        new.sort(key=lambda row: (row['date'], row['id']))
        return new

    def _accept(self, author, data):
        """Check and store one post. A broken post is skipped (the number is used up), never blocks the rest."""
        seq = author['next_seq']
        try:
            post = Post.unpack(data, seq)
        except SocialError as error:
            LOGGER.warning('%s: post %d skipped: %s', author['name'], seq, error)
            return None
        received = now_utc()
        date = post.date
        if date > to_utc_iso(received + CLOCK_TOLERANCE):    # his clock is ahead: do not order it in the future
            LOGGER.warning('%s: post %d is dated in the future (%s), using the arrival date', author['name'], seq, date)
            date = received.isoformat()
        try:
            row = self.post_model.insert_received(author['id'], seq, date, received.isoformat(), post.text,
                                                  post.ref_uri, post.ref_title)
        except sqlite3.IntegrityError:
            return None
        LOGGER.info('POST %d RECEIVED FROM %s', seq, author['name'])
        return row

    def _profile_due(self, author):
        checked = author['profile_checked']
        if not checked:
            return True
        age = (now_utc() - datetime.fromisoformat(checked)).total_seconds()
        return age >= (PROFILE_RETRY if author['profile_rev'] < 0 else PROFILE_INTERVAL)

    def _refresh_profiles(self, deadline):
        due = [author for author in self.follow_model.select_all() if self._profile_due(author)]
        for _ in range(MAX_PROFILE_STEPS):
            if not due or time.monotonic() >= deadline:
                return
            wanted = {author['id']: profile_uri(author['pub'], author['profile_rev'] + 1) for author in due}
            found = self._fetch_many(wanted.values(), deadline)
            following = []
            for author in due:
                data, now = found.get(wanted[author['id']]), now_utc().isoformat()
                if data is None:
                    self.follow_model.touch_profile(author['id'], now)
                    continue
                revision = author['profile_rev'] + 1
                try:
                    profile = Profile.unpack(data)
                    self.follow_model.set_profile(author['id'], profile.name, profile.bio, revision, now)
                    LOGGER.info('PROFILE OF %s: revision %d', author['name'], revision)
                except SocialError as error:               # a broken revision is skipped, the next one is tried
                    LOGGER.warning('%s: profile revision %d skipped: %s', author['name'], revision, error)
                    self.follow_model.set_profile(author['id'], author['peer_name'], author['bio'], revision, now)
                following.append(self.follow_model.get(author['id']))
            due = following

    # ---- read -------------------------------------------------------------
    def feed(self, author_id=None, search='', unread_only=False, limit=500):
        """Posts, newest first. author_id: None = everybody, 0 = you."""
        return self.post_model.select(author_id, search, unread_only, limit)

    def unread(self):
        return self.post_model.unread_total()

    def mark_read(self, author_id=None):
        self.post_model.mark_read(author_id)
