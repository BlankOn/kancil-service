"""What a child may do right now, as reported to the desktop. No gi imports."""

from .policy import within_allowed_hours

# Remaining-time thresholds (seconds) at which the desktop is warned once a day.
WARNING_THRESHOLDS = (600, 300, 60)


def build_status(user, policy, ledger, date, minute_of_day):
    if policy is None:
        return {
            'user': user,
            'managed': False,
            'mode': None,
            'can_use': True,
        }

    remaining = ledger.remaining(user, date, policy.get('daily_limit_minutes'))
    apps = {}
    for app_id, minutes in sorted(policy.get('app_limits', {}).items()):
        apps[app_id] = {
            'limit_seconds': minutes * 60,
            'used_seconds': int(ledger.app_used(user, date, app_id)),
            'extra_seconds': ledger.app_extra(user, date, app_id),
            'remaining_seconds': ledger.app_remaining(user, date, app_id, minutes),
        }
    in_hours = within_allowed_hours(policy, minute_of_day)
    limit = policy.get('daily_limit_minutes')
    return {
        'user': user,
        'managed': True,
        'mode': policy['mode'],
        'allowed_apps': policy.get('allowed_apps'),
        'blocked_apps': policy.get('blocked_apps', []),
        'allowed_hours': policy.get('allowed_hours'),
        'within_allowed_hours': in_hours,
        'daily_limit_seconds': None if limit is None else limit * 60,
        'used_seconds': int(ledger.used(user, date)),
        'extra_seconds': ledger.extra(user, date),
        'remaining_seconds': remaining,
        'on_time_up': policy.get('on_time_up', 'rest'),
        'show_time_left': policy.get('show_time_left', True),
        # Names a parent gave apps for the child's home.
        'app_names': policy.get('app_names', {}),
        # Apps with their own daily limit, and the ones whose time is up.
        'apps': apps,
        'apps_time_up': [app for app, info in apps.items() if info['remaining_seconds'] == 0],
        # Time per app today (all apps, for a quick "today" view).
        'app_usage_today': {app: int(s) for app, s in
                            sorted(ledger.apps_used(user, date).items())},
        'can_use': in_hours and (remaining is None or remaining > 0),
    }


def countable_seconds(user, policy, ledger, date, minute_of_day, seconds):
    """How much of @seconds of use counts as screen time.

    Nothing counts while the child cannot use the computer (time is up, or
    outside the allowed hours): they are looking at the rest screen, and
    counting it would eat the extra time a parent gives afterwards. Time
    stops at the daily budget, so used time never goes past it.
    """
    if seconds <= 0:
        return 0.0
    if not within_allowed_hours(policy, minute_of_day):
        return 0.0
    remaining = ledger.remaining(user, date, (policy or {}).get('daily_limit_minutes'))
    if remaining is None:
        return float(seconds)
    return float(min(seconds, remaining))


def passed_thresholds(remaining):
    """The warning thresholds @remaining seconds is already at or below.

    After the budget changes (extra time, a new limit), these count as
    warned: only crossing a threshold again later warns, not the change
    itself.
    """
    if remaining is None:
        return set()
    return {t for t in WARNING_THRESHOLDS if remaining <= t}


def crossed_thresholds(remaining, already_warned):
    """Thresholds reached that were not warned about yet today.

    No warning once the time is fully used: that is reported as time up.
    """
    if remaining is None or remaining <= 0:
        return []
    return [t for t in WARNING_THRESHOLDS
            if remaining <= t and t not in already_warned]
