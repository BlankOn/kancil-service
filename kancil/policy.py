"""Per-child policy: validation and the pure rules that read it.

A policy is a JSON object stored per user name:

    {
      "mode": "preschool" | "school",
      "allowed_apps": ["org.gnome.Calculator.desktop", ...] | null,
      "blocked_apps": ["firefox.desktop", ...],
      "daily_limit_minutes": 90 | null,
      "allowed_hours": {"start": "07:00", "end": "19:00"} | null,
      "app_limits": {"tuxpaint.desktop": 30, ...},
      "on_time_up": "rest" | "logout",
      "saved_modes": {"school": {...the settings above, without "mode"...}},
      "youtube": [{"kind": "channel", "id": "@SesameStreet", "title": "..."}, ...],
      "show_time_left": true,
      "app_names": {"drawy.desktop": "Menggambar", ...}
    }

`app_names` are names a parent gave apps for the child ("Menggambar" for
Drawy), shown on the child's home instead of the app's own name. Shared by
both modes.

`show_time_left` says whether the desktop shows the time left on the top
bar ("Time left: 3 min"). Shared by both modes; true when missing.

`youtube` is the list of channels, videos and playlists a video app for
children may show (see youtube.py). It is shared by both modes. A policy
without it gets the default list.

`saved_modes` keeps the settings of the mode that is not in use, so a
parent can switch a child to school and back to preschool without setting
up the apps and screen time again (see switch_mode). Only the top-level
settings are enforced.

`app_limits` sets daily minutes for single apps, on top of (and counted in)
the overall `daily_limit_minutes`.

When time is up the desktop shows a rest screen ("rest"); the account
password is the child's, so the GNOME lock screen would not hold. With
"logout", or when the desktop does not show the rest screen, the session
is ended.

`allowed_apps` is an allow-list: when it is a list, only those apps may run
(the preschool way). When it is null, every app may run except the ones in
`blocked_apps` (the school way). Users without a policy are not managed.

This module has no gi imports so it can be unit tested with plain Python.
"""

import re

from .youtube import YoutubeError, validate_youtube

MODES = ('preschool', 'school')
TIME_UP_ACTIONS = ('rest', 'logout')
# Older policies said "lock"; it now means the rest screen.
_LEGACY_TIME_UP = {'lock': 'rest'}

_TIME_RE = re.compile(r'^([01]\d|2[0-3]):([0-5]\d)$')
_APP_ID_RE = re.compile(r'^[A-Za-z0-9_.+\-]+$')

# The settings each mode has its own copy of (everything but the mode).
MODE_SETTINGS = ('allowed_apps', 'blocked_apps', 'daily_limit_minutes',
                 'allowed_hours', 'app_limits', 'on_time_up')

# Upper bound for a daily limit, one day.
MAX_DAILY_MINUTES = 24 * 60


class PolicyError(ValueError):
    """The policy given by a caller is not valid."""


def normalize_app_id(app_id):
    """Return the app id without a trailing `.desktop`.

    GNOME and malcontent name apps by desktop file id (`firefox.desktop`),
    systemd units by application id (`firefox`). Compare them without the
    suffix.
    """
    app_id = str(app_id or '').strip()
    if app_id.endswith('.desktop'):
        app_id = app_id[:-len('.desktop')]
    return app_id


def _validate_app_list(value, field):
    if not isinstance(value, list):
        raise PolicyError(f'{field} must be a list of desktop file ids')
    result = []
    for item in value:
        if not isinstance(item, str):
            raise PolicyError(f'{field} must only contain strings')
        app_id = normalize_app_id(item)
        if not app_id or not _APP_ID_RE.match(app_id):
            raise PolicyError(f'{field} has an invalid app id: {item!r}')
        desktop_id = app_id + '.desktop'
        if desktop_id not in result:
            result.append(desktop_id)
    return result


def _validate_minutes(value, field):
    if isinstance(value, bool) or not isinstance(value, int):
        raise PolicyError(f'{field} must be a whole number of minutes')
    if value < 0 or value > MAX_DAILY_MINUTES:
        raise PolicyError(f'{field} must be between 0 and {MAX_DAILY_MINUTES}')
    return value


def _validate_app_limits(value):
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise PolicyError('app_limits must map desktop file ids to minutes')
    result = {}
    for app, minutes in value.items():
        app_id = normalize_app_id(app)
        if not app_id or not _APP_ID_RE.match(app_id):
            raise PolicyError(f'app_limits has an invalid app id: {app!r}')
        result[app_id + '.desktop'] = _validate_minutes(minutes, f'app_limits[{app}]')
    return result


# Longest name a parent can give an app.
MAX_APP_NAME = 60


def _validate_app_names(value):
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise PolicyError('app_names must map desktop file ids to names')
    result = {}
    for app, name in value.items():
        app_id = normalize_app_id(app)
        if not app_id or not _APP_ID_RE.match(app_id):
            raise PolicyError(f'app_names has an invalid app id: {app!r}')
        if not isinstance(name, str):
            raise PolicyError(f'app_names[{app}] must be a string')
        name = ' '.join(name.split())[:MAX_APP_NAME]
        if name:  # An empty name means the app's own name.
            result[app_id + '.desktop'] = name
    return result


def parse_time(value):
    """Parse "HH:MM" into minutes since midnight."""
    if not isinstance(value, str):
        raise PolicyError('times must be strings like "07:30"')
    match = _TIME_RE.match(value)
    if not match:
        raise PolicyError(f'invalid time {value!r}, expected "HH:MM"')
    return int(match.group(1)) * 60 + int(match.group(2))


def _validate_saved_modes(value, mode):
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise PolicyError('saved_modes must map modes to their settings')
    result = {}
    for saved_mode, settings in value.items():
        if saved_mode not in MODES:
            raise PolicyError(f'saved_modes has an unknown mode: {saved_mode!r}')
        if not isinstance(settings, dict):
            raise PolicyError(f'saved_modes[{saved_mode}] must be an object')
        unknown = sorted(set(settings) - set(MODE_SETTINGS))
        if unknown:
            raise PolicyError(f'saved_modes[{saved_mode}] has unknown keys: {", ".join(unknown)}')
        if saved_mode == mode:
            continue  # The mode in use keeps its settings at the top level.
        checked = validate_policy(dict(settings, mode=saved_mode))
        result[saved_mode] = {key: checked[key] for key in MODE_SETTINGS}
    return result


def switch_mode(policy, mode):
    """@policy switched to @mode, keeping each mode's settings.

    The settings in use are saved for the old mode, and the new mode gets
    back its saved settings. A mode never used before starts from the
    current settings (preschool with an empty app list, school without one).
    """
    if mode not in MODES:
        raise PolicyError(f'mode must be one of {", ".join(MODES)}')
    policy = dict(policy or {})
    current = policy.get('mode', 'school')
    if current == mode:
        return policy
    saved = dict(policy.get('saved_modes') or {})
    saved[current] = {key: policy.get(key) for key in MODE_SETTINGS if key in policy}
    restored = saved.pop(mode, None)
    if restored is not None:
        for key in MODE_SETTINGS:
            policy.pop(key, None)
        policy.update(restored)
    elif mode == 'preschool':
        policy['allowed_apps'] = []
    else:
        policy['allowed_apps'] = None
    policy['mode'] = mode
    policy['saved_modes'] = saved
    return policy


def validate_policy(data):
    """Check a policy from a caller and return it in normalized form.

    Raises PolicyError with a message meant for the parent when it is not
    valid. Unknown keys are rejected so typos do not silently do nothing.
    """
    if not isinstance(data, dict):
        raise PolicyError('policy must be a JSON object')

    known = {'mode', 'allowed_apps', 'blocked_apps', 'daily_limit_minutes',
             'allowed_hours', 'app_limits', 'on_time_up', 'saved_modes', 'youtube',
             'show_time_left', 'app_names'}
    unknown = sorted(set(data) - known)
    if unknown:
        raise PolicyError(f'unknown policy keys: {", ".join(unknown)}')

    mode = data.get('mode', 'school')
    if mode not in MODES:
        raise PolicyError(f'mode must be one of {", ".join(MODES)}')

    allowed = data.get('allowed_apps')
    if allowed is not None:
        allowed = _validate_app_list(allowed, 'allowed_apps')
    elif mode == 'preschool':
        # Preschool is the tablet-like interface: it only makes sense with an
        # explicit, short list of apps.
        raise PolicyError('preschool mode needs an allowed_apps list')

    blocked = _validate_app_list(data.get('blocked_apps', []), 'blocked_apps')

    limit = data.get('daily_limit_minutes')
    if limit is not None:
        if isinstance(limit, bool) or not isinstance(limit, int):
            raise PolicyError('daily_limit_minutes must be a whole number or null')
        if limit < 0 or limit > MAX_DAILY_MINUTES:
            raise PolicyError(f'daily_limit_minutes must be between 0 and {MAX_DAILY_MINUTES}')

    hours = data.get('allowed_hours')
    if hours is not None:
        if not isinstance(hours, dict) or set(hours) != {'start', 'end'}:
            raise PolicyError('allowed_hours must be {"start": "HH:MM", "end": "HH:MM"} or null')
        if parse_time(hours['start']) == parse_time(hours['end']):
            raise PolicyError('allowed_hours start and end must differ')
        hours = {'start': hours['start'], 'end': hours['end']}

    app_limits = _validate_app_limits(data.get('app_limits', {}))

    on_time_up = data.get('on_time_up', 'rest')
    on_time_up = _LEGACY_TIME_UP.get(on_time_up, on_time_up)
    if on_time_up not in TIME_UP_ACTIONS:
        raise PolicyError(f'on_time_up must be one of {", ".join(TIME_UP_ACTIONS)}')

    saved_modes = _validate_saved_modes(data.get('saved_modes'), mode)

    app_names = _validate_app_names(data.get('app_names'))

    show_time_left = data.get('show_time_left', True)
    if not isinstance(show_time_left, bool):
        raise PolicyError('show_time_left must be true or false')

    try:
        youtube = validate_youtube(data.get('youtube'))
    except YoutubeError as e:
        raise PolicyError(str(e))

    return {
        'mode': mode,
        'allowed_apps': allowed,
        'blocked_apps': blocked,
        'daily_limit_minutes': limit,
        'allowed_hours': hours,
        'app_limits': app_limits,
        'on_time_up': on_time_up,
        'saved_modes': saved_modes,
        'youtube': youtube,
        'show_time_left': show_time_left,
        'app_names': app_names,
    }


def is_app_allowed(policy, app_id):
    """Whether the policy lets this app run. No policy means no limits."""
    if policy is None:
        return True
    desktop_id = normalize_app_id(app_id) + '.desktop'
    if desktop_id in policy.get('blocked_apps', []):
        return False
    allowed = policy.get('allowed_apps')
    if allowed is not None:
        return desktop_id in allowed
    return True


def within_allowed_hours(policy, minute_of_day):
    """Whether @minute_of_day (0..1439, local time) is inside allowed_hours.

    A window whose end is before its start runs past midnight
    (e.g. 20:00-06:00).
    """
    if policy is None or not policy.get('allowed_hours'):
        return True
    start = parse_time(policy['allowed_hours']['start'])
    end = parse_time(policy['allowed_hours']['end'])
    if start < end:
        return start <= minute_of_day < end
    return minute_of_day >= start or minute_of_day < end
