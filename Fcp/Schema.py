# -*- coding: utf-8 -*-
"""
FCP API in Python created by James Axl 2018 (cleaned-up version).

For FCP documentation, see https://wiki.freenetproject.org/FCPv2

Client -> node messages are described by small tables (``Opt`` objects) and
rendered by one function, ``_compose``.  Adding a new option is one line.

Every builder returns ``bytes`` (or ``(bytes, identifier)`` for requests that
the node answers asynchronously) and raises ``ValueError`` on bad input.
"""

import base64
import hashlib
import re
import uuid
from dataclasses import dataclass, field
from pathlib import Path

try:
    from cerberus import Validator
except ModuleNotFoundError:
    raise ModuleNotFoundError('cerberus module is required')


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------
def get_a_uuid(rounds=3):
    """URL safe random identifier; ``rounds`` * 22 characters long."""
    return ''.join(base64.urlsafe_b64encode(uuid.uuid4().bytes).decode().rstrip('=')
                   for _ in range(rounds))


_KEY_RE = re.compile(r'^(CHK|SSK|USK|KSK)@.+')


def check_freenet_key(uri):
    """Very small sanity check for a Freenet URI (not a full parser)."""
    return bool(_KEY_RE.match(uri or ''))


def _guess_mime_file(path):
    import magic  # imported lazily: only needed for uploads from disk
    return magic.from_file(str(path), mime=True)


def _guess_mime_buffer(data):
    import magic
    return magic.from_buffer(data, mime=True)


def _sha256dda(node_identifier, identifier, path):
    """Hash that lets a client bypass TestDDA for one file (idea by Arnebab)."""
    with open(path, 'rb') as handle:
        content = handle.read()
    return hashlib.sha256(b'-'.join([node_identifier.encode('utf-8'),
                                     identifier.encode('utf-8'),
                                     content])).digest()


def _to_bytes(value):
    return value if isinstance(value, (bytes, bytearray)) else str(value).encode('utf-8')


# --------------------------------------------------------------------------
# Table driven message builder
# --------------------------------------------------------------------------
@dataclass(frozen=True)
class Opt:
    key: str                      # name on the wire, e.g. 'MaxRetries'
    type: object = 'string'       # cerberus type
    default: object = None        # None -> field is omitted when not given
    required: bool = False
    rules: dict = field(default_factory=dict)


def O(key, type='string', default=None, required=False, **rules):
    return Opt(key, type, default, required, rules)


def _fmt(value):
    if isinstance(value, bool):
        return 'true' if value else 'false'
    return str(value)


def _schema(specs, with_identifier):
    schema = {}
    for name, opt in specs.items():
        rule = {'type': opt.type, 'required': opt.required}
        if opt.required and opt.type == 'string':
            rule['empty'] = False
        rule.update(opt.rules)
        schema[name] = rule
    if with_identifier:
        schema['identifier'] = {'type': 'string', 'required': False}
    return schema


def _compose(header, specs, kw, codecs=None, with_identifier=False):
    """Validate ``kw`` against ``specs`` and return ``(lines, identifier)``."""
    kw = dict(kw)
    if 'ignore_usk_date_hints' in kw:                       # old spelling
        kw['ignore_usk_datehints'] = kw.pop('ignore_usk_date_hints')

    validator = Validator(_schema(specs, with_identifier))
    if not validator.validate(kw):
        raise ValueError(validator.errors)

    if 'persistence' in specs and kw.get('global_queue'):
        kw['persistence'] = 'forever'                       # global queue must persist
    if 'dont_compress' in specs:
        if kw.get('dont_compress'):
            kw.pop('codecs', None)
        elif not kw.get('codecs') and codecs:
            kw['codecs'] = codecs

    lines = [header]
    identifier = None
    if with_identifier:
        identifier = kw.get('identifier') or get_a_uuid()
        lines.append('Identifier={0}'.format(identifier))

    for name, opt in specs.items():
        if opt.key is None:                                 # validated only, rendered by caller
            continue
        value = kw.get(name, opt.default)
        if value is not None:
            lines.append('{0}={1}'.format(opt.key, _fmt(value)))
    return lines, identifier


def _finish(lines):
    return ('\n'.join(lines + ['EndMessage']) + '\n').encode('utf-8')


def _simple(header, specs, kw):
    lines, _ = _compose(header, specs, kw)
    return _finish(lines)


# --------------------------------------------------------------------------
# Option tables
# --------------------------------------------------------------------------
PERSISTENCE = ['connection', 'forever', 'reboot']
TRUST = ['LOW', 'NORMAL', 'HIGH']
VISIBILITY = ['NO', 'NAME_ONLY', 'YES']

PUT_COMMON = {
    'verbosity': O('Verbosity', 'integer', 0),
    'max_retries': O('MaxRetries', 'integer', -1, min=-1, max=999999),
    'priority_class': O('PriorityClass', 'integer', 2, min=0, max=6),
    'get_chk_only': O('GetCHKOnly', 'boolean', False),
    'global_queue': O('Global', 'boolean', False),
    'dont_compress': O('DontCompress', 'boolean', False),
    'codecs': O('Codecs'),
    'client_token': O('ClientToken'),
    'persistence': O('Persistence', 'string', 'connection', allowed=PERSISTENCE),
    'early_encode': O('EarlyEncode', 'boolean', False),
    'fork_on_cacheable': O('ForkOnCacheable', 'boolean', True),
    'extra_inserts_single_block': O('ExtraInsertsSingleBlock', 'integer', min=0, max=10),
    'extra_inserts_splitfile_header_block': O('ExtraInsertsSplitfileHeaderBlock', 'integer', min=0, max=10),
    'compatibility_mode': O('CompatibilityMode'),
    'local_request_only': O('LocalRequestOnly', 'boolean', False),
    'override_splitfile_crypto_key': O('OverrideSplitfileCryptoKey'),
    'real_time_flag': O('RealTimeFlag', 'boolean', False),
    'metadata_threshold': O('MetadataThreshold', 'integer', -1),
}

CLIENT_PUT = {
    **PUT_COMMON,
    'uri': O('URI', required=True),
    'binary_blob': O('BinaryBlob', 'boolean', False),
    'target_filename': O('TargetFilename'),
}

COMPLEX_DIR = {
    **PUT_COMMON,
    'uri': O('URI', required=True),
    'binary_blob': O('BinaryBlob', 'boolean', False),
    'default_name': O('DefaultName', required=True),
}

GET_COMMON = {
    'uri': O('URI', required=True),
    'ignore_ds': O('IgnoreDS', 'boolean', False),
    'ds_only': O('DSOnly', 'boolean', False),
    'verbosity': O('Verbosity', 'integer'),
    'priority_class': O('PriorityClass', 'integer', 2, min=0, max=6),
    'max_size': O('MaxSize', 'integer'),
    'global_queue': O('Global', 'boolean', False),
    'max_temp_size': O('MaxTempSize', 'integer'),
    'max_retries': O('MaxRetries', 'integer'),
    'client_token': O('ClientToken'),
    'persistence': O('Persistence', 'string', 'connection', allowed=PERSISTENCE),
    'binary_blob': O('BinaryBlob', 'boolean'),
    'filter_data': O('FilterData', 'boolean', False),
    'initial_metadata_data_length': O('InitialMetadataDataLength', 'integer'),
}


class FromClientToNode(object):
    """Requests from client to node."""

    # ---- connection -------------------------------------------------------
    @staticmethod
    def client_hello(**kw):
        return _simple('ClientHello', {
            'name': O('Name', required=True),
            'expected_version': O('ExpectedVersion', required=True),
        }, kw)

    @staticmethod
    def watch_global():
        # the original code had the typo 'nIdentifier'
        return _finish(['WatchGlobal', 'Identifier=__global'])

    @staticmethod
    def disconnect():
        return _finish(['Disconnect'])

    @staticmethod
    def generate_keys():
        identifier = get_a_uuid()
        return _finish(['GenerateSSK', 'Identifier={0}'.format(identifier)]), identifier

    # ---- peers ------------------------------------------------------------
    @staticmethod
    def list_peer(**kw):
        return _simple('ListPeer', {
            'node_identifier': O('NodeIdentifier', required=True),
            'with_volatile': O('WithVolatile', 'boolean', False),
            'with_metadata': O('WithMetadata', 'boolean', False),
        }, kw)

    @staticmethod
    def list_peers(**kw):
        return _simple('ListPeers', {
            'with_volatile': O('WithVolatile', 'boolean', False),
            'with_metadata': O('WithMetadata', 'boolean', False),
        }, kw)

    @staticmethod
    def list_peer_notes(**kw):
        return _simple('ListPeerNotes', {'node_identifier': O('NodeIdentifier', required=True)}, kw)

    @staticmethod
    def add_peer_from_file(**kw):
        lines, _ = _compose('AddPeer', {
            'trust': O('Trust', required=True, allowed=TRUST),
            'visibility': O('Visibility', required=True, allowed=VISIBILITY),
            'file_path': O('File', required=True),
        }, kw)
        if not Path(kw['file_path']).exists():
            raise FileNotFoundError('File not found: {0}'.format(kw['file_path']))
        return _finish(lines)

    @staticmethod
    def add_peer_from_uri(**kw):
        return _simple('AddPeer', {
            'trust': O('Trust', required=True, allowed=TRUST),
            'visibility': O('Visibility', required=True, allowed=VISIBILITY),
            'url': O('URL', required=True),
        }, kw)

    @staticmethod
    def add_peer_from_data(**kw):
        return _simple('AddPeer', {
            'trust': O('Trust', required=True, allowed=TRUST),
            'visibility': O('Visibility', required=True, allowed=VISIBILITY),
            'physical_udp': O('physical.udp', required=True),
            'last_good_version': O('lastGoodVersion', required=True),
            'ark_pub_url': O('ark.pubURI', required=True),
            'ark_number': O('ark.number', 'integer', required=True),
            'identity': O('identity', required=True),
            'my_name': O('myName', required=True),
            'base64': O('base64', 'boolean', False),
            'location': O('location', required=True),
            'test_net': O('testnet', 'boolean', False),
            'version': O('version', required=True),   # was written as 'URL=' before
        }, kw)

    @staticmethod
    def modify_peer(**kw):
        return _simple('ModifyPeer', {
            'node_identifier': O('NodeIdentifier', required=True),
            'allow_local_addresses': O('AllowLocalAddresses', 'boolean'),
            'is_disabled': O('IsDisabled', 'boolean'),
            'is_listen_only': O('IsListenOnly', 'boolean'),
            'is_burst_only': O('IsBurstOnly', 'boolean'),
            'ignore_source_port': O('IgnoreSourcePort', 'boolean'),
        }, kw)

    @staticmethod
    def modify_peer_note(**kw):
        """note_text is plain text here; it is base64 encoded for the node."""
        lines, _ = _compose('ModifyPeerNote', {
            'node_identifier': O('NodeIdentifier', required=True),
            'note_text': O('NoteText', required=True),
            'peer_note_type': O('PeerNoteType', 'integer', 1),
        }, kw)
        lines = [('NoteText=' + base64.b64encode(kw['note_text'].encode('utf-8')).decode())
                 if line.startswith('NoteText=') else line for line in lines]
        return _finish(lines)

    @staticmethod
    def remove_peer(**kw):
        return _simple('RemovePeer', {'node_identifier': O('NodeIdentifier', required=True)}, kw)

    # ---- node / config / plugins -----------------------------------------
    @staticmethod
    def get_node(**kw):
        return _simple('GetNode', {
            'give_opennet_ref': O('GiveOpennetRef', 'boolean'),
            'with_private': O('WithPrivate', 'boolean'),
            'with_volatile': O('WithVolatile', 'boolean'),
        }, kw)

    @staticmethod
    def get_config(**kw):
        return _simple('GetConfig', {
            'with_current': O('WithCurrent', 'boolean'),
            'with_defaults': O('WithDefaults', 'boolean'),
            'with_sort_order': O('WithSortOrder', 'boolean'),
            'with_expert_flag': O('WithExpertFlag', 'boolean'),
            'with_force_write_flag': O('WithForceWriteFlag', 'boolean'),
            'with_short_description': O('WithShortDescription', 'boolean'),
            'with_long_description': O('WithLongDescription', 'boolean'),
            'with_data_types': O('WithDataTypes', 'boolean'),
        }, kw)

    @staticmethod
    def load_plugin(**kw):
        lines, _ = _compose('LoadPlugin', {
            'plugin_url': O('PluginURL', required=True),
            'url_type': O('URLType', required=True),
            'store': O('Store', ['string', 'boolean'], required=True),
            'source': O('Source'),
        }, kw, with_identifier=True)
        return _finish(lines)

    @staticmethod
    def reload_plugin(**kw):
        lines, _ = _compose('ReloadPlugin', {
            'plugin_name': O('PluginName', required=True),
            'max_wait_time': O('MaxWaitTime', ['string', 'integer'], required=True),
            'purge': O('Purge', ['string', 'boolean'], required=True),
            'store': O('Store', ['string', 'boolean'], required=True),
        }, kw, with_identifier=True)
        return _finish(lines)

    @staticmethod
    def _todo(*args, **kw):
        raise NotImplementedError('under construction')

    modify_config = remove_plugin = get_plugin_info = fcp_plugin_message = _todo
    watch_feeds = subscribe_usk = unsubscribe_usk = _todo
    list_persistent_requests = modify_persistent_request = shutdown = _todo

    # ---- TestDDA ----------------------------------------------------------
    @staticmethod
    def test_dda_request(**kw):
        return _simple('TestDDARequest', {
            'directory': O('Directory', required=True),
            'read': O('WantReadDirectory', 'boolean', required=True),
            'write': O('WantWriteDirectory', 'boolean', required=True),
        }, kw)

    @staticmethod
    def test_dda_response(**kw):
        return _simple('TestDDAResponse', {
            'directory': O('Directory', required=True),
            'read_content': O('ReadContent'),
            'read_filename': O('ReadFilename'),
        }, kw)

    # ---- put --------------------------------------------------------------
    @staticmethod
    def put_data(compression_codecs, **kw):
        """ClientPut with direct data (str or bytes)."""
        specs = {**CLIENT_PUT,
                 'metadata_content_type': O('Metadata.ContentType', 'string', 'application/octet-stream'),
                 'ignore_usk_datehints': O('IgnoreUSKDatehints', 'boolean'),
                 'data': O(None, ['string', 'binary'], required=True)}
        lines, identifier = _compose('ClientPut', specs, kw,
                                     codecs=compression_codecs, with_identifier=True)
        payload = _to_bytes(kw['data'])
        lines += ['UploadFrom=direct', 'DataLength={0}'.format(len(payload)), 'Data']
        # the data follows the "Data" line directly (no EndMessage, no trailing newline)
        return ('\n'.join(lines) + '\n').encode('utf-8') + payload, identifier

    @staticmethod
    def put_file(node_identifier, compression_codecs, **kw):
        """ClientPut from a file on disk (uses the TestDDA bypass hash)."""
        if not node_identifier:
            raise ValueError('node_identifier is required')
        specs = {**CLIENT_PUT, 'file_path': O('Filename', required=True)}
        lines, identifier = _compose('ClientPut', specs, kw,
                                     codecs=compression_codecs, with_identifier=True)
        file_path = kw['file_path']
        if not Path(file_path).exists():
            raise FileNotFoundError('File not found: {0}'.format(file_path))
        file_hash = base64.b64encode(_sha256dda(node_identifier, identifier, file_path)).decode()
        lines += ['FileHash={0}'.format(file_hash),
                  'Metadata.ContentType={0}'.format(_guess_mime_file(file_path)),
                  'UploadFrom=disk']
        return _finish(lines), identifier

    @staticmethod
    def put_redirect(**kw):
        specs = {**CLIENT_PUT,
                 'target_uri': O('TargetURI', required=True),
                 'metadata_content_type': O('Metadata.ContentType', 'string', 'application/octet-stream')}
        lines, identifier = _compose('ClientPut', specs, kw, with_identifier=True)
        lines.append('UploadFrom=redirect')
        return _finish(lines), identifier

    @staticmethod
    def put_complex_directory_files(compression_codecs, **kw):
        """Upload a site / directory from disk (manifest)."""
        specs = {**COMPLEX_DIR,
                 'directory': O(None, required=True),
                 'manifest_files': O(None, 'list')}
        lines, identifier = _compose('ClientPutComplexDir', specs, kw,
                                     codecs=compression_codecs, with_identifier=True)
        directory = Path(kw['directory'])
        if not directory.is_dir():
            raise FileNotFoundError('directory not found: {0}'.format(directory))

        manifest = kw.get('manifest_files')
        if manifest:
            entries = [(f['name'], f['path'], f['metadata_content_type']) for f in manifest]
            names = [name for name, _, _ in entries]
            for _, path, _ in entries:
                if Path(path).is_dir():
                    raise ValueError('{0} is a sub-folder'.format(path))
        else:
            files = sorted(directory.glob('*'))
            for path in files:
                if path.is_dir():
                    raise ValueError('{0} is a sub-folder'.format(path))
            entries = [(p.name, p.as_posix(), _guess_mime_file(p)) for p in files]
            names = [name for name, _, _ in entries]

        if kw['default_name'] not in names:
            raise FileNotFoundError('{0} is not found in {1}'.format(kw['default_name'], directory))

        for index, (name, path, mime) in enumerate(entries):
            lines += ['Files.{0}.Name={1}'.format(index, name),
                      'Files.{0}.UploadFrom=disk'.format(index),
                      'Files.{0}.Filename={1}'.format(index, path),
                      'Files.{0}.Metadata.ContentType={1}'.format(index, mime)]
        return _finish(lines), identifier

    @staticmethod
    def put_complex_directory_redirect(compression_codecs, **kw):
        specs = {**COMPLEX_DIR, 'target_uri_list': O(None, 'list', required=True)}
        lines, identifier = _compose('ClientPutComplexDir', specs, kw,
                                     codecs=compression_codecs, with_identifier=True)
        targets = kw['target_uri_list']
        if not any(t['name'] == kw['default_name'] for t in targets):
            raise ValueError('default_name must exist in "target_uri_list"')
        for index, target in enumerate(targets):
            lines += ['Files.{0}.Name={1}'.format(index, target['name']),
                      'Files.{0}.UploadFrom=redirect'.format(index),
                      'Files.{0}.TargetURI={1}'.format(index, target['uri'])]
        return _finish(lines), identifier

    @staticmethod
    def put_complex_directory_data(compression_codecs, **kw):
        """Upload a site from memory: data_list = [{'name': ..., 'content': str|bytes}]."""
        specs = {**COMPLEX_DIR, 'data_list': O(None, 'list', required=True)}
        lines, identifier = _compose('ClientPutComplexDir', specs, kw,
                                     codecs=compression_codecs, with_identifier=True)
        data_list = kw['data_list']
        if not any(item['name'] == kw['default_name'] for item in data_list):
            raise FileNotFoundError('DefaultFile: {0} not found in data_list'.format(kw['default_name']))

        blobs = []
        for index, item in enumerate(data_list):
            content = _to_bytes(item['content'])
            blobs.append(content)
            lines += ['Files.{0}.Name={1}'.format(index, item['name']),
                      'Files.{0}.UploadFrom=direct'.format(index),
                      'Files.{0}.DataLength={1}'.format(index, len(content)),       # bytes, not characters
                      'Files.{0}.Metadata.ContentType={1}'.format(index, _guess_mime_buffer(content))]
        # with direct files the message ends with "Data" and the blobs follow
        return ('\n'.join(lines + ['Data']) + '\n').encode('utf-8') + b''.join(blobs), identifier

    @staticmethod
    def put_directory_disk(**kw):
        specs = {k: v for k, v in PUT_COMMON.items()}
        specs.update({
            'uri': O('URI', required=True),
            'directory': O('Filename', required=True),
            'default_name': O('DefaultName'),
            'allow_unreadable_files': O('AllowUnreadableFiles', 'boolean'),
            'include_hidden_files': O('IncludeHiddenFiles', 'boolean'),   # was 'includeHiddenFiles'
            'ignore_usk_datehints': O('IgnoreUSKDatehints', 'boolean'),
            'write_to_client_cache': O('WriteToClientCache', 'boolean'),
        })
        lines, identifier = _compose('ClientPutDiskDir', specs, kw, with_identifier=True)
        directory = Path(kw['directory'])
        if not directory.is_dir():
            raise FileNotFoundError('directory not found: {0}'.format(directory))
        default_name = kw.get('default_name')
        if default_name and not (directory / default_name).exists():
            raise FileNotFoundError('File not found: {0}'.format(default_name))
        return _finish(lines), identifier

    # ---- get --------------------------------------------------------------
    @staticmethod
    def get_data(**kw):
        lines, identifier = _compose('ClientGet', GET_COMMON, kw, with_identifier=True)
        lines.append('ReturnType=direct')
        return _finish(lines), identifier

    @staticmethod
    def get_stream(stream, **kw):
        if stream is None:
            raise ValueError('stream must not be None')
        if not hasattr(stream, 'write'):
            raise ValueError("stream must be a file object, e.g. open('name.ext', 'ab')")
        if getattr(stream, 'mode', None) != 'ab':
            raise ValueError("stream must be opened with mode 'ab'")
        if stream.tell():
            raise ValueError('File is not empty')
        lines, identifier = _compose('ClientGet', GET_COMMON, kw, with_identifier=True)
        lines.append('ReturnType=direct')
        return _finish(lines), identifier

    @staticmethod
    def get_file(**kw):
        specs = {**GET_COMMON,
                 'filename': O('Filename', required=True),
                 'temp_filename': O('TempFilename')}
        lines, identifier = _compose('ClientGet', specs, kw, with_identifier=True)
        lines.append('ReturnType=disk')
        return _finish(lines), identifier

    # ---- request queue ----------------------------------------------------
    @staticmethod
    def get_request_status(identifier, global_queue=True):
        return _finish(['GetRequestStatus', 'Identifier={0}'.format(identifier),
                        'Persistence=forever', 'Global={0}'.format(_fmt(global_queue))])

    @staticmethod
    def remove_request(identifier, global_queue=True):
        return _finish(['RemovePersistentRequest', 'Identifier={0}'.format(identifier),
                        'Global={0}'.format(_fmt(global_queue))])
