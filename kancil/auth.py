"""Parent PIN: hashing, unlock sessions and brute-force backoff.

Kancil is a soft layer on a computer and account that belong to the child, so
the account password is the child's. Parents authenticate with their own
Kancil PIN instead, set at runtime from the Kancil Control Center:

  - before a PIN exists, a caller may only manage their own account;
  - once set, managing needs an unlock with the PIN (or root);
  - a forgotten PIN is reset from a terminal (`sudo kancilctl reset-pin`).

The PIN is stored as a salted scrypt hash, root-only. No gi imports, so this
is unit tested with plain Python.
"""

import hashlib
import hmac
import os
import time

MIN_PIN_LENGTH = 4
MAX_PIN_LENGTH = 64

# scrypt cost; ~50 ms here, and wrong guesses are slowed down further below.
_SCRYPT = {'n': 2 ** 14, 'r': 8, 'p': 1}

# How long an unlock lasts for one Control Center connection.
UNLOCK_SECONDS = 10 * 60

# Free attempts before waiting; then 2, 4, 8 … seconds, at most this long.
FREE_ATTEMPTS = 3
MAX_LOCKOUT_SECONDS = 300


class PinError(ValueError):
    """The PIN given by a caller is not acceptable."""


def validate_pin(pin):
    if not isinstance(pin, str):
        raise PinError('the PIN must be text')
    if len(pin) < MIN_PIN_LENGTH:
        raise PinError(f'the PIN must have at least {MIN_PIN_LENGTH} characters')
    if len(pin) > MAX_PIN_LENGTH:
        raise PinError(f'the PIN must have at most {MAX_PIN_LENGTH} characters')
    if pin != pin.strip() or any(ord(c) < 32 for c in pin):
        raise PinError('the PIN cannot start or end with spaces, or contain control characters')
    return pin


def hash_pin(pin, salt=None):
    validate_pin(pin)
    salt = salt if salt is not None else os.urandom(16)
    digest = hashlib.scrypt(pin.encode('utf-8'), salt=salt, dklen=32, **_SCRYPT)
    return {'scheme': 'scrypt', 'salt': salt.hex(), 'hash': digest.hex(), **_SCRYPT}


def verify_pin(record, pin):
    if not record or record.get('scheme') != 'scrypt' or not isinstance(pin, str):
        return False
    try:
        salt = bytes.fromhex(record['salt'])
        expected = bytes.fromhex(record['hash'])
        digest = hashlib.scrypt(pin.encode('utf-8'), salt=salt, dklen=len(expected),
                                n=int(record['n']), r=int(record['r']), p=int(record['p']))
    except (KeyError, ValueError, TypeError):
        return False
    return hmac.compare_digest(digest, expected)


class Backoff:
    """Slows down PIN guessing: after FREE_ATTEMPTS wrong PINs, each further
    wrong one doubles the wait, up to MAX_LOCKOUT_SECONDS."""

    def __init__(self, clock=time.monotonic):
        self._clock = clock
        self._failures = 0
        self._until = 0.0

    def wait_seconds(self):
        return max(0, int(round(self._until - self._clock())))

    def failed(self):
        self._failures += 1
        if self._failures >= FREE_ATTEMPTS:
            delay = min(MAX_LOCKOUT_SECONDS, 2 ** (self._failures - FREE_ATTEMPTS + 1))
            self._until = self._clock() + delay

    def succeeded(self):
        self._failures = 0
        self._until = 0.0


class UnlockTable:
    """Which D-Bus connections (unique names, never reused) are unlocked."""

    def __init__(self, clock=time.monotonic, ttl=UNLOCK_SECONDS):
        self._clock = clock
        self._ttl = ttl
        self._until = {}

    def unlock(self, name):
        self._until[name] = self._clock() + self._ttl

    def lock(self, name):
        self._until.pop(name, None)

    def lock_all(self):
        self._until.clear()

    def is_unlocked(self, name):
        until = self._until.get(name)
        if until is None:
            return False
        if until <= self._clock():
            del self._until[name]
            return False
        return True
