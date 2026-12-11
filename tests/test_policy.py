import unittest

from kancil.policy import (
    PolicyError, is_app_allowed, normalize_app_id, validate_policy,
    within_allowed_hours,
)


class ValidatePolicyTest(unittest.TestCase):
    def test_school_defaults(self):
        policy = validate_policy({'mode': 'school'})
        self.assertEqual(policy, {
            'mode': 'school',
            'allowed_apps': None,
            'blocked_apps': [],
            'daily_limit_minutes': None,
            'allowed_hours': None,
            'app_limits': {},
            'on_time_up': 'rest',
        })

    def test_app_ids_are_normalized_and_deduplicated(self):
        policy = validate_policy({
            'mode': 'preschool',
            'allowed_apps': ['org.gnome.Calculator', 'org.gnome.Calculator.desktop',
                             ' tuxpaint.desktop '],
        })
        self.assertEqual(policy['allowed_apps'],
                         ['org.gnome.Calculator.desktop', 'tuxpaint.desktop'])

    def test_preschool_needs_an_allow_list(self):
        with self.assertRaises(PolicyError):
            validate_policy({'mode': 'preschool'})

    def test_rejects_bad_values(self):
        bad = [
            [],
            {'mode': 'toddler'},
            {'mode': 'school', 'colour': 'red'},
            {'mode': 'school', 'blocked_apps': 'firefox'},
            {'mode': 'school', 'blocked_apps': ['../../etc/passwd']},
            {'mode': 'school', 'daily_limit_minutes': -1},
            {'mode': 'school', 'daily_limit_minutes': 24 * 60 + 1},
            {'mode': 'school', 'daily_limit_minutes': True},
            {'mode': 'school', 'daily_limit_minutes': '60'},
            {'mode': 'school', 'allowed_hours': {'start': '7:00', 'end': '19:00'}},
            {'mode': 'school', 'allowed_hours': {'start': '07:00', 'end': '24:00'}},
            {'mode': 'school', 'allowed_hours': {'start': '07:00', 'end': '07:00'}},
            {'mode': 'school', 'allowed_hours': {'start': '07:00'}},
            {'mode': 'school', 'on_time_up': 'explode'},
            {'mode': 'school', 'app_limits': ['tuxpaint']},
            {'mode': 'school', 'app_limits': {'tuxpaint': -1}},
            {'mode': 'school', 'app_limits': {'tuxpaint': '30'}},
            {'mode': 'school', 'app_limits': {'../x': 30}},
        ]
        for data in bad:
            with self.subTest(data=data), self.assertRaises(PolicyError):
                validate_policy(data)

    def test_app_limits_and_time_up(self):
        policy = validate_policy({'mode': 'school',
                                  'app_limits': {'tuxpaint': 30, 'gcompris.desktop': 0},
                                  'on_time_up': 'logout'})
        self.assertEqual(policy['app_limits'], {'tuxpaint.desktop': 30, 'gcompris.desktop': 0})
        self.assertEqual(policy['on_time_up'], 'logout')
        # Older policies said "lock", which is now the rest screen.
        self.assertEqual(validate_policy({'mode': 'school', 'on_time_up': 'lock'})['on_time_up'],
                         'rest')

    def test_normalize_app_id(self):
        self.assertEqual(normalize_app_id('firefox.desktop'), 'firefox')
        self.assertEqual(normalize_app_id('firefox'), 'firefox')
        self.assertEqual(normalize_app_id(None), '')


class AppRulesTest(unittest.TestCase):
    def test_no_policy_allows_everything(self):
        self.assertTrue(is_app_allowed(None, 'firefox'))

    def test_allow_list(self):
        policy = validate_policy({'mode': 'preschool', 'allowed_apps': ['tuxpaint']})
        self.assertTrue(is_app_allowed(policy, 'tuxpaint'))
        self.assertTrue(is_app_allowed(policy, 'tuxpaint.desktop'))
        self.assertFalse(is_app_allowed(policy, 'firefox'))

    def test_block_list(self):
        policy = validate_policy({'mode': 'school', 'blocked_apps': ['firefox']})
        self.assertFalse(is_app_allowed(policy, 'firefox'))
        self.assertTrue(is_app_allowed(policy, 'org.gnome.Calculator'))

    def test_blocked_wins_over_allowed(self):
        policy = validate_policy({'mode': 'school', 'allowed_apps': ['firefox'],
                                  'blocked_apps': ['firefox']})
        self.assertFalse(is_app_allowed(policy, 'firefox'))


class AllowedHoursTest(unittest.TestCase):
    def test_no_window_means_always(self):
        self.assertTrue(within_allowed_hours(None, 0))
        self.assertTrue(within_allowed_hours(validate_policy({'mode': 'school'}), 3 * 60))

    def test_day_window(self):
        policy = validate_policy({'mode': 'school',
                                  'allowed_hours': {'start': '07:00', 'end': '19:00'}})
        self.assertFalse(within_allowed_hours(policy, 6 * 60 + 59))
        self.assertTrue(within_allowed_hours(policy, 7 * 60))
        self.assertTrue(within_allowed_hours(policy, 18 * 60 + 59))
        self.assertFalse(within_allowed_hours(policy, 19 * 60))

    def test_window_past_midnight(self):
        policy = validate_policy({'mode': 'school',
                                  'allowed_hours': {'start': '20:00', 'end': '02:00'}})
        self.assertTrue(within_allowed_hours(policy, 23 * 60))
        self.assertTrue(within_allowed_hours(policy, 60))
        self.assertFalse(within_allowed_hours(policy, 2 * 60))
        self.assertFalse(within_allowed_hours(policy, 12 * 60))


if __name__ == '__main__':
    unittest.main()
