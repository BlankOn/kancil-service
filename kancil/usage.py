"""Daily screen-time ledger, overall and per app.

Keeps, per user and per local date, how many seconds were used overall and
per app, and how many extra seconds a parent granted (overall, and per app).
Only the current date is kept for each user; older days are dropped when the
date changes (the detailed history lives in activity.py). No gi imports, so
it is unit tested with plain Python.
"""


def _app_key(app_id):
    app_id = str(app_id or '')
    return app_id if not app_id or app_id.endswith('.desktop') else app_id + '.desktop'


class UsageLedger:
    def __init__(self, data=None):
        # {user: {"date", "used", "extra", "apps": {app: s}, "app_extra": {app: s}}}
        self._data = {}
        for user, entry in (data or {}).items():
            try:
                self._data[str(user)] = {
                    'date': str(entry['date']),
                    'used': max(0.0, float(entry.get('used', 0))),
                    'extra': max(0, int(entry.get('extra', 0))),
                    'apps': {str(k): max(0.0, float(v))
                             for k, v in dict(entry.get('apps', {})).items()},
                    'app_extra': {str(k): max(0, int(v))
                                  for k, v in dict(entry.get('app_extra', {})).items()},
                }
            except (KeyError, TypeError, ValueError, AttributeError):
                # A damaged entry only loses that user's count for the day.
                continue

    def to_dict(self):
        return {user: {**entry, 'apps': dict(entry['apps']),
                       'app_extra': dict(entry['app_extra'])}
                for user, entry in self._data.items()}

    def _entry(self, user, date):
        entry = self._data.get(user)
        if entry is None or entry['date'] != date:
            entry = {'date': date, 'used': 0.0, 'extra': 0, 'apps': {}, 'app_extra': {}}
            self._data[user] = entry
        return entry

    def _today(self, user, date):
        entry = self._data.get(user)
        return entry if entry and entry['date'] == date else None

    # ---- overall ----

    def add_used(self, user, date, seconds):
        if seconds > 0:
            self._entry(user, date)['used'] += seconds

    def grant_extra(self, user, date, seconds):
        if seconds > 0:
            self._entry(user, date)['extra'] += int(seconds)

    def reset(self, user, date):
        self._data[user] = {'date': date, 'used': 0.0, 'extra': 0, 'apps': {}, 'app_extra': {}}

    def used(self, user, date):
        entry = self._today(user, date)
        return entry['used'] if entry else 0.0

    def extra(self, user, date):
        entry = self._today(user, date)
        return entry['extra'] if entry else 0

    def remaining(self, user, date, daily_limit_minutes):
        """Seconds left today, or None when there is no daily limit."""
        if daily_limit_minutes is None:
            return None
        budget = daily_limit_minutes * 60 + self.extra(user, date)
        return max(0, int(budget - self.used(user, date)))

    # ---- per app ----

    def add_app_used(self, user, date, app_id, seconds):
        key = _app_key(app_id)
        if seconds > 0 and key:
            apps = self._entry(user, date)['apps']
            apps[key] = apps.get(key, 0.0) + seconds

    def grant_app_extra(self, user, date, app_id, seconds):
        key = _app_key(app_id)
        if seconds > 0 and key:
            extra = self._entry(user, date)['app_extra']
            extra[key] = extra.get(key, 0) + int(seconds)

    def app_used(self, user, date, app_id):
        entry = self._today(user, date)
        return entry['apps'].get(_app_key(app_id), 0.0) if entry else 0.0

    def app_extra(self, user, date, app_id):
        entry = self._today(user, date)
        return entry['app_extra'].get(_app_key(app_id), 0) if entry else 0

    def apps_used(self, user, date):
        entry = self._today(user, date)
        return dict(entry['apps']) if entry else {}

    def app_remaining(self, user, date, app_id, limit_minutes):
        if limit_minutes is None:
            return None
        budget = limit_minutes * 60 + self.app_extra(user, date, app_id)
        return max(0, int(budget - self.app_used(user, date, app_id)))
