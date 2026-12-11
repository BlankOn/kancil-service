import unittest

from kancil.auth import (
    MAX_LOCKOUT_SECONDS, Backoff, PinError, UnlockTable, hash_pin, validate_pin, verify_pin,
)


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


class PinTest(unittest.TestCase):
    def test_hash_and_verify(self):
        record = hash_pin('2468')
        self.assertTrue(verify_pin(record, '2468'))
        self.assertFalse(verify_pin(record, '2469'))
        self.assertFalse(verify_pin(record, ''))
        self.assertNotIn('2468', str(record))
        # Salted: the same PIN hashes differently each time.
        self.assertNotEqual(hash_pin('2468')['hash'], record['hash'])

    def test_bad_records_never_verify(self):
        for record in [None, {}, {'scheme': 'md5'}, {'scheme': 'scrypt', 'salt': 'zz'}]:
            self.assertFalse(verify_pin(record, '2468'))

    def test_validate_pin(self):
        self.assertEqual(validate_pin('1234'), '1234')
        self.assertEqual(validate_pin('kancil sayang'), 'kancil sayang')
        for bad in ['', '123', ' 1234', '1234 ', 'a\nb12', 'x' * 65, 1234, None]:
            with self.subTest(pin=bad), self.assertRaises(PinError):
                validate_pin(bad)


class BackoffTest(unittest.TestCase):
    def test_free_attempts_then_doubling(self):
        clock = Clock()
        backoff = Backoff(clock)
        backoff.failed()
        backoff.failed()
        self.assertEqual(backoff.wait_seconds(), 0)
        backoff.failed()
        self.assertEqual(backoff.wait_seconds(), 2)
        backoff.failed()
        self.assertEqual(backoff.wait_seconds(), 4)
        clock.now += 4
        self.assertEqual(backoff.wait_seconds(), 0)
        for _ in range(20):
            backoff.failed()
        self.assertEqual(backoff.wait_seconds(), MAX_LOCKOUT_SECONDS)
        backoff.succeeded()
        self.assertEqual(backoff.wait_seconds(), 0)


class UnlockTableTest(unittest.TestCase):
    def test_unlock_expires(self):
        clock = Clock()
        table = UnlockTable(clock, ttl=600)
        self.assertFalse(table.is_unlocked(':1.5'))
        table.unlock(':1.5')
        self.assertTrue(table.is_unlocked(':1.5'))
        self.assertFalse(table.is_unlocked(':1.6'))
        clock.now += 601
        self.assertFalse(table.is_unlocked(':1.5'))
        table.unlock(':1.7')
        table.lock(':1.7')
        self.assertFalse(table.is_unlocked(':1.7'))


if __name__ == '__main__':
    unittest.main()
