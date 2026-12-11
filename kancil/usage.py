"""Daily screen-time ledger.

Keeps, per user and per local date, how many seconds were used and how many
extra seconds a parent granted. Only the current date is kept for each user;
older days are dropped when the date changes. No gi imports, so it is unit
tested with plain Python.
"""


class UsageLedger:
    def __init__(self, data=None):
        # {user: {"date": "YYYY-MM-DD", "used": seconds, "extra": seconds}}
        self._data = {}
        for user, entry in (data or {}).items():
            try:
                self._data[str(user)] = {
                    'date': str(entry['date']),
                    'used': max(0.0, float(entry.get('used', 0))),
                    'extra': max(0, int(entry.get('extra', 0))),
                }
            except (KeyError, TypeError, ValueError, AttributeError):
                # A damaged entry only loses that user's count for the day.
                continue

    def to_dict(self):
        return {user: dict(entry) for user, entry in self._data.items()}

    def _entry(self, user, date):
        entry = self._data.get(user)
        if entry is None or entry['date'] != date:
            entry = {'date': date, 'used': 0.0, 'extra': 0}
            self._data[user] = entry
        return entry

    def add_used(self, user, date, seconds):
        if seconds > 0:
            self._entry(user, date)['used'] += seconds

    def grant_extra(self, user, date, seconds):
        if seconds > 0:
            self._entry(user, date)['extra'] += int(seconds)

    def reset(self, user, date):
        self._data[user] = {'date': date, 'used': 0.0, 'extra': 0}

    def used(self, user, date):
        entry = self._data.get(user)
        return entry['used'] if entry and entry['date'] == date else 0.0

    def extra(self, user, date):
        entry = self._data.get(user)
        return entry['extra'] if entry and entry['date'] == date else 0

    def remaining(self, user, date, daily_limit_minutes):
        """Seconds left today, or None when there is no daily limit."""
        if daily_limit_minutes is None:
            return None
        budget = daily_limit_minutes * 60 + self.extra(user, date)
        return max(0, int(budget - self.used(user, date)))
