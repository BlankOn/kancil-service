import calendar
import os
import tempfile
import unittest

from kancil.activity import ActivityStore, utc_usage_report


def ts(day, hour, minute=0):
    return calendar.timegm((2026, 12, day, hour, minute, 0, 0, 0, 0))


class UsageReportTest(unittest.TestCase):
    def test_splits_at_hours_and_days(self):
        report = utc_usage_report([
            ('tuxpaint.desktop', ts(12, 9, 30), ts(12, 10, 15)),   # 45 min over 09-10
            ('gcompris.desktop', ts(12, 23, 50), ts(13, 0, 20)),   # over midnight
            ('', ts(13, 8, 0), ts(13, 8, 5)),                       # unknown
        ])
        self.assertEqual(report['total'], 45 * 60 + 30 * 60 + 5 * 60)
        self.assertEqual(report['apps'], {'': 300, 'gcompris.desktop': 1800,
                                          'tuxpaint.desktop': 2700})
        self.assertEqual(report['days']['2026-12-12'],
                         {'total': 3300, 'apps': {'gcompris.desktop': 600,
                                                  'tuxpaint.desktop': 2700}})
        self.assertEqual(report['days']['2026-12-13']['apps'],
                         {'': 300, 'gcompris.desktop': 1200})
        self.assertEqual(report['hours'][9], 1800)
        self.assertEqual(report['hours'][10], 900)
        self.assertEqual(report['hours'][23], 600)
        self.assertEqual(report['hours'][0], 1200)
        self.assertEqual(sum(report['hours']), report['total'])

    def test_empty(self):
        self.assertEqual(utc_usage_report([]),
                         {'total': 0, 'apps': {}, 'days': {}, 'hours': [0] * 24})


class ActivityStoreTest(unittest.TestCase):
    def test_merges_continuous_time_and_queries(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, 'sub', 'activity.db')
            store = ActivityStore(path)
            self.assertEqual(os.stat(path).st_mode & 0o777, 0o600)
            store.record('ani', 'tuxpaint.desktop', 100, 110)
            store.record('ani', 'tuxpaint.desktop', 110, 120)   # continues: merged
            store.record('ani', 'gcompris.desktop', 120, 130)
            store.record('budi', 'tuxpaint.desktop', 100, 200)
            store.record('ani', 'tuxpaint.desktop', 130, 130)   # empty: ignored
            store.commit()
            self.assertEqual(store.query('ani', 0, 1000),
                             [('tuxpaint.desktop', 100, 120), ('gcompris.desktop', 120, 130)])
            # Clipped to the asked range.
            self.assertEqual(store.query('ani', 105, 125),
                             [('tuxpaint.desktop', 105, 120), ('gcompris.desktop', 120, 125)])
            store.prune(now=200 + 90 * 86400 + 1)
            self.assertEqual(store.query('ani', 0, 1e12), [])
            self.assertEqual(store.query('budi', 0, 1e12), [])
            store.record('ani', 'x.desktop', 10, 20)
            store.forget_user('ani')
            self.assertEqual(store.query('ani', 0, 1e12), [])
            store.close()


if __name__ == '__main__':
    unittest.main()
