# -*- coding: utf-8 -*-

"""
FCP API in Python created by James Axl 2018 (cleaned-up version).

For FCP documentation, see https://wiki.freenetproject.org/FCPv2

Manifest: the files that are inserted together under the site key.
"""

from .Links import SiteError
from .Logger import LOGGER

# 2.0 MiB: As used by the freenet default dir inserter.
# Reduced by 512 bytes per redirect. TODO: Add a larger side-container
# for additional medium-size files like images. Doing this here,
# because here we know what is linked in the index file.
DEFAULT_MAX_MANIFEST_SIZE_BYTES = 1024 * 1024 * 2


class Manifest(object):
    def __init__(self, files, default_index, version, max_size=DEFAULT_MAX_MANIFEST_SIZE_BYTES):
        self.all_files = list(files)
        self.default_index = default_index
        self.version = version
        self.max_size = max_size
        self.files = []          # inserted with the manifest
        self.size = 0

    def build(self):
        """Fill the manifest: index first, then html, then the rest while there is room.
        Returns the files that did not fit (they are uploaded separately)."""
        index = next((f for f in self.all_files if f.name == self.default_index), None)
        if index is None:
            raise SiteError('{0} is not in the list of files'.format(self.default_index))

        self.files = [index]
        self.size = index.size                     # the index counts, even when it is big

        others = [f for f in self.all_files if f is not index]
        html_first = ([f for f in others if f.metadata_content_type == 'text/html'] +
                      [f for f in others if f.metadata_content_type != 'text/html'])
        for _file in html_first:
            if self.size + _file.size < self.max_size:
                self.files.append(_file)
                self.size += _file.size

        remaining = [f for f in self.all_files if f not in self.files]
        LOGGER.info('MAKE MANIFEST: %d FILES IN MANIFEST, %d SEPARATE', len(self.files), len(remaining))
        return remaining

    def upload(self, node_request, prv, identifier, directory, callback=None, timeout=None):
        """Insert the manifest under '<prv>-<version>' and return the site URI.

        `directory` is the folder that contains the manifest files (the temp copy):
        the node checks its DDA permission there.
        """
        job = node_request.put_complex_directory_files(
            uri='{0}-{1}'.format(prv, self.version),
            identifier=identifier,
            global_queue=True,
            default_name=self.default_index,
            directory=directory,
            manifest_files=[{'name': f.name, 'path': f.path,
                             'metadata_content_type': f.metadata_content_type} for f in self.files],
            callback=callback)

        result = job.wait(timeout)
        if not isinstance(result, dict) or result.get('header') != 'PutSuccessful':
            result = result if isinstance(result, dict) else {}
            raise SiteError('manifest upload failed: code={0} {1} {2}'.format(
                result.get('Code'), result.get('CodeDescription'), result.get('ExtraDescription', '')))
        return result['URI']
