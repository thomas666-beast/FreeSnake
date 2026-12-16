# -*- coding: utf-8 -*-

"""
FCP API in Python created by James Axl 2018 (cleaned-up version).

For FCP documentation, see https://wiki.freenetproject.org/FCPv2
"""
import logging

LOGGER = logging.getLogger('FWebSite')
LOGGER.setLevel(logging.DEBUG)

# do not add a second handler when the module is imported twice / reloaded
if not LOGGER.handlers:
    _handler = logging.StreamHandler()
    _handler.setFormatter(logging.Formatter('%(levelname)s %(asctime)s %(message)s'))
    LOGGER.addHandler(_handler)
