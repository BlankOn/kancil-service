import unittest

from kancil.youtube import DEFAULT_YOUTUBE
from kancil.policy import (
    PolicyError, is_app_allowed, normalize_app_id, switch_mode, validate_policy,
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
            'saved_modes': {},
            'youtube': [dict(e, enabled=True) for e in DEFAULT_YOUTUBE],
            'show_time_left': True,
            'app_names': {},
        })

    def test_app_names(self):
        policy = validate_policy({'mode': 'school', 'app_names': {
            'drawy': '  Menggambar  ', 'org.gnome.Calculator.desktop': '',
            'tuxpaint.desktop': 'Melukis   bersama ' + 'x' * 80}})
        self.assertEqual(policy['app_names']['drawy.desktop'], 'Menggambar')
        self.assertNotIn('org.gnome.Calculator.desktop', policy['app_names'])
        self.assertEqual(len(policy['app_names']['tuxpaint.desktop']), 60)
        self.assertTrue(policy['app_names']['tuxpaint.desktop'].startswith('Melukis bersama x'))
        for bad in ([], {'bad id!': 'x'}, {'drawy': 3}):
            with self.assertRaises(PolicyError):
                validate_policy({'mode': 'school', 'app_names': bad})

    def test_show_time_left(self):
        self.assertFalse(validate_policy({'mode': 'school', 'show_time_left': False})['show_time_left'])
        with self.assertRaises(PolicyError):
            validate_policy({'mode': 'school', 'show_time_left': 'no'})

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


class SwitchModeTest(unittest.TestCase):
    PRESCHOOL = {
        'mode': 'preschool',
        'allowed_apps': ['tuxpaint.desktop', 'org.gnome.Calculator.desktop'],
        'blocked_apps': [],
        'daily_limit_minutes': 45,
        'allowed_hours': {'start': '07:00', 'end': '18:00'},
        'app_limits': {'tuxpaint.desktop': 20},
        'on_time_up': 'rest',
    }

    def test_round_trip_keeps_each_mode(self):
        school = validate_policy(switch_mode(self.PRESCHOOL, 'school'))
        self.assertIsNone(school['allowed_apps'])
        self.assertEqual(school['saved_modes']['preschool']['allowed_apps'],
                         self.PRESCHOOL['allowed_apps'])
        # Change school's own settings, then go back.
        school['daily_limit_minutes'] = 120
        school['blocked_apps'] = ['steam.desktop']
        school['app_limits'] = {}
        back = validate_policy(switch_mode(school, 'preschool'))
        for key in ('allowed_apps', 'daily_limit_minutes', 'allowed_hours',
                    'app_limits', 'blocked_apps'):
            self.assertEqual(back[key], self.PRESCHOOL[key], key)
        self.assertEqual(back['saved_modes']['school']['daily_limit_minutes'], 120)
        self.assertEqual(back['saved_modes']['school']['blocked_apps'], ['steam.desktop'])
        # And school again gets its own back.
        again = validate_policy(switch_mode(back, 'school'))
        self.assertEqual(again['daily_limit_minutes'], 120)
        self.assertEqual(again['blocked_apps'], ['steam.desktop'])

    def test_first_switch_starts_from_current_settings(self):
        preschool = switch_mode({'mode': 'school', 'daily_limit_minutes': 90}, 'preschool')
        self.assertEqual(preschool['allowed_apps'], [])
        self.assertEqual(preschool['daily_limit_minutes'], 90)
        self.assertEqual(switch_mode(preschool, 'preschool'), preschool)
        with self.assertRaises(PolicyError):
            switch_mode(preschool, 'toddler')

    def test_saved_modes_are_validated(self):
        with self.assertRaises(PolicyError):
            validate_policy({'mode': 'school', 'saved_modes': {'toddler': {}}})
        with self.assertRaises(PolicyError):
            validate_policy({'mode': 'school', 'saved_modes': {'preschool': {'colour': 1}}})
        with self.assertRaises(PolicyError):  # preschool needs an app list
            validate_policy({'mode': 'school', 'saved_modes': {'preschool': {}}})
        with self.assertRaises(PolicyError):
            validate_policy({'mode': 'school', 'saved_modes': []})
        # The mode in use is never kept twice.
        policy = validate_policy({'mode': 'school', 'saved_modes': {'school': {}}})
        self.assertEqual(policy['saved_modes'], {})
        # Saved app ids are normalized like the top-level ones.
        policy = validate_policy({'mode': 'school', 'saved_modes': {
            'preschool': {'allowed_apps': ['tuxpaint']}}})
        self.assertEqual(policy['saved_modes']['preschool']['allowed_apps'],
                         ['tuxpaint.desktop'])


if __name__ == '__main__':
    unittest.main()
