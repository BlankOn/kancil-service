import unittest

from kancil.policy import validate_policy
from kancil.status import build_status, countable_seconds, crossed_thresholds, passed_thresholds
from kancil.usage import UsageLedger


class UsageLedgerTest(unittest.TestCase):
    def test_counts_per_day_and_resets_on_a_new_date(self):
        ledger = UsageLedger()
        ledger.add_used('ani', '2026-12-11', 30)
        ledger.add_used('ani', '2026-12-11', 15.5)
        ledger.grant_extra('ani', '2026-12-11', 600)
        self.assertEqual(ledger.used('ani', '2026-12-11'), 45.5)
        self.assertEqual(ledger.extra('ani', '2026-12-11'), 600)

        ledger.add_used('ani', '2026-12-12', 10)
        self.assertEqual(ledger.used('ani', '2026-12-12'), 10)
        self.assertEqual(ledger.extra('ani', '2026-12-12'), 0)
        self.assertEqual(ledger.used('ani', '2026-12-11'), 0)

    def test_remaining(self):
        ledger = UsageLedger()
        self.assertIsNone(ledger.remaining('ani', '2026-12-11', None))
        self.assertEqual(ledger.remaining('ani', '2026-12-11', 60), 3600)
        ledger.add_used('ani', '2026-12-11', 3500)
        self.assertEqual(ledger.remaining('ani', '2026-12-11', 60), 100)
        ledger.add_used('ani', '2026-12-11', 500)
        self.assertEqual(ledger.remaining('ani', '2026-12-11', 60), 0)
        ledger.grant_extra('ani', '2026-12-11', 900)
        self.assertEqual(ledger.remaining('ani', '2026-12-11', 60), 500)

    def test_ignores_negative_amounts(self):
        ledger = UsageLedger()
        ledger.add_used('ani', '2026-12-11', -100)
        ledger.grant_extra('ani', '2026-12-11', -100)
        self.assertEqual(ledger.used('ani', '2026-12-11'), 0)
        self.assertEqual(ledger.extra('ani', '2026-12-11'), 0)

    def test_round_trip_and_damaged_entries(self):
        ledger = UsageLedger()
        ledger.add_used('ani', '2026-12-11', 42)
        again = UsageLedger(ledger.to_dict())
        self.assertEqual(again.used('ani', '2026-12-11'), 42)

        damaged = UsageLedger({'ani': {'used': 5}, 'budi': 'nope',
                               'cici': {'date': '2026-12-11', 'used': 'x'},
                               'dodi': {'date': '2026-12-11', 'used': 7}})
        self.assertEqual(damaged.used('dodi', '2026-12-11'), 7)
        self.assertEqual(damaged.used('ani', '2026-12-11'), 0)


class AppUsageTest(unittest.TestCase):
    def test_per_app_time_and_extra(self):
        ledger = UsageLedger()
        ledger.add_app_used('ani', '2026-12-12', 'tuxpaint', 600)
        ledger.add_app_used('ani', '2026-12-12', 'tuxpaint.desktop', 300)
        ledger.add_app_used('ani', '2026-12-12', '', 100)  # unknown app: not per app
        self.assertEqual(ledger.app_used('ani', '2026-12-12', 'tuxpaint'), 900)
        self.assertEqual(ledger.apps_used('ani', '2026-12-12'), {'tuxpaint.desktop': 900})
        self.assertEqual(ledger.app_remaining('ani', '2026-12-12', 'tuxpaint', 20), 300)
        ledger.grant_app_extra('ani', '2026-12-12', 'tuxpaint', 600)
        self.assertEqual(ledger.app_remaining('ani', '2026-12-12', 'tuxpaint', 20), 900)
        self.assertIsNone(ledger.app_remaining('ani', '2026-12-12', 'tuxpaint', None))
        # New day, fresh counters; round trip keeps them.
        again = UsageLedger(ledger.to_dict())
        self.assertEqual(again.app_used('ani', '2026-12-12', 'tuxpaint'), 900)
        self.assertEqual(again.app_used('ani', '2026-12-13', 'tuxpaint'), 0)


class StatusTest(unittest.TestCase):
    def test_app_limits_in_status(self):
        policy = validate_policy({'mode': 'school', 'app_limits': {'tuxpaint': 10, 'gcompris': 30}})
        ledger = UsageLedger()
        ledger.add_app_used('ani', '2026-12-12', 'tuxpaint', 600)
        ledger.add_app_used('ani', '2026-12-12', 'gcompris', 60)
        status = build_status('ani', policy, ledger, '2026-12-12', 600)
        self.assertEqual(status['apps']['tuxpaint.desktop']['remaining_seconds'], 0)
        self.assertEqual(status['apps']['gcompris.desktop']['remaining_seconds'], 1740)
        self.assertEqual(status['apps_time_up'], ['tuxpaint.desktop'])
        self.assertEqual(status['app_usage_today'],
                         {'gcompris.desktop': 60, 'tuxpaint.desktop': 600})
        # Per-app time up does not end the whole day.
        self.assertTrue(status['can_use'])

    def test_unmanaged_user(self):
        status = build_status('papa', None, UsageLedger(), '2026-12-11', 600)
        self.assertEqual(status, {'user': 'papa', 'managed': False,
                                  'mode': None, 'can_use': True})

    def test_time_and_hours(self):
        policy = validate_policy({'mode': 'school', 'daily_limit_minutes': 60,
                                  'allowed_hours': {'start': '07:00', 'end': '19:00'}})
        ledger = UsageLedger()
        ledger.add_used('ani', '2026-12-11', 1800)

        status = build_status('ani', policy, ledger, '2026-12-11', 10 * 60)
        self.assertTrue(status['managed'])
        self.assertEqual(status['remaining_seconds'], 1800)
        self.assertEqual(status['used_seconds'], 1800)
        self.assertTrue(status['can_use'])

        late = build_status('ani', policy, ledger, '2026-12-11', 20 * 60)
        self.assertFalse(late['within_allowed_hours'])
        self.assertFalse(late['can_use'])

        ledger.add_used('ani', '2026-12-11', 1800)
        used_up = build_status('ani', policy, ledger, '2026-12-11', 10 * 60)
        self.assertEqual(used_up['remaining_seconds'], 0)
        self.assertFalse(used_up['can_use'])

    def test_no_limit(self):
        policy = validate_policy({'mode': 'school'})
        status = build_status('ani', policy, UsageLedger(), '2026-12-11', 0)
        self.assertIsNone(status['remaining_seconds'])
        self.assertTrue(status['can_use'])

    def test_app_names_in_status(self):
        policy = validate_policy({'mode': 'school', 'app_names': {'drawy': 'Menggambar'}})
        status = build_status('ani', policy, UsageLedger(), '2026-12-19', 600)
        self.assertEqual(status['app_names'], {'drawy.desktop': 'Menggambar'})

    def test_show_time_left_in_status(self):
        ledger = UsageLedger()
        on = build_status('ani', validate_policy({'mode': 'school'}), ledger, '2026-12-19', 600)
        self.assertTrue(on['show_time_left'])
        off = build_status('ani', validate_policy({'mode': 'school', 'show_time_left': False}),
                           ledger, '2026-12-19', 600)
        self.assertFalse(off['show_time_left'])

    def test_time_up_is_not_counted(self):
        # A parent's extra time is not eaten by time on the rest screen.
        policy = validate_policy({'mode': 'school', 'daily_limit_minutes': 0})
        ledger = UsageLedger()
        date = '2026-12-19'
        self.assertEqual(countable_seconds('ani', policy, ledger, date, 600, 10), 0)
        ledger.grant_extra('ani', date, 900)
        self.assertEqual(countable_seconds('ani', policy, ledger, date, 600, 10), 10)
        ledger.add_used('ani', date, 895)
        # Stops at the budget.
        self.assertEqual(countable_seconds('ani', policy, ledger, date, 600, 10), 5)

    def test_outside_hours_and_no_limit(self):
        ledger = UsageLedger()
        free = validate_policy({'mode': 'school'})
        self.assertEqual(countable_seconds('ani', free, ledger, '2026-12-19', 600, 10), 10)
        hours = validate_policy({'mode': 'school',
                                 'allowed_hours': {'start': '07:00', 'end': '19:00'}})
        self.assertEqual(countable_seconds('ani', hours, ledger, '2026-12-19', 20 * 60, 10), 0)
        self.assertEqual(countable_seconds('ani', hours, ledger, '2026-12-19', 8 * 60, 10), 10)
        self.assertEqual(countable_seconds('ani', free, ledger, '2026-12-19', 600, 0), 0)

    def test_passed_thresholds(self):
        self.assertEqual(passed_thresholds(None), set())
        self.assertEqual(passed_thresholds(3600), set())
        self.assertEqual(passed_thresholds(600), {600})
        self.assertEqual(passed_thresholds(240), {600, 300})
        self.assertEqual(passed_thresholds(0), {600, 300, 60})
        # After extra time, nothing is due right away; the next one is.
        warned = passed_thresholds(480)
        self.assertEqual(crossed_thresholds(480, warned), [])
        self.assertEqual(crossed_thresholds(290, warned), [300])

    def test_crossed_thresholds(self):
        self.assertEqual(crossed_thresholds(None, set()), [])
        self.assertEqual(crossed_thresholds(1000, set()), [])
        self.assertEqual(crossed_thresholds(590, set()), [600])
        self.assertEqual(crossed_thresholds(290, {600}), [300])
        self.assertEqual(crossed_thresholds(30, set()), [600, 300, 60])
        self.assertEqual(crossed_thresholds(30, {600, 300, 60}), [])
        self.assertEqual(crossed_thresholds(0, set()), [])


if __name__ == '__main__':
    unittest.main()
