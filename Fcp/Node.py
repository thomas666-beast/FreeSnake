"""
FCP API in Python created by James Axl 2018 (cleaned-up version).

For FCP documentation, see https://wiki.freenetproject.org/FCPv2

Main changes compared with the original:
  * one reader thread with proper message framing (no Timer-per-read, no recv(1))
  * jobs finish through threading.Event (job.wait()) instead of sleep loops
  * handler table instead of a 30-branch elif chain
  * no files or log handlers are created at import time
  * top-level classes (Node, NodeRequest, Reactor, JobTicket, JobStore)
  * a lost connection is never silent: the log says why the reactor stopped, every waiting job
    is finished at once (response header 'ConnectionLost'), and reconnect_to_node() works
    after the reactor has stopped
"""

import logging
import os
import re
import socket
import stat
import threading
import time
from pathlib import Path, PurePosixPath
from time import localtime, strftime

from .Logs import shared_handler
from .Schema import FromClientToNode, get_a_uuid

FCP_VERSION = '2.0'
DDA_TIMEOUT = 10
CONNECT_TIMEOUT = 10

LOGGER = logging.getLogger('Hyphae')
LOGGER.addHandler(logging.NullHandler())
LOG_FORMAT = '%(levelname)s %(asctime)s %(message)s'


def human_size(num_bytes):
    size = float(num_bytes)
    for unit in ('B', 'Kb', 'Mb', 'Gb'):
        if size < 1000 or unit == 'Gb':
            return '{0:.2f}{1}'.format(size, unit)
        size /= 1000


def parse_codecs(text):
    """'4 - GZIP(0), BZIP2(1), LZMA(2)' -> 'GZIP, BZIP2, LZMA'"""
    names = re.findall(r'([A-Z0-9_]+)\(\d+\)', text.split(' - ', 1)[-1])
    return ', '.join(names)


class FCPError(Exception):
    pass


# --------------------------------------------------------------------------
# Jobs
# --------------------------------------------------------------------------
class JobStore(dict):
    """identifier -> JobTicket, thread safe for the simple operations we need."""

    def __init__(self, max_jobs=20):
        super().__init__()
        self.max_jobs = max_jobs
        self.lock = threading.RLock()

    def is_full(self):
        return len(self) >= self.max_jobs

    def jobs(self):
        return len(self)


class JobTicket(object):
    def __init__(self, node, identifier=None, callback=None, message=None):
        self.node = node
        self.identifier = identifier
        self.callback = callback
        self.message = message          # kept to resend on redirect
        self.response = 'Sending'
        self.progress = 0
        self.filename = None
        self.stream = None
        self.is_file = False
        self.is_stream = False
        self.extra = {}                 # free space for request specific data
        self._done = threading.Event()

    # ready is kept for backward compatibility with the old API
    @property
    def ready(self):
        return self._done.is_set()

    @ready.setter
    def ready(self, value):
        self._done.set() if value else self._done.clear()

    def finish(self, response=None):
        if response is not None:
            self.response = response
        self._done.set()

    def fail(self, description):
        """Finish a job that can never get its answer (the connection is gone)."""
        if not self._done.is_set():
            self.finish({'header': 'ConnectionLost', 'CodeDescription': description})

    def wait(self, timeout=None):
        """Block until the job is done and return its response."""
        if not self._done.wait(timeout):
            raise TimeoutError('job {0} not finished'.format(self.identifier))
        return self.response

    def notify(self, header, payload):
        if self.callback:
            self.callback(header, payload)

    def cancel(self):
        self.node.job_store.pop(self.identifier, None)
        try:
            self.node.node_request.remove_request(self.identifier)
        except FCPError:
            pass                        # not connected: nothing to remove

    def remove_from_queue_when_finish(self):
        self.node.node_request.remove_request(self.identifier)
        self.node.job_store.pop(self.identifier, None)


# --------------------------------------------------------------------------
# Requests (client -> node)
# --------------------------------------------------------------------------
class NodeRequest(object):
    def __init__(self, node):
        self.node = node
        self._dda_events = {}           # directory -> Event

    def _send(self, message):
        self.node.reactor.send(message)

    def _submit(self, message, identifier, callback=None, **attrs):
        job = JobTicket(self.node, identifier, callback, attrs.pop('job_message', message))
        for key, value in attrs.items():
            setattr(job, key, value)
        self.node.job_store[identifier] = job
        try:
            self._send(message)
        except FCPError:
            self.node.job_store.pop(identifier, None)
            raise
        return job

    # ---- connection -------------------------------------------------------
    def say_hello(self):
        self._send(FromClientToNode.client_hello(name=self.node.name_of_connection,
                                                 expected_version=FCP_VERSION))

    def watch_global(self):
        self._send(FromClientToNode.watch_global())

    def disconnect(self):
        self._send(FromClientToNode.disconnect())

    # ---- keys -------------------------------------------------------------
    def generate_keys(self, callback=None, uri_type='SSK', name=None, timeout=30):
        if uri_type == 'KSK':
            ksk = 'KSK@{0}-{1}'.format(get_a_uuid(5), name) if name else 'KSK@{0}'.format(get_a_uuid(5))
            if callback:
                callback('KSKKeypair', ksk)
            return ksk

        message, identifier = FromClientToNode.generate_keys()
        job = self._submit(message, identifier, callback,
                           extra={'uri_type': uri_type, 'name': name})
        try:
            response = job.wait(timeout)
        finally:
            self.node.job_store.pop(identifier, None)
        if isinstance(response, dict):                        # ConnectionLost
            raise FCPError(response.get('CodeDescription', 'no keys'))
        return response

    # ---- DDA --------------------------------------------------------------
    def test_dda_request(self, **kw):
        self._send(FromClientToNode.test_dda_request(**kw))

    def test_dda_response(self, **kw):
        self._send(FromClientToNode.test_dda_response(**kw))

    def _ensure_dda(self, directory, read, write):
        key = (directory, read, write)
        event = self._dda_events.get(key)
        if event is None:
            event = self._dda_events[key] = threading.Event()
            self.node.reactor.dda_waiting[directory] = event
            LOGGER.info('Running test_dda before using %s', directory)
            self.test_dda_request(directory=directory, read=read, write=write)
        if not event.wait(DDA_TIMEOUT):
            self._dda_events.pop(key, None)
            raise FCPError('TestDDA timeout for {0}'.format(directory))

    # ---- put --------------------------------------------------------------
    def put_data(self, callback=None, **kw):
        message, identifier = FromClientToNode.put_data(
            compression_codecs=self.node.compression_codecs, **kw)
        return self._submit(message, identifier, callback)

    def put_file(self, callback=None, **kw):
        message, identifier = FromClientToNode.put_file(
            self.node.node_identifier, compression_codecs=self.node.compression_codecs, **kw)
        self._ensure_dda(str(PurePosixPath(kw['file_path']).parent), True, False)
        return self._submit(message, identifier, callback)

    def put_redirect(self, callback=None, **kw):
        message, identifier = FromClientToNode.put_redirect(**kw)
        return self._submit(message, identifier, callback)

    def put_complex_directory_files(self, callback=None, **kw):
        message, identifier = FromClientToNode.put_complex_directory_files(
            compression_codecs=self.node.compression_codecs, **kw)
        self._ensure_dda(kw['directory'], True, False)
        return self._submit(message, identifier, callback)

    def put_complex_directory_redirect(self, callback=None, **kw):  # still under test
        message, identifier = FromClientToNode.put_complex_directory_redirect(
            compression_codecs=self.node.compression_codecs, **kw)
        return self._submit(message, identifier, callback)

    def put_complex_directory_data(self, callback=None, **kw):
        message, identifier = FromClientToNode.put_complex_directory_data(
            compression_codecs=self.node.compression_codecs, **kw)
        return self._submit(message, identifier, callback)

    def put_directory_disk(self, callback=None, **kw):
        message, identifier = FromClientToNode.put_directory_disk(**kw)
        return self._submit(message, identifier, callback)

    def put_web_site(self, **kw):
        for required in ('name_of_site', 'path_dir', 'default_index'):
            if not kw.get(required):
                raise ValueError('{0} is required'.format(required))
        raise NotImplementedError('use Hsite.Base.WebSite for now')

    def put_radio_channel(self, callback=None, **kw):
        raise NotImplementedError('use Hradio.Base.Radio for now')

    # ---- get --------------------------------------------------------------
    def get_data(self, callback=None, **kw):
        message, identifier = FromClientToNode.get_data(**kw)
        return self._submit(message, identifier, callback, job_message=kw)

    def get_stream(self, callback=None, stream=None, **kw):
        message, identifier = FromClientToNode.get_stream(stream, **kw)
        return self._submit(message, identifier, callback, job_message=kw,
                            is_stream=True, stream=stream)

    def get_file(self, callback=None, **kw):
        message, identifier = FromClientToNode.get_file(**kw)
        self._ensure_dda(str(PurePosixPath(kw['filename']).parent), False, True)
        return self._submit(message, identifier, callback, job_message=kw, is_file=True)

    def resend_get(self, job):
        """Used after a redirect: same job, new identifier."""
        kw = job.message
        if job.is_file:
            message, identifier = FromClientToNode.get_file(**kw)
        elif job.is_stream:
            message, identifier = FromClientToNode.get_stream(job.stream, **kw)
        else:
            message, identifier = FromClientToNode.get_data(**kw)
        job.identifier = identifier
        job._done.clear()
        self.node.job_store[identifier] = job
        self._send(message)

    def get_request_status(self, identifier):
        self._send(FromClientToNode.get_request_status(identifier))

    def remove_request(self, identifier):
        self._send(FromClientToNode.remove_request(identifier))

    # ---- peers ------------------------------------------------------------
    def list_peer(self, **kw):
        self._send(FromClientToNode.list_peer(**kw))

    def list_peers(self, **kw):
        self.node.list_peers.clear()
        self._send(FromClientToNode.list_peers(**kw))

    def list_peer_notes(self, **kw):
        self._send(FromClientToNode.list_peer_notes(**kw))

    def add_peer_from_file(self, **kw):
        self._send(FromClientToNode.add_peer_from_file(**kw))

    def add_peer_from_uri(self, **kw):
        self._send(FromClientToNode.add_peer_from_uri(**kw))

    def add_peer_from_data(self, **kw):
        self._send(FromClientToNode.add_peer_from_data(**kw))

    def modify_peer(self, **kw):
        self._send(FromClientToNode.modify_peer(**kw))

    def modify_peer_note(self, **kw):
        self._send(FromClientToNode.modify_peer_note(**kw))

    def remove_peer(self, **kw):
        self._send(FromClientToNode.remove_peer(**kw))

    # ---- node / plugins ---------------------------------------------------
    def get_node(self, **kw):
        self._send(FromClientToNode.get_node(**kw))

    def get_config(self, **kw):
        self._send(FromClientToNode.get_config(**kw))

    def load_plugin(self, **kw):
        self._send(FromClientToNode.load_plugin(**kw))

    def _todo(self, *args, **kw):
        raise NotImplementedError('under construction')

    modify_config = reload_plugin = remove_plugin = get_plugin_info = _todo
    fcp_plugin_message = watch_feeds = subscribe_usk = unsubscribe_usk = _todo
    list_persistent_requests = modify_persistent_request = shutdown = _todo


# --------------------------------------------------------------------------
# Reactor (node -> client)
# --------------------------------------------------------------------------
class Reactor(object):
    """One daemon thread that reads and dispatches every message from the node."""

    def __init__(self, node):
        self.node = node
        self.sock = None
        self.reader = None
        self.thread = None
        self.is_running = False
        self.dda_waiting = {}
        self._stopping = False          # True when WE close the connection
        self._send_lock = threading.Lock()
        self._handlers = {
            'NodeHello': self._on_hello,
            'NodeData': self._on_node_data,
            'Peer': self._on_peer,
            'EndListPeers': self._on_end_list_peers,
            'SSKKeypair': self._on_keypair,
            'TestDDAReply': self._on_dda_reply,
            'TestDDAComplete': self._on_dda_complete,
            'SimpleProgress': self._on_progress,
            'PutSuccessful': self._on_put_successful,
            'PutFailed': self._on_put_failed,
            'DataFound': self._on_data_found,
            'AllData': self._on_all_data,
            'GetFailed': self._on_get_failed,
            'ProtocolError': self._on_protocol_error,
            'IdentifierCollision': self._on_error_with_job,
            'PersistentRequestRemoved': self._on_request_removed,
            'PersistentGet': self._on_persistent_get,
        }
        for header, text in (('PersistentPut', 'Persistent put'),
                             ('PersistentPutDir', 'Persistent put dir'),
                             ('ExpectedHashes', 'Expected hashes'),
                             ('StartedCompression', 'Compression started'),
                             ('FinishedCompression', 'Compression finished'),
                             ('URIGenerated', 'Uri generated'),
                             ('PutFetchable', 'Put fetchable'),
                             ('SendingToNetwork', 'Sending to network'),
                             ('CompatibilityMode', 'Compatibility mode'),
                             ('ExpectedDataLength', 'Expected data length'),
                             ('ExpectedMIME', 'Expected mime')):
            self._handlers[header] = self._make_notifier(text)

    # ---- socket -----------------------------------------------------------
    def start(self):
        if self.is_running:
            raise FCPError('Reactor is running')
        self.sock = socket.create_connection((self.node.peer_addr, self.node.peer_port),
                                             timeout=CONNECT_TIMEOUT)
        self.sock.settimeout(None)
        self.reader = self.sock.makefile('rb')
        self._stopping = False
        self.is_running = True
        self.thread = threading.Thread(target=self._run, name='HyphaeReactor', daemon=True)
        self.thread.start()

    def stop(self):
        """Close the connection on purpose (the reader thread then ends by itself)."""
        self._stopping = True
        self.is_running = False
        self._close_socket()

    def _close_socket(self):
        sock = self.sock
        if sock is None:
            return
        for action in (lambda: sock.shutdown(socket.SHUT_RDWR), sock.close):
            try:
                action()
            except OSError:
                pass

    def send(self, data):
        if not self.is_running or self.sock is None:
            raise FCPError('not connected to the node')
        try:
            with self._send_lock:
                self.sock.sendall(data)
        except OSError as error:
            raise FCPError('could not send to the node: {0}'.format(error)) from None

    # ---- framing ----------------------------------------------------------
    def _read_message(self):
        """Return one message as dict, or None when the connection is closed."""
        header = b'\n'
        while header.strip() == b'':                       # blank lines between messages are harmless
            header = self.reader.readline()
            if not header:
                return None
        item = {'header': header.decode('utf-8', 'replace').strip()}
        while True:
            line = self.reader.readline()
            if not line:
                return None
            line = line.decode('utf-8', 'replace').rstrip('\r\n')
            if line in ('EndMessage', 'Data'):
                break
            key, _, value = line.partition('=') if '=' in line else line.partition(' ')
            item[key] = value
        item['footer'] = 'EndMessage'
        if line == 'Data':
            length = int(item.get('DataLength', 0))
            data = self.reader.read(length)
            if len(data) < length:                         # the connection ended inside the data
                return None
            item['_data'] = data
        return item

    def _run(self):
        reason = 'the node closed the connection'
        try:
            while self.is_running:
                item = self._read_message()
                if item is None:
                    break
                try:
                    self._dispatch(item)
                except Exception:
                    LOGGER.exception('Error while handling %s', item.get('header'))
        except Exception as error:                         # a broken message must not end in silence
            if self._stopping:
                reason = 'closed by the program'
            else:
                reason = 'connection error: {0!r}'.format(error)
                LOGGER.exception('Connection error')
        else:
            if self._stopping:
                reason = 'closed by the program'
        finally:
            self.is_running = False
            self._close_socket()
            if self.node.reactor is self:                  # an old reactor must not spoil a newer connection
                self.node.connected = False
                self.node.connected_event.clear()
                self._fail_jobs('the connection to the node was lost ({0})'.format(reason))
            LOGGER.info('Reactor stopped (%s)', reason)

    def _fail_jobs(self, description):
        """Nobody will answer these jobs any more: do not let their owners wait for a timeout."""
        for job in list(self.node.job_store.values()):
            job.fail(description)
        self.node.job_store.clear()

    def _dispatch(self, item):
        handler = self._handlers.get(item['header'])
        job = self.node.job_store.get(item.get('Identifier'))
        if handler is None:
            LOGGER.debug('Unhandled message: %s', item)
            return
        handler(item, job)

    # ---- handlers ---------------------------------------------------------
    def _make_notifier(self, text):
        def handler(item, job):
            if job:
                LOGGER.info(text)
                job.notify(item['header'], item)
        return handler

    def _on_hello(self, item, job):
        self.node.node_identifier = item['ConnectionIdentifier']
        self.node.compression_codecs = parse_codecs(item.get('CompressionCodecs', ''))
        self.node.connected = True
        self.node.connected_event.set()
        LOGGER.info('Connection started')

    def _on_node_data(self, item, job):
        self.node.node_data = item
        LOGGER.info('NodeData %s', item.get('identity'))

    def _on_peer(self, item, job):
        self.node.list_peers.append(item)
        LOGGER.info('Peer %s', item.get('identity'))

    def _on_end_list_peers(self, item, job):
        self.node.list_peer = item
        LOGGER.info('EndListPeers')

    def _on_keypair(self, item, job):
        if not job:
            return
        public_key, private_key = item['RequestURI'], item['InsertURI']
        name = job.extra.get('name') or ''
        if job.extra.get('uri_type') == 'USK':
            public_key = (public_key + name + ('/0' if name else '0')).replace('SSK', 'USK', 1)
            private_key = (private_key + name + ('/0' if name else '0')).replace('SSK', 'USK', 1)
            item['header'] = 'USKKeypair'
        else:
            public_key, private_key = public_key + name, private_key + name
        job.notify(item['header'], (public_key, private_key))
        job.finish((public_key, private_key))

    def _on_dda_reply(self, item, job):
        directory = item['Directory']
        read_filename = item.get('ReadFilename', '')
        read_content = ''
        if read_filename and Path(read_filename).exists():
            read_content = Path(read_filename).read_text('utf-8')

        write_filename = item.get('WriteFilename')
        if write_filename and 'ContentToWrite' in item:
            target = Path(write_filename)
            target.write_bytes(item['ContentToWrite'].encode('utf-8'))
            os.chmod(write_filename, target.stat().st_mode | stat.S_IRUSR | stat.S_IRGRP | stat.S_IROTH)

        self.node.node_request.test_dda_response(directory=directory,
                                                 read_content=read_content,
                                                 read_filename=read_filename)
        if write_filename:
            Path(write_filename).unlink(missing_ok=True)
        LOGGER.info('Test DDA Reply')

    def _on_dda_complete(self, item, job):
        event = self.dda_waiting.get(item.get('Directory'))
        if event:
            event.set()
        LOGGER.info('Test DDA Complete')

    def _on_progress(self, item, job):
        if not job:
            return
        job.progress = round(int(item['Succeeded']) / int(item['Required']) * 100.0, 2)
        LOGGER.info('Progress %.2f%%', job.progress)
        job.notify(item['header'], item)

    def _on_put_successful(self, item, job):
        if not job:
            return
        job.progress = 100.0
        job.notify(item['header'], item)
        job.finish(item)
        job.remove_from_queue_when_finish()
        LOGGER.info('Put successful')

    def _on_put_failed(self, item, job):
        LOGGER.error('Put failed: %s', item.get('CodeDescription'))
        if not job:
            return
        job.notify(item['header'], item)
        job.finish(item)
        job.remove_from_queue_when_finish()

    def _on_persistent_get(self, item, job):
        if not job:
            return
        if job.is_file and item.get('Filename'):
            job.filename = item['Filename']
        LOGGER.info('Persistent get')
        job.notify(item['header'], item)

    def _on_data_found(self, item, job):
        if not job or job.ready:
            return
        job.notify('DataFound', item)
        LOGGER.info('Data found (%s)', human_size(item['DataLength']))
        content_type = item.get('Metadata.ContentType')
        length = int(item['DataLength'])
        if job.is_file:
            job.notify('Data', (job.filename, content_type, length))
            job.finish((job.filename, content_type, length))
            job.remove_from_queue_when_finish()
        else:
            job.extra['content_type'] = content_type
            self.node.node_request.get_request_status(job.identifier)   # triggers AllData

    def _on_all_data(self, item, job):
        if not job:
            return
        data = item.get('_data', b'')
        content_type = item.get('Metadata.ContentType', job.extra.get('content_type'))
        if job.is_stream:
            try:
                job.stream.write(data)
            finally:
                job.stream.close()
            job.response = (job.stream, content_type, len(data))
        else:
            job.response = (bytearray(data), content_type, len(data))
        LOGGER.info('Data is ready (%s)', human_size(len(data)))
        job.notify('Data', job.response)
        job.finish()
        job.remove_from_queue_when_finish()

    def _on_get_failed(self, item, job):
        if not job:
            return
        redirect = item.get('RedirectURI')
        if not redirect:
            LOGGER.error('GetFailed: %s', item)
            job.notify(item['header'], item)
            job.finish(item)
            job.remove_from_queue_when_finish()
            return

        LOGGER.warning('Redirect to %s', redirect)
        old_identifier = job.identifier
        job.message['uri'] = redirect
        self.node.job_store.pop(old_identifier, None)
        self.node.node_request.remove_request(old_identifier)
        self.node.node_request.resend_get(job)
        job.notify('RedirectURI', redirect)

    def _on_protocol_error(self, item, job):
        LOGGER.error('ProtocolError: %s', item)
        if job:
            job.notify(item['header'], item)
            job.finish(item)
            self.node.job_store.pop(job.identifier, None)

    def _on_error_with_job(self, item, job):
        LOGGER.error('%s: %s', item['header'], item)
        if job:
            job.notify(item['header'], item)

    def _on_request_removed(self, item, job):
        if job:
            LOGGER.info('Persistent request removed: %s', item.get('Identifier'))
            job.notify(item['header'], item)
            self.node.job_store.pop(job.identifier, None)


# --------------------------------------------------------------------------
# Public entry point
# --------------------------------------------------------------------------
class Node(object):
    def __init__(self, peer_addr='127.0.0.1', peer_port=9481, log_mode='stream', log_file='FCP.log'):
        self.peer_addr = peer_addr
        self.peer_port = peer_port
        self.name_of_connection = None
        self.connected = False
        self.connected_event = threading.Event()
        self.compression_codecs = None
        self.node_identifier = None
        self.node_data = None
        self.list_peers = []
        self.list_peer = None
        self.log_file = log_file
        self._engine_mode = 'socket'
        self._log_mode = None
        self._log_handler = None

        self.job_store = JobStore()
        self.node_request = NodeRequest(self)
        self.reactor = Reactor(self)
        self.log_mode = log_mode

    # ---- validated properties --------------------------------------------
    @property
    def peer_port(self):
        return self._peer_port

    @peer_port.setter
    def peer_port(self, value):
        if not isinstance(value, int):
            raise TypeError('peer_port must be integer')
        self._peer_port = value

    @property
    def engine_mode(self):
        return self._engine_mode

    @engine_mode.setter
    def engine_mode(self, value):
        if value not in ('socket', 'ws'):
            raise ValueError('you must set "socket" or "ws"')
        self._engine_mode = value

    @property
    def log_mode(self):
        return self._log_mode

    @log_mode.setter
    def log_mode(self, value):
        if value not in ('stream', 'file'):
            raise ValueError('log_mode must be "stream" or "file"')
        if self._log_handler:
            LOGGER.removeHandler(self._log_handler)
        if value == 'file':
            handler = shared_handler(self.log_file)         # <name>-<date>.log, see Logs.py
        else:
            handler = logging.StreamHandler()
            handler.setFormatter(logging.Formatter(LOG_FORMAT))
        if handler not in LOGGER.handlers:
            LOGGER.addHandler(handler)
        LOGGER.setLevel(logging.DEBUG)
        self._log_handler, self._log_mode = handler, value

    # ---- lifecycle --------------------------------------------------------
    def connect_to_node(self, timeout=CONNECT_TIMEOUT):
        if self.connected:
            raise FCPError('You are connected')
        if not self.name_of_connection:
            self.name_of_connection = 'FCP_{0}_{1}'.format(
                strftime('%Y-%m-%dT%H-%M-%S', localtime()), get_a_uuid())

        self.reactor.stop()                         # whatever is left of an earlier connection
        self.reactor = Reactor(self)                # a new reactor for every connection
        self.node_request._dda_events.clear()       # the permissions belong to the connection
        self.connected_event.clear()
        self.reactor.start()
        try:
            self.node_request.say_hello()
            if not self.connected_event.wait(timeout):
                raise FCPError('Node did not answer ClientHello')
            self.node_request.watch_global()
        except Exception:
            self.reactor.stop()
            raise

    def disconnect_from_node(self):
        if not self.connected:
            self.reactor.stop()                     # make sure nothing is left open
            raise FCPError('You are not connected')
        try:
            self.node_request.disconnect()
            time.sleep(0.2)                         # let the Disconnect message leave the socket
        except FCPError:
            pass
        self.reactor.stop()
        self.connected = False
        self.connected_event.clear()

    def reconnect_to_node(self):
        """Close what is left of the connection (also after the reactor stopped on its own) and connect again."""
        if self.connected:
            self.disconnect_from_node()
        else:
            self.reactor.stop()
        self.connect_to_node()
