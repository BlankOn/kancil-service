"""kancild: the system-wide Kancil parental controls daemon.

Runs as root on the system bus. It keeps the per-child policies and the
daily screen-time ledger in /var/lib/kancil, counts time while a child's
session is active and unlocked, warns the desktop before time runs out,
locks (or ends) the child's sessions when it does, and stops apps the
policy does not allow.

The desktop (the Kancil GNOME Shell extension) is only a client: it reads
the status and draws the interface. Turning the extension off does not lift
any limit, because everything is enforced here.
"""

import argparse
import json
import os
import pwd
import signal
import sys
import time

import gi
gi.require_version('Gio', '2.0')
from gi.repository import Gio, GLib

from . import BUS_NAME, INTERFACE, OBJECT_PATH, POLKIT_ACTION_MANAGE, VERSION
from .apps import units_to_stop
from .policy import PolicyError, is_app_allowed, validate_policy
from .status import build_status, crossed_thresholds
from .storage import load_json, save_json
from .units import kill_cgroup, list_app_units
from .usage import UsageLedger

INTROSPECTION_XML = f'''
<node>
  <interface name="{INTERFACE}">
    <!-- For the calling user (the child's desktop). -->
    <method name="GetStatus">
      <arg type="s" name="status_json" direction="out"/>
    </method>
    <method name="IsAppAllowed">
      <arg type="s" name="app_id" direction="in"/>
      <arg type="b" name="allowed" direction="out"/>
    </method>

    <!-- For parents. Need the {POLKIT_ACTION_MANAGE} polkit action, except
         that a user may always read their own policy and status. -->
    <method name="GetUserStatus">
      <arg type="s" name="user" direction="in"/>
      <arg type="s" name="status_json" direction="out"/>
    </method>
    <method name="ListPolicies">
      <arg type="s" name="policies_json" direction="out"/>
    </method>
    <method name="GetPolicy">
      <arg type="s" name="user" direction="in"/>
      <arg type="s" name="policy_json" direction="out"/>
    </method>
    <method name="SetPolicy">
      <arg type="s" name="user" direction="in"/>
      <arg type="s" name="policy_json" direction="in"/>
    </method>
    <method name="RemovePolicy">
      <arg type="s" name="user" direction="in"/>
    </method>
    <method name="GrantExtraTime">
      <arg type="s" name="user" direction="in"/>
      <arg type="u" name="minutes" direction="in"/>
    </method>
    <method name="ResetUsage">
      <arg type="s" name="user" direction="in"/>
    </method>

    <signal name="PolicyChanged">
      <arg type="s" name="user"/>
    </signal>
    <signal name="TimeWarning">
      <arg type="s" name="user"/>
      <arg type="u" name="seconds_left"/>
    </signal>
    <signal name="TimeUp">
      <arg type="s" name="user"/>
    </signal>
    <signal name="AppBlocked">
      <arg type="s" name="user"/>
      <arg type="s" name="app_id"/>
    </signal>

    <property name="Version" type="s" access="read"/>
  </interface>
</node>
'''

ERROR_PREFIX = INTERFACE + '.Error.'
MAX_EXTRA_MINUTES = 24 * 60
SAVE_INTERVAL = 60


class DBusError(Exception):
    def __init__(self, name, message):
        super().__init__(message)
        self.name = ERROR_PREFIX + name
        self.message = message


def _today():
    lt = time.localtime()
    return time.strftime('%Y-%m-%d', lt), lt.tm_hour * 60 + lt.tm_min


def _lookup_user(user):
    try:
        entry = pwd.getpwnam(user)
    except (KeyError, TypeError):
        raise DBusError('NoSuchUser', f'no such user: {user!r}')
    if entry.pw_uid == 0:
        raise DBusError('InvalidUser', 'the root account cannot be managed')
    return entry


class Daemon:
    def __init__(self, args):
        self.args = args
        self.bus_type = Gio.BusType.SESSION if args.session else Gio.BusType.SYSTEM
        self.policies_path = os.path.join(args.state_dir, 'policies.json')
        self.usage_path = os.path.join(args.state_dir, 'usage.json')

        self.policies = {}
        for user, data in load_json(self.policies_path, {}).items():
            try:
                self.policies[user] = validate_policy(data)
            except PolicyError as e:
                print(f'kancil: ignoring the stored policy of {user}: {e}')
        self.ledger = UsageLedger(load_json(self.usage_path, {}))

        self.connection = None
        self.loop = GLib.MainLoop()
        self.logind = None
        self._last_mono = time.monotonic()
        self._last_save = self._last_mono
        self._usage_dirty = False
        self._warned = {}       # user -> (date, set of thresholds)
        self._can_use = {}      # user -> bool from the previous tick
        self._blocked_seen = {}  # user -> set of unit names already reported

    # ---- persistence -------------------------------------------------------

    def _save_policies(self):
        save_json(self.policies_path, self.policies)

    def _save_usage(self, force=False):
        now = time.monotonic()
        if self._usage_dirty and (force or now - self._last_save >= SAVE_INTERVAL):
            try:
                save_json(self.usage_path, self.ledger.to_dict())
                self._usage_dirty = False
            except OSError as e:
                print(f'kancil: could not save usage: {e}')
            self._last_save = now

    # ---- signals -----------------------------------------------------------

    def _emit(self, name, fmt, values):
        if self.connection:
            self.connection.emit_signal(None, OBJECT_PATH, INTERFACE, name,
                                        GLib.Variant(fmt, values))

    # ---- the periodic check --------------------------------------------------

    def _tick(self):
        now = time.monotonic()
        # Cap the step so a suspend/resume gap is not counted as screen time.
        delta = min(max(0.0, now - self._last_mono), self.args.tick * 3)
        self._last_mono = now
        date, minute = _today()
        sessions = self.logind.sessions_by_uid() if self.logind else {}

        for user, policy in list(self.policies.items()):
            try:
                uid = pwd.getpwnam(user).pw_uid
            except KeyError:
                continue
            user_sessions = sessions.get(uid, [])

            in_use = any(s['active'] and not s['locked'] for s in user_sessions)
            if in_use and delta > 0:
                self.ledger.add_used(user, date, delta)
                self._usage_dirty = True

            status = build_status(user, policy, self.ledger, date, minute)
            self._maybe_warn(user, date, status)

            can_use = status['can_use']
            if not can_use and self._can_use.get(user, True):
                self._emit('TimeUp', '(s)', (user,))
            self._can_use[user] = can_use

            if not self.args.enforce:
                continue
            if not can_use:
                for session in user_sessions:
                    if policy['on_time_up'] == 'logout':
                        self.logind.terminate(session)
                    elif not session['locked']:
                        self.logind.lock(session)
            if user_sessions:
                self._stop_forbidden_apps(user, uid, policy)

        self._save_usage()
        return GLib.SOURCE_CONTINUE

    def _maybe_warn(self, user, date, status):
        warned_date, warned = self._warned.get(user, (None, set()))
        if warned_date != date:
            warned = set()
        crossed = crossed_thresholds(status.get('remaining_seconds'), warned)
        if crossed:
            warned.update(crossed)
            self._emit('TimeWarning', '(su)', (user, status['remaining_seconds']))
        self._warned[user] = (date, warned)

    def _stop_forbidden_apps(self, user, uid, policy):
        seen = self._blocked_seen.setdefault(user, set())
        current = set()
        for name, app_id, path in units_to_stop(
                policy, list_app_units(self.args.cgroup_root, uid)):
            current.add(name)
            if kill_cgroup(path) and name not in seen:
                print(f'kancil: stopped {app_id} ({name}) for {user}')
                self._emit('AppBlocked', '(ss)', (user, app_id + '.desktop'))
        self._blocked_seen[user] = current

    def _rearm(self, user):
        """Forget warnings and time-up state after the budget changed."""
        self._warned.pop(user, None)
        self._can_use.pop(user, None)

    # ---- D-Bus ---------------------------------------------------------------

    def _caller_user(self, sender):
        reply = self.connection.call_sync(
            'org.freedesktop.DBus', '/org/freedesktop/DBus', 'org.freedesktop.DBus',
            'GetConnectionUnixUser', GLib.Variant('(s)', (sender,)),
            GLib.VariantType('(u)'), Gio.DBusCallFlags.NONE, 5000, None)
        uid = reply.unpack()[0]
        try:
            return pwd.getpwuid(uid).pw_name
        except KeyError:
            return str(uid)

    def _authorize(self, invocation, handler, self_user=None):
        """Run @handler() once the caller may manage Kancil, or answer with an
        error. A caller acting on their own account (@self_user) is let in
        without asking polkit."""
        sender = invocation.get_sender()
        if self_user is not None and self._caller_user(sender) == self_user:
            self._reply(invocation, handler)
            return
        if not self.args.polkit:
            self._reply(invocation, handler)
            return

        from .polkit import check_authorization

        def done(authorized, error):
            if authorized:
                self._reply(invocation, handler)
            else:
                invocation.return_dbus_error(
                    ERROR_PREFIX + 'NotAuthorized',
                    error or 'not authorized to manage parental controls')

        check_authorization(sender, POLKIT_ACTION_MANAGE, done)

    def _reply(self, invocation, handler):
        try:
            result = handler()
        except DBusError as e:
            invocation.return_dbus_error(e.name, e.message)
        except PolicyError as e:
            invocation.return_dbus_error(ERROR_PREFIX + 'InvalidPolicy', str(e))
        except Exception as e:  # Keep the daemon alive on bugs.
            print(f'kancil: internal error: {e!r}')
            invocation.return_dbus_error(ERROR_PREFIX + 'Failed', str(e))
        else:
            invocation.return_value(result)

    def _status_of(self, user):
        date, minute = _today()
        return build_status(user, self.policies.get(user), self.ledger, date, minute)

    def _on_method_call(self, connection, sender, path, iface, method, params, invocation):
        args = params.unpack()

        if method == 'GetStatus':
            def handler():
                user = self._caller_user(sender)
                return GLib.Variant('(s)', (json.dumps(self._status_of(user)),))
            self._reply(invocation, handler)

        elif method == 'IsAppAllowed':
            def handler():
                user = self._caller_user(sender)
                return GLib.Variant('(b)', (is_app_allowed(self.policies.get(user), args[0]),))
            self._reply(invocation, handler)

        elif method == 'GetUserStatus':
            user = args[0]
            self._authorize(invocation, lambda: GLib.Variant(
                '(s)', (json.dumps(self._status_of(_lookup_user(user).pw_name)),)),
                self_user=user)

        elif method == 'GetPolicy':
            user = args[0]

            def handler():
                _lookup_user(user)
                return GLib.Variant('(s)', (json.dumps(self.policies.get(user)),))
            self._authorize(invocation, handler, self_user=user)

        elif method == 'ListPolicies':
            self._authorize(invocation, lambda: GLib.Variant(
                '(s)', (json.dumps(self.policies, sort_keys=True),)))

        elif method == 'SetPolicy':
            user, policy_json = args

            def handler():
                _lookup_user(user)
                try:
                    data = json.loads(policy_json)
                except ValueError as e:
                    raise PolicyError(f'policy is not valid JSON: {e}')
                self.policies[user] = validate_policy(data)
                self._save_policies()
                self._rearm(user)
                self._emit('PolicyChanged', '(s)', (user,))
                self._tick()  # Apply it right away.
                return None
            self._authorize(invocation, handler)

        elif method == 'RemovePolicy':
            user = args[0]

            def handler():
                if self.policies.pop(user, None) is not None:
                    self._save_policies()
                    self._rearm(user)
                    self._emit('PolicyChanged', '(s)', (user,))
                return None
            self._authorize(invocation, handler)

        elif method == 'GrantExtraTime':
            user, minutes = args

            def handler():
                _lookup_user(user)
                if not 0 < minutes <= MAX_EXTRA_MINUTES:
                    raise DBusError('InvalidArgs',
                                    f'minutes must be between 1 and {MAX_EXTRA_MINUTES}')
                self.ledger.grant_extra(user, _today()[0], minutes * 60)
                self._usage_dirty = True
                self._save_usage(force=True)
                self._rearm(user)
                self._emit('PolicyChanged', '(s)', (user,))
                return None
            self._authorize(invocation, handler)

        elif method == 'ResetUsage':
            user = args[0]

            def handler():
                _lookup_user(user)
                self.ledger.reset(user, _today()[0])
                self._usage_dirty = True
                self._save_usage(force=True)
                self._rearm(user)
                self._emit('PolicyChanged', '(s)', (user,))
                return None
            self._authorize(invocation, handler)

        else:
            invocation.return_dbus_error('org.freedesktop.DBus.Error.UnknownMethod',
                                         f'unknown method {method}')

    def _on_get_property(self, connection, sender, path, iface, name):
        if name == 'Version':
            return GLib.Variant('s', VERSION)
        return None

    def _on_bus_acquired(self, connection, name):
        self.connection = connection
        node = Gio.DBusNodeInfo.new_for_xml(INTROSPECTION_XML)
        connection.register_object(OBJECT_PATH, node.interfaces[0],
                                   self._on_method_call, self._on_get_property, None)

    def _on_name_lost(self, connection, name):
        print(f'kancil: could not own {name} (already running, or not allowed by the bus policy)')
        self.loop.quit()

    def _quit(self):
        self._save_usage(force=True)
        self.loop.quit()
        return GLib.SOURCE_REMOVE

    def run(self):
        # Reading sessions needs no privileges, so time is counted in the
        # session-bus development mode too.
        from .logind import Logind
        self.logind = Logind()

        Gio.bus_own_name(self.bus_type, BUS_NAME, Gio.BusNameOwnerFlags.NONE,
                         self._on_bus_acquired, None, self._on_name_lost)
        GLib.timeout_add_seconds(self.args.tick, self._tick)
        for sig in (signal.SIGTERM, signal.SIGINT):
            _unix_signal_add(GLib.PRIORITY_HIGH, sig, self._quit)
        print(f'kancil: {VERSION} running on the {"session" if self.args.session else "system"} bus'
              f'{"" if self.args.enforce else " (not enforcing)"}', flush=True)
        self.loop.run()


def _unix_signal_add(priority, signum, handler):
    try:
        gi.require_version('GLibUnix', '2.0')
        from gi.repository import GLibUnix
        return GLibUnix.signal_add(priority, signum, handler)
    except (ImportError, ValueError):
        return GLib.unix_signal_add(priority, signum, handler)


def parse_args(argv=None):
    parser = argparse.ArgumentParser(prog='kancild', description='Kancil parental controls daemon')
    parser.add_argument('--session', action='store_true',
                        help='use the session bus (development only)')
    parser.add_argument('--state-dir', default='/var/lib/kancil')
    parser.add_argument('--cgroup-root', default='/sys/fs/cgroup')
    parser.add_argument('--tick', type=int, default=10, help='seconds between checks')
    parser.add_argument('--no-enforce', dest='enforce', action='store_false',
                        help='count time and report, but never lock sessions or stop apps')
    parser.add_argument('--no-polkit', dest='polkit', action='store_false',
                        help='let every caller manage policies (development only)')
    args = parser.parse_args(argv)
    if args.tick < 1:
        parser.error('--tick must be at least 1')
    if not args.polkit and not args.session:
        parser.error('--no-polkit is only allowed together with --session')
    return args


def main(argv=None):
    args = parse_args(argv)
    sys.stdout.reconfigure(line_buffering=True)
    Daemon(args).run()


if __name__ == '__main__':
    main()
