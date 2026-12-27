# Copyright 2026 Marco Armijo (R-Mijo)
# SPDX-License-Identifier: Apache-2.0
"""Optional password for a key file (the restoration map).

A locked file is JSON: the session ID in the open, how the password was turned into a cipher key, and the
usual map, encrypted. The session ID is in every marker of the clean copy already, so it gives nothing away.
The password is never saved, logged or repeated in a message. Nobody can open a key without it.
"""
from __future__ import annotations
import base64
import hashlib
import json
import secrets
from threading import Lock
import unicodedata

from . import core

FORMAT = 2
SHORTEST, LONGEST = 12, 1024  # Characters.
MAX_LOCKED = core.MAX_BYTES * 4 // 3 + 4096  # Encrypted data is written as text, which makes it a third longer.
# OWASP's published minimum for scrypt. One try takes about a third of a second and 128 MB of memory.
_KDF = {'name': 'scrypt', 'n': 131072, 'r': 8, 'p': 1}
_CIPHER = 'AES-256-GCM'
_ONE_AT_A_TIME = Lock()  # So several requests together cannot use up the memory.
_WRONG = 'That password did not open this key. Check it and try again. If it is right, the file may be damaged.'
_BROKEN = 'This locked key is damaged or was not made by Scrubbee.'


class PasswordNeeded(ValueError):
    pass


def _password_bytes(password):
    """The same password gives the same bytes on every keyboard: an accented letter can be typed in two ways."""
    if not isinstance(password, str):
        raise ValueError('The password must be text.')
    try:
        return unicodedata.normalize('NFC', password).encode('utf8')
    except UnicodeEncodeError:
        raise ValueError('This password has a character that cannot be used. Choose another one.') from None


def check_password(password):
    """Raise ValueError if a new password cannot be used."""
    size = len(unicodedata.normalize('NFC', _password_bytes(password).decode('utf8')))
    if size < SHORTEST:
        raise ValueError(f'The password must have at least {SHORTEST} characters. Several words in a row work well.')
    if size > LONGEST:
        raise ValueError(f'The password can have at most {LONGEST} characters.')


def _cipher(password, salt):
    try:
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    except ImportError:
        raise ValueError('Passwords for keys need a part that is not installed (cryptography). '
                         'Run: python -m pip install . in the Scrubbee folder. Nothing was saved.') from None
    with _ONE_AT_A_TIME:
        key = hashlib.scrypt(password, salt=salt, n=_KDF['n'], r=_KDF['r'], p=_KDF['p'], maxmem=256 * 1024 * 1024, dklen=32)
    return AESGCM(key)


def _header(session_id, salt, nonce):
    return {'format': FORMAT, 'session_id': session_id, 'kdf': {**_KDF, 'salt': base64.b64encode(salt).decode('ascii')},
            'cipher': {'name': _CIPHER, 'nonce': base64.b64encode(nonce).decode('ascii')}}


def _signed(header):
    """The bytes that the cipher checks along with the content, so nobody can change the open part either."""
    return json.dumps(header, sort_keys=True, separators=(',', ':')).encode('ascii')


def is_locked(data):
    return isinstance(data, dict) and type(data.get('format')) is int and data['format'] == FORMAT


def lock(vault, password):
    """The content of a key file that opens only with this password."""
    check_password(password)
    content = vault.to_json()  # Also refuses a map that is too large to load again.
    salt, nonce = secrets.token_bytes(16), secrets.token_bytes(12)
    header = _header(vault.session_id, salt, nonce)
    sealed = _cipher(_password_bytes(password), salt).encrypt(nonce, content, _signed(header))
    return json.dumps({**header, 'ciphertext': base64.b64encode(sealed).decode('ascii')}, indent=2).encode('ascii')


def unlock(data, password):
    """Open a locked key, given as parsed JSON."""
    try:
        header = {name: value for name, value in data.items() if name != 'ciphertext'}
        salt, nonce, sealed = (base64.b64decode(value, validate=True) for value in (data['kdf']['salt'], data['cipher']['nonce'], data['ciphertext']))
        # Only the exact settings above are accepted. A file cannot ask for more memory or a weaker cipher.
        good = len(salt) == 16 and len(nonce) == 12 and len(sealed) >= 16 and _signed(header) == _signed(_header(data['session_id'], salt, nonce))
    except (AttributeError, KeyError, TypeError, ValueError, RecursionError):
        good = False
    if not good:
        raise ValueError(_BROKEN)
    if len(sealed) > core.MAX_BYTES + 16:
        raise ValueError('Restoration map exceeds size limit')
    if password is None or password == '':
        raise PasswordNeeded('This key is locked. Type its password.')
    password = _password_bytes(password)
    if len(password) > LONGEST * 4:
        raise ValueError(_WRONG)
    cipher = _cipher(password, salt)
    from cryptography.exceptions import InvalidTag
    try:
        content = cipher.decrypt(nonce, sealed, _signed(header))
    except InvalidTag:  # A wrong password and a damaged file look the same.
        raise ValueError(_WRONG) from None
    try:
        vault = core.ScrubVault.from_dict(json.loads(content))
    except (ValueError, RecursionError):
        raise ValueError(_BROKEN) from None
    if vault.session_id != data['session_id']:
        raise ValueError(_BROKEN)
    return vault
