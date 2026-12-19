"""Decide which running apps must be stopped for a policy.

With an allow-list (preschool), anything not on the list is stopped, except
system helpers: apps whose desktop file is installed system-wide and is not
meant to be shown to the user (NoDisplay/Hidden, or a system autostart
entry), such as notification daemons and settings panels started by GNOME.

Desktop files in the child's own home are never trusted for that exemption:
the child can write them, so a hand-made NoDisplay entry must not turn a
forbidden app into a "helper". No gi imports.
"""

import os

from .policy import is_app_allowed, normalize_app_id

SYSTEM_APP_DIRS = (
    '/usr/share/applications',
    '/usr/local/share/applications',
    '/var/lib/flatpak/exports/share/applications',
    '/var/lib/snapd/desktop/applications',
)
SYSTEM_AUTOSTART_DIRS = ('/etc/xdg/autostart',)


def read_desktop_entry(path):
    """Return the [Desktop Entry] keys of a desktop file (unlocalized only)."""
    entry = {}
    in_section = False
    try:
        with open(path, encoding='utf-8', errors='replace') as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith('#'):
                    continue
                if line.startswith('['):
                    in_section = line == '[Desktop Entry]'
                    continue
                if in_section and '=' in line:
                    key, value = line.split('=', 1)
                    key = key.strip()
                    if '[' not in key:
                        entry[key] = value.strip()
    except OSError:
        return None
    return entry


def _is_true(value):
    return str(value).strip().lower() == 'true'


def is_system_helper(app_id, app_dirs=SYSTEM_APP_DIRS,
                     autostart_dirs=SYSTEM_AUTOSTART_DIRS):
    desktop_id = normalize_app_id(app_id) + '.desktop'

    for directory in autostart_dirs:
        if os.path.isfile(os.path.join(directory, desktop_id)):
            return True

    for directory in app_dirs:
        entry = read_desktop_entry(os.path.join(directory, desktop_id))
        if entry is not None:
            return _is_true(entry.get('NoDisplay')) or _is_true(entry.get('Hidden'))
    return False


# The parents' tools, run inside the child's session: the Kancil Control
# Center, Warsi (the BlankOn app store) to install more apps from it, and
# GNOME Settings, which the Control Center opens for Wi-Fi and networks.
# They are never stopped, and time while one is in front is not counted.
ALWAYS_ALLOWED = {
    'id.blankonlinux.KancilControlCenter',
    'id.blankonlinux.warsi',
    'org.gnome.Settings',
}


def is_parent_app(app_id):
    """Whether @app_id (with or without .desktop) is one of the parents' tools."""
    return normalize_app_id(app_id) in ALWAYS_ALLOWED


def units_to_stop(policy, units, helper_check=is_system_helper):
    """From (unit name, app id, path) tuples, pick the ones to stop."""
    if policy is None:
        return []
    units = [u for u in units if not is_parent_app(u[1])]
    allow_list = policy.get('allowed_apps') is not None
    result = []
    for unit in units:
        app_id = unit[1]
        if is_app_allowed(policy, app_id):
            continue
        blocked = normalize_app_id(app_id) + '.desktop' in policy.get('blocked_apps', [])
        if allow_list and not blocked and helper_check(app_id):
            continue
        result.append(unit)
    return result
