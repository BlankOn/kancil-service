import unittest

from kancil.policy import PolicyError, switch_mode, validate_policy
from kancil.youtube import DEFAULT_YOUTUBE, YoutubeError, enabled_entries, validate_youtube

DEFAULTS = [dict(e, enabled=True) for e in DEFAULT_YOUTUBE]


class YoutubeTest(unittest.TestCase):
    def test_missing_list_gives_the_defaults(self):
        self.assertEqual(validate_youtube(None), DEFAULTS)
        self.assertIsNot(validate_youtube(None)[0], DEFAULT_YOUTUBE[0])

    def test_defaults_are_valid(self):
        self.assertEqual(validate_youtube(DEFAULT_YOUTUBE), DEFAULTS)

    def test_empty_list_stays_empty(self):
        self.assertEqual(validate_youtube([]), [])

    def test_entries_are_normalized_and_deduplicated(self):
        result = validate_youtube([
            {'kind': 'channel', 'id': ' @SesameStreet ', 'title': ' Sesame '},
            {'kind': 'channel', 'id': '@sesamestreet'},
            {'kind': 'video', 'id': 'dQw4w9WgXcQ'},
            {'kind': 'playlist', 'id': 'PLx0sYbCqOb8TBPRdmBHs5Iftvv9TPboYG'},
        ])
        self.assertEqual(result, [
            {'kind': 'channel', 'id': '@SesameStreet', 'title': 'Sesame', 'enabled': True},
            {'kind': 'video', 'id': 'dQw4w9WgXcQ', 'title': '', 'enabled': True},
            {'kind': 'playlist', 'id': 'PLx0sYbCqOb8TBPRdmBHs5Iftvv9TPboYG', 'title': '',
             'enabled': True},
        ])

    def test_rejects_bad_entries(self):
        for bad in ({}, [1], [{'kind': 'site', 'id': 'x'}],
                    [{'kind': 'video', 'id': 'short'}],
                    [{'kind': 'channel', 'id': 'https://youtube.com/@x'}],
                    [{'kind': 'channel', 'id': '@ok_name', 'url': 'x'}],
                    [{'kind': 'channel', 'id': '@ok_name', 'title': 3}]):
            with self.assertRaises(YoutubeError, msg=bad):
                validate_youtube(bad)

    def test_policy_keeps_the_list_across_modes(self):
        own = [{'kind': 'channel', 'id': '@Numberblocks', 'title': 'Numberblocks',
                'enabled': True}]
        policy = validate_policy({'mode': 'school', 'youtube': own})
        self.assertEqual(policy['youtube'], own)
        switched = validate_policy(switch_mode(policy, 'preschool'))
        self.assertEqual(switched['youtube'], own)
        self.assertNotIn('youtube', switched['saved_modes']['school'])

    def test_switched_off_entries_are_kept_but_not_served(self):
        entries = validate_youtube([
            {'kind': 'channel', 'id': '@SesameStreet', 'title': 'Sesame', 'enabled': False},
            {'kind': 'video', 'id': 'dQw4w9WgXcQ'},
        ])
        self.assertFalse(entries[0]['enabled'])
        self.assertEqual(enabled_entries(entries),
                         [{'kind': 'video', 'id': 'dQw4w9WgXcQ', 'title': ''}])
        self.assertEqual(enabled_entries(None), [])
        with self.assertRaises(YoutubeError):
            validate_youtube([{'kind': 'video', 'id': 'dQw4w9WgXcQ', 'enabled': 'no'}])

    def test_policy_error_for_bad_list(self):
        with self.assertRaises(PolicyError):
            validate_policy({'mode': 'school', 'youtube': 'all'})


if __name__ == '__main__':
    unittest.main()
