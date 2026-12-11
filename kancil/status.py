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
        'on_time_up': policy.get('on_time_up', 'lock'),
        'can_use': in_hours and (remaining is None or remaining > 0),
    }


def crossed_thresholds(remaining, already_warned):
    """Thresholds reached that were not warned about yet today.

    No warning once the time is fully used: that is reported as time up.
    """
    if remaining is None or remaining <= 0:
        return []
    return [t for t in WARNING_THRESHOLDS
            if remaining <= t and t not in already_warned]
