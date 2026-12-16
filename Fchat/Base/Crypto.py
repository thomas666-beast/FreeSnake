"""
FCP API in Python created by James Axl 2018 (cleaned-up version).

For FCP documentation, see https://wiki.freenetproject.org/FCPv2

AES-256-GCM for the messages. A message is  nonce (12 bytes) + ciphertext + tag (16 bytes).
The address of the message is authenticated too, so a message cannot be moved to another number.
"""

import os
import secrets

from .Protocol import ChatError

NONCE_SIZE = 12
OVERHEAD = NONCE_SIZE + 16


def new_key():
    return secrets.token_hex(32)


def _aes(key_hex):
    try:
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    except ModuleNotFoundError:
        raise ModuleNotFoundError('cryptography module is required (pip install cryptography)')
    return AESGCM(bytes.fromhex(key_hex))


def encrypt(key_hex, plaintext, address):
    nonce = os.urandom(NONCE_SIZE)
    return nonce + _aes(key_hex).encrypt(nonce, plaintext, address.encode('utf-8'))


def decrypt(key_hex, data, address):
    if len(data) < OVERHEAD:
        raise ChatError('the message is too short')
    try:
        return _aes(key_hex).decrypt(data[:NONCE_SIZE], data[NONCE_SIZE:], address.encode('utf-8'))
    except Exception:
        raise ChatError('the message could not be decrypted (wrong key or changed data)') from None
