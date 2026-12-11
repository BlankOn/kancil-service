"""Find and stop the apps a user is running, through their systemd units.

GNOME Shell, Flatpak and D-Bus activation start every app in its own unit
under the user's `app.slice`, named after the application id:

    app-gnome-firefox-12345.scope            (launched by GNOME Shell)
    app-com.anthropic.Claude-20929.scope     (no launcher part)
    app-flatpak-us.zoom.Zoom-4242.scope      (Flatpak)
    app-gnome-foo@0a1b2c.service             (systemd-started app)
    app-dbus\\x2d:1.1\\x2dorg.gnome.Nautilus.slice   (D-Bus activated)

See the XDG "desktop entry" systemd naming convention. A literal `-` inside
a component is escaped as `\\x2d`, so unescaped dashes separate components.

The daemon runs as root and reads these from the cgroup v2 tree, which also
covers apps the child launches without going through GNOME Shell (a file
manager, a terminal command started in its own scope, ...). No gi imports.
"""

import os
import re
import signal

_ESCAPE_RE = re.compile(r'\\x([0-9a-fA-F]{2})')


def unescape(component):
    """Undo systemd unit-name escaping (`\\x2d` -> `-`)."""
    return _ESCAPE_RE.sub(lambda m: chr(int(m.group(1), 16)), component)


def parse_app_unit(name):
    """Return the application id a unit under app.slice belongs to, or None.

    None means the unit is not an app (for example
    `app-gnome\\x2dsession\\x2dmanager.slice`) and must be left alone.
    """
    if not name.startswith('app-'):
        return None

    if name.endswith('.scope'):
        parts = name[len('app-'):-len('.scope')].split('-')
        # [launcher, app id, random] or [app id, random]
        if len(parts) == 3:
            app_id = parts[1]
        elif len(parts) == 2:
            app_id = parts[0]
        else:
            return None
        return unescape(app_id) or None

    if name.endswith('.service'):
        core = name[len('app-'):-len('.service')].split('@', 1)[0]
        parts = core.split('-')
        # [launcher, app id] or [app id]
        if len(parts) == 2:
            app_id = parts[1]
        elif len(parts) == 1:
            app_id = parts[0]
        else:
            return None
        return unescape(app_id) or None

    if name.endswith('.slice'):
        core = name[len('app-'):-len('.slice')]
        if '-' in core:
            return None
        # D-Bus activated: "dbus-<unique bus name>-<app id>"
        parts = unescape(core).split('-', 2)
        if len(parts) == 3 and parts[0] == 'dbus' and parts[2]:
            return parts[2]
        return None

    return None


def app_slice_path(cgroup_root, uid):
    return os.path.join(cgroup_root, 'user.slice', f'user-{uid}.slice',
                        f'user@{uid}.service', 'app.slice')


def list_app_units(cgroup_root, uid):
    """List (unit name, app id, cgroup path) for the apps @uid is running."""
    base = app_slice_path(cgroup_root, uid)
    try:
        names = sorted(os.listdir(base))
    except OSError:
        return []

    units = []
    for name in names:
        path = os.path.join(base, name)
        if not os.path.isdir(path):
            continue
        app_id = parse_app_unit(name)
        if app_id:
            units.append((name, app_id, path))
    return units


def _cgroup_pids(path):
    pids = []
    for root, _dirs, files in os.walk(path):
        if 'cgroup.procs' not in files:
            continue
        try:
            with open(os.path.join(root, 'cgroup.procs')) as f:
                pids.extend(int(line) for line in f if line.strip())
        except (OSError, ValueError):
            continue
    return pids


def kill_cgroup(path):
    """Kill every process in the cgroup at @path. Returns True on success."""
    try:
        # cgroup v2 (Linux 5.14+): kills the whole subtree atomically, so a
        # process cannot escape by forking while we walk the list.
        with open(os.path.join(path, 'cgroup.kill'), 'w') as f:
            f.write('1')
        return True
    except OSError:
        pass

    ok = True
    for pid in _cgroup_pids(path):
        try:
            os.kill(pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        except OSError:
            ok = False
    return ok
