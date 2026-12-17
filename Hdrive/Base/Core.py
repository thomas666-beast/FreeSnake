"""
FCP API in Python created by James Axl 2018 (cleaned-up version).

For FCP documentation, see https://wiki.freenetproject.org/FCPv2

Core: configuration file + one connected Node for Hyphae Drive.
"""

import configparser
import os
from pathlib import Path

try:
    from Fcp.Node import Node
    from Fcp.Schema import get_a_uuid
except ModuleNotFoundError:
    raise ModuleNotFoundError('Fcp module is required')

PATH_HOME = str(Path.home())
# HYPHAE_DRIVE_HOME lets you run several users on one computer for tests
CONFIG_DIR = os.environ.get('HYPHAE_DRIVE_HOME') or '{0}/.config/hyphae/drive'.format(PATH_HOME)
CONFIG_FILE = '{0}/conf'.format(CONFIG_DIR)
DB_FILENAME = '{0}/drive.db'.format(CONFIG_DIR)
LOG_FILENAME = '{0}/drive.log'.format(CONFIG_DIR)
TEMP_DIR = '{0}/tmp'.format(CONFIG_DIR)

DEFAULT_HOST = '127.0.0.1'
DEFAULT_PORT = 9481
DEFAULT_ENGINE_MODE = 'socket'
DEFAULT_LOG = 'file'


class Core(object):
    def __init__(self):
        Path(CONFIG_DIR).mkdir(parents=True, exist_ok=True)
        if not Path(CONFIG_FILE).exists():
            self.set_config(host=DEFAULT_HOST,
                            port=DEFAULT_PORT,
                            name_of_connection='drive_{0}'.format(get_a_uuid()),
                            engine_mode=DEFAULT_ENGINE_MODE,
                            log=DEFAULT_LOG)

        config = self.get_config()
        self.node = Node(peer_addr=config['host'],
                         peer_port=config['port'],
                         log_mode=config['log'],
                         log_file=LOG_FILENAME)
        self.node.engine_mode = config['engine_mode']
        self.node.name_of_connection = config['name_of_connection']

    # ---- config -----------------------------------------------------------
    def get_config(self):
        """Return the configuration as a dict with lower case keys; port is an int."""
        parser = configparser.ConfigParser()
        parser.read(CONFIG_FILE)
        section = parser['DEFAULT']
        return {'host': section.get('HOST', DEFAULT_HOST),
                'port': int(section.get('PORT', DEFAULT_PORT)),
                'name_of_connection': section['NAME_OF_CONNECTION'],
                'engine_mode': section.get('ENGINE_MODE', DEFAULT_ENGINE_MODE),
                'log': section.get('LOG', DEFAULT_LOG)}

    def set_config(self, **changes):
        """Create or update the configuration. Only the given keys are changed."""
        known = {'host', 'port', 'name_of_connection', 'engine_mode', 'log'}
        unknown = set(changes) - known
        if unknown:
            raise ValueError('unknown config keys: {0}'.format(', '.join(sorted(unknown))))

        data = self.get_config() if Path(CONFIG_FILE).exists() else {}
        data.update(changes)

        parser = configparser.ConfigParser()
        parser['DEFAULT'] = {key.upper(): str(value) for key, value in data.items()}
        with open(CONFIG_FILE, 'w') as handle:
            parser.write(handle)

    # ---- node -------------------------------------------------------------
    @property
    def is_connected(self):
        return self.node.connected

    def connect_to_node(self):
        self.node.connect_to_node()

    def disconnect_from_node(self):
        self.node.disconnect_from_node()

    def reconnect_to_node(self):
        """Connect again after the connection was lost (the reactor stopped); also fine when connected."""
        self.node.reconnect_to_node()

    def __enter__(self):
        if not self.is_connected:
            self.connect_to_node()
        return self

    def __exit__(self, *exc):
        if self.is_connected:
            self.disconnect_from_node()

    @staticmethod
    def get_a_uuid(rounds=3):
        return 'drive_{0}'.format(get_a_uuid(rounds))
