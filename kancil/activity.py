"""Detailed screen-time history: which app was in front, and when.

The desktop (the Kancil GNOME Shell extension) reports the app in front and
whether the child is idle; kancild checks the reports and records focus
intervals (user, app, start, end) in an SQLite database. The Control Center's
dashboard is built from it with usage_report(). An app of '' means time that
could not be attributed (home, the desktop, or no report).

History is kept for HISTORY_DAYS days. usage_report() has no gi imports and is
unit tested with plain Python.
"""

import calendar
import os
import sqlite3
import time

HISTORY_DAYS = 90


class ActivityStore:
    def __init__(self, path):
        directory = os.path.dirname(path)
        if directory:
            os.makedirs(directory, mode=0o700, exist_ok=True)
        self._db = sqlite3.connect(path)
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
        self._db.execute('''CREATE TABLE IF NOT EXISTS intervals (
            id INTEGER PRIMARY KEY,
            user TEXT NOT NULL,
            app TEXT NOT NULL,
            start REAL NOT NULL,
            end REAL NOT NULL)''')
        self._db.execute('CREATE INDEX IF NOT EXISTS intervals_user_start '
                         'ON intervals (user, start)')
        self._db.commit()
        self._open = {}  # user -> (row id, app, end)

    def record(self, user, app, start, end):
        """Add [start, end) of @app for @user, merging with the open interval
        when it simply continues it."""
        if end <= start:
            return
        current = self._open.get(user)
        if current and current[1] == app and abs(current[2] - start) < 1.0:
            self._db.execute('UPDATE intervals SET end = ? WHERE id = ?', (end, current[0]))
            self._open[user] = (current[0], app, end)
        else:
            cursor = self._db.execute(
                'INSERT INTO intervals (user, app, start, end) VALUES (?, ?, ?, ?)',
                (user, app, start, end))
            self._open[user] = (cursor.lastrowid, app, end)

    def commit(self):
        self._db.commit()

    def query(self, user, start, end):
        rows = self._db.execute(
            'SELECT app, start, end FROM intervals '
            'WHERE user = ? AND end > ? AND start < ? ORDER BY start',
            (user, start, end))
        return [(app, max(s, start), min(e, end)) for app, s, e in rows]

    def prune(self, now=None, days=HISTORY_DAYS):
        cutoff = (now if now is not None else time.time()) - days * 86400
        self._db.execute('DELETE FROM intervals WHERE end < ?', (cutoff,))
        self._db.commit()

    def forget_user(self, user):
        self._db.execute('DELETE FROM intervals WHERE user = ?', (user,))
        self._db.commit()
        self._open.pop(user, None)

    def close(self):
        self._db.commit()
        self._db.close()


def _next_hour(ts, localtime, mktime):
    t = localtime(ts)
    hour_start = mktime((t.tm_year, t.tm_mon, t.tm_mday, t.tm_hour, 0, 0, 0, 0, -1))
    return hour_start + 3600


def usage_report(intervals, localtime=time.localtime, mktime=time.mktime):
    """Summarise (app, start, end) intervals for the dashboard.

    Returns {
      "total": seconds,
      "apps": {app: seconds},                       # over the whole range
      "days": {"YYYY-MM-DD": {"total": s, "apps": {app: s}}},
      "hours": [seconds for 00:00-01:00, …, 23:00-24:00],  # summed over days
    }
    All in local time; intervals are split at hour (and so day) boundaries.
    """
    report = {'total': 0.0, 'apps': {}, 'days': {}, 'hours': [0.0] * 24}
    for app, start, end in intervals:
        t = start
        while t < end:
            boundary = min(end, _next_hour(t, localtime, mktime))
            if boundary <= t:  # Guard against clock oddities.
                boundary = end
            seconds = boundary - t
            lt = localtime(t)
            date = f'{lt.tm_year:04d}-{lt.tm_mon:02d}-{lt.tm_mday:02d}'
            day = report['days'].setdefault(date, {'total': 0.0, 'apps': {}})
            day['total'] += seconds
            day['apps'][app] = day['apps'].get(app, 0.0) + seconds
            report['hours'][lt.tm_hour] += seconds
            report['apps'][app] = report['apps'].get(app, 0.0) + seconds
            report['total'] += seconds
            t = boundary

    def rounded(value):
        return int(round(value))

    def per_app(apps):
        return {k: rounded(v) for k, v in sorted(apps.items()) if rounded(v) > 0}

    return {
        'total': rounded(report['total']),
        'apps': per_app(report['apps']),
        'days': {d: {'total': rounded(v['total']), 'apps': per_app(v['apps'])}
                 for d, v in sorted(report['days'].items())},
        'hours': [rounded(v) for v in report['hours']],
    }


# UTC variants, for tests and callers that want them.
def utc_usage_report(intervals):
    return usage_report(intervals, localtime=time.gmtime, mktime=lambda t: calendar.timegm(t))
