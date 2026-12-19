"""kancild: the system-wide Kancil parental controls daemon.

Runs as root on the system bus. It keeps the per-child policies, today's
screen time (overall and per app) and a detailed history of which app was in
front, in /var/lib/kancil. It counts time while a child's session is active,
unlocked and not idle, warns the desktop before time runs out, and stops apps
the policy does not allow or whose own time is up.

The desktop (the Kancil GNOME Shell extension) is a client: it reports the
app in front, shows the child's interface and the rest screen when time is
up. When it stops reporting while time is up (turned off, broken), the
session is ended instead.

Parents manage it from the Kancil Control Center inside the child's session,
with a parent PIN held here (see auth.py). Kancil is a soft layer on a
computer and account that belong to the child.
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

from . import BUS_NAME, INTERFACE, OBJECT_PATH, VERSION
from .activity import ActivityStore, usage_report
from .apps import is_parent_app, units_to_stop
from .auth import Backoff, PinError, UnlockTable, hash_pin, validate_pin, verify_pin
from .policy import PolicyError, is_app_allowed, normalize_app_id, validate_policy
from .status import build_status, countable_seconds, crossed_thresholds, passed_thresholds
from .storage import load_json, save_json
from .units import kill_cgroup, list_app_units
from .usage import UsageLedger
from .touchscreen import Touchscreen, TouchscreenError
from .youtube import enabled_entries

INTROSPECTION_XML = f'''
<node>
  <interface name="{INTERFACE}">
    <!-- For the child's desktop (the calling user). -->
    <method name="GetStatus">
      <arg type="s" name="status_json" direction="out"/>
    </method>
    <method name="IsAppAllowed">
      <arg type="s" name="app_id" direction="in"/>
      <arg type="b" name="allowed" direction="out"/>
    </method>
    <method name="ReportActivity">
      <arg type="s" name="app_id" direction="in"/>
      <arg type="b" name="idle" direction="in"/>
    </method>
    <method name="GetYoutubeAllowList">
      <arg type="s" name="list_json" direction="out"/>
    </method>

    <!-- The computer's touchscreen, for every account. -->
    <method name="GetTouchscreen">
      <arg type="s" name="state_json" direction="out"/>
    </method>
    <method name="SetTouchscreen">
      <arg type="b" name="enabled" direction="in"/>
    </method>

    <!-- Parent PIN. -->
    <method name="GetAuthState">
      <arg type="s" name="state_json" direction="out"/>
    </method>
    <method name="Unlock">
      <arg type="s" name="pin" direction="in"/>
      <arg type="b" name="ok" direction="out"/>
    </method>
    <method name="Lock"/>
    <method name="SetPin">
      <arg type="s" name="pin" direction="in"/>
    </method>
    <method name="ResetPin"/>

    <!-- For parents: need the PIN (or root), except that a user may always
         read their own policy, status and usage, and may manage their own
         account while no PIN has been set. -->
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
    <method name="GrantAppExtraTime">
      <arg type="s" name="user" direction="in"/>
      <arg type="s" name="app_id" direction="in"/>
      <arg type="u" name="minutes" direction="in"/>
    </method>
    <method name="ResetUsage">
      <arg type="s" name="user" direction="in"/>
    </method>
    <method name="GetUsage">
      <arg type="s" name="user" direction="in"/>
      <arg type="u" name="days" direction="in"/>
      <arg type="s" name="usage_json" direction="out"/>
    </method>

    <signal name="PolicyChanged">
      <arg type="s" name="user"/>
    </signal>
    <signal name="AuthChanged"/>
    <signal name="TimeWarning">
      <arg type="s" name="user"/>
      <arg type="u" name="seconds_left"/>
    </signal>
    <signal name="TimeUp">
      <arg type="s" name="user"/>
    </signal>
    <signal name="AppTimeWarning">
      <arg type="s" name="user"/>
      <arg type="s" name="app_id"/>
      <arg type="u" name="seconds_left"/>
    </signal>
    <signal name="AppTimeUp">
      <arg type="s" name="user"/>
      <arg type="s" name="app_id"/>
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
MAX_USAGE_DAYS = 90
SAVE_INTERVAL = 60
# A desktop report older than this no longer says what is in front.
REPORT_STALE_SECONDS = 90
# Time up: how long the session may stay before it is ended, when it has to be.
LOGOUT_GRACE_SECONDS = 30
NO_REST_SCREEN_GRACE_SECONDS = 60


class DBusError(Exception):
    def __init__(self, name, message):
        super().__init__(message)
        self.name = ERROR_PREFIX + name
        self.message = message


def _today():
    lt = time.localtime()
    return time.strftime('%Y-%m-%d', lt), lt.tm_hour * 60 + lt.tm_min


def _local_midnight(days_ago=0):
    lt = time.localtime()
    return time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday - days_ago, 0, 0, 0, 0, 0, -1))


def _lookup_user(user):
    try:
        entry = pwd.getpwnam(user)
    except (KeyError, TypeError):
        raise DBusError('NoSuchUser', f'no such user: {user!r}')
    if entry.pw_uid == 0:
        raise DBusError('InvalidUser', 'the root account cannot be managed')
    return entry


def _desktop_id(app_id):
    app_id = normalize_app_id(app_id)
    return app_id + '.desktop' if app_id else ''


class Daemon:
    def __init__(self, args):
        self.args = args
        self.bus_type = Gio.BusType.SESSION if args.session else Gio.BusType.SYSTEM
        self.policies_path = os.path.join(args.state_dir, 'policies.json')
        self.usage_path = os.path.join(args.state_dir, 'usage.json')
        self.auth_path = os.path.join(args.state_dir, 'auth.json')

        self.policies = {}
        for user, data in load_json(self.policies_path, {}).items():
            try:
                self.policies[user] = validate_policy(data)
            except PolicyError as e:
                print(f'kancil: ignoring the stored policy of {user}: {e}')
        self.ledger = UsageLedger(load_json(self.usage_path, {}))
        self.pin_record = load_json(self.auth_path, {}).get('pin')
        self.activity = ActivityStore(os.path.join(args.state_dir, 'activity.db'))
        if args.session:
            # Development: no root, so a rule file in the state directory and
            # no udev calls.
            self.touchscreen = Touchscreen(
                rule_path=os.path.join(args.state_dir, 'touchscreen.rules'),
                run=lambda argv: print(f'kancil: (development) would run {" ".join(argv)}'))
        else:
            self.touchscreen = Touchscreen()

        self.unlocks = UnlockTable()
        self.backoff = Backoff()

        self.connection = None
        self.loop = GLib.MainLoop()
        self.logind = None
        self._last_mono = time.monotonic()
        self._last_save = self._last_mono
        self._last_prune = None
        self._usage_dirty = False
        self._reports = {}       # user -> {'app', 'idle', 'at'}
        self._warned = {}        # user -> (date, set of thresholds)
        self._app_warned = {}    # user -> (date, {app: set of thresholds})
        self._app_time_up = {}   # user -> (date, set of apps reported)
        self._can_use = {}       # user -> bool from the previous tick
        self._time_up_since = {}  # user -> monotonic time the session first had no time
        self._blocked_seen = {}  # user -> set of unit names already reported

    # ---- persistence -------------------------------------------------------

    def _save_policies(self):
        save_json(self.policies_path, self.policies)

    def _save_auth(self):
        save_json(self.auth_path, {'pin': self.pin_record} if self.pin_record else {})

    def _save_usage(self, force=False):
        now = time.monotonic()
        if force or now - self._last_save >= SAVE_INTERVAL:
            if self._usage_dirty:
                try:
                    save_json(self.usage_path, self.ledger.to_dict())
                    self._usage_dirty = False
                except OSError as e:
                    print(f'kancil: could not save usage: {e}')
            self.activity.commit()
            self._last_save = now

    # ---- signals -----------------------------------------------------------

    def _emit(self, name, fmt, values):
        if self.connection:
            self.connection.emit_signal(None, OBJECT_PATH, INTERFACE, name,
                                        GLib.Variant(fmt, values) if fmt else None)

    # ---- the periodic check --------------------------------------------------

    def _tick(self):
        now = time.monotonic()
        wall = time.time()
        # Screen time stops while suspended: time.monotonic() does not run
        # during suspend on Linux. The cap is a second guard for long stalls.
        # Logged out, switched away or locked sessions are not in use below,
        # the desktop reports idle while the screen is dark, and nothing
        # counts while a parents' tool (Control Center, Warsi) is in front.
        delta = min(max(0.0, now - self._last_mono), self.args.tick * 3)
        self._last_mono = now
        date, minute = _today()
        sessions = self.logind.sessions_by_uid() if self.logind else {}

        if self._last_prune != date:
            self._last_prune = date
            self.activity.prune()

        for user, policy in list(self.policies.items()):
            try:
                uid = pwd.getpwnam(user).pw_uid
            except KeyError:
                continue
            user_sessions = sessions.get(uid, [])
            in_use = any(s['active'] and not s['locked'] for s in user_sessions)

            report = self._reports.get(user)
            reporting = report is not None and now - report['at'] < REPORT_STALE_SECONDS
            idle = reporting and report['idle']

            # A parent at the Control Center or in Warsi is not the child's
            # screen time.
            parent = reporting and is_parent_app(report['app'])
            counted = (countable_seconds(user, policy, self.ledger, date, minute, delta)
                       if in_use and not idle and not parent else 0.0)
            if counted > 0:
                self.ledger.add_used(user, date, counted)
                app = self._validated_app(uid, report['app']) if reporting else ''
                if app:
                    self.ledger.add_app_used(user, date, app, counted)
                self.activity.record(user, app, wall - counted, wall)
                self._usage_dirty = True

            status = build_status(user, policy, self.ledger, date, minute)
            self._maybe_warn(user, date, status)
            self._maybe_warn_apps(user, date, status)

            can_use = status['can_use']
            if not can_use and self._can_use.get(user, True):
                self._emit('TimeUp', '(s)', (user,))
            self._can_use[user] = can_use

            if not self.args.enforce:
                continue
            self._enforce_time_up(user, policy, can_use, reporting, user_sessions, now)
            if user_sessions:
                self._stop_apps(user, uid, policy, status)

        self._save_usage()
        return GLib.SOURCE_CONTINUE

    def _validated_app(self, uid, app_id):
        """@app_id when that app really runs for this user, else ''."""
        app_id = _desktop_id(app_id)
        if not app_id:
            return ''
        running = {_desktop_id(a) for _n, a, _p in list_app_units(self.args.cgroup_root, uid)}
        return app_id if app_id in running else ''

    def _enforce_time_up(self, user, policy, can_use, reporting, user_sessions, now):
        if can_use or not user_sessions:
            self._time_up_since.pop(user, None)
            return
        since = self._time_up_since.setdefault(user, now)
        if policy['on_time_up'] == 'logout':
            grace = LOGOUT_GRACE_SECONDS
        elif reporting:
            return  # The desktop shows the rest screen.
        else:
            grace = NO_REST_SCREEN_GRACE_SECONDS
        if now - since >= grace:
            print(f'kancil: time is up for {user}, ending the session')
            for session in user_sessions:
                self.logind.terminate(session)
            self._time_up_since.pop(user, None)

    def _maybe_warn(self, user, date, status):
        warned_date, warned = self._warned.get(user, (None, set()))
        if warned_date != date:
            warned = set()
        crossed = crossed_thresholds(status.get('remaining_seconds'), warned)
        if crossed:
            warned.update(crossed)
            self._emit('TimeWarning', '(su)', (user, status['remaining_seconds']))
        self._warned[user] = (date, warned)

    def _maybe_warn_apps(self, user, date, status):
        warned_date, warned = self._app_warned.get(user, (None, {}))
        if warned_date != date:
            warned = {}
        up_date, up = self._app_time_up.get(user, (None, set()))
        if up_date != date:
            up = set()
        for app, info in status.get('apps', {}).items():
            remaining = info['remaining_seconds']
            if remaining == 0:
                if app not in up:
                    up.add(app)
                    self._emit('AppTimeUp', '(ss)', (user, app))
                continue
            up.discard(app)
            seen = warned.setdefault(app, set())
            crossed = crossed_thresholds(remaining, seen)
            if crossed:
                seen.update(crossed)
                self._emit('AppTimeWarning', '(ssu)', (user, app, remaining))
        self._app_warned[user] = (date, warned)
        self._app_time_up[user] = (date, up)

    def _stop_apps(self, user, uid, policy, status):
        """Stop apps the policy does not allow, and apps whose own time is up."""
        units = list_app_units(self.args.cgroup_root, uid)
        time_up = set(status.get('apps_time_up', []))
        stop = units_to_stop(policy, units)
        stop += [u for u in units if _desktop_id(u[1]) in time_up and u not in stop]

        seen = self._blocked_seen.setdefault(user, set())
        current = set()
        for name, app_id, path in stop:
            current.add(name)
            if kill_cgroup(path) and name not in seen:
                print(f'kancil: stopped {app_id} ({name}) for {user}')
                self._emit('AppBlocked', '(ss)', (user, _desktop_id(app_id)))
        self._blocked_seen[user] = current

    def _rearm(self, user):
        """Start over after the budget changed (extra time, a new policy).

        Warnings for what is left now count as given: a change must not warn
        by itself ("10 minutes left" for every app right after a parent added
        time). The next threshold crossed warns as usual.
        """
        self._app_time_up.pop(user, None)
        self._can_use.pop(user, None)
        self._time_up_since.pop(user, None)
        date, _minute = _today()
        status = self._status_of(user)
        self._warned[user] = (date, passed_thresholds(status.get('remaining_seconds')))
        self._app_warned[user] = (date, {
            app: passed_thresholds(info['remaining_seconds'])
            for app, info in status.get('apps', {}).items()})

    def _changed(self, user):
        self._rearm(user)
        self._emit('PolicyChanged', '(s)', (user,))
        self._tick()  # Apply it right away.

    # ---- D-Bus: who is calling -----------------------------------------------

    def _caller_uid(self, sender):
        reply = self.connection.call_sync(
            'org.freedesktop.DBus', '/org/freedesktop/DBus', 'org.freedesktop.DBus',
            'GetConnectionUnixUser', GLib.Variant('(s)', (sender,)),
            GLib.VariantType('(u)'), Gio.DBusCallFlags.NONE, 5000, None)
        return reply.unpack()[0]

    def _caller_user(self, sender):
        uid = self._caller_uid(sender)
        try:
            return pwd.getpwuid(uid).pw_name
        except KeyError:
            return str(uid)

    def _may_manage(self, sender, target_user=None):
        """Whether @sender may change Kancil settings (for @target_user)."""
        if self.args.no_auth or self._caller_uid(sender) == 0:
            return True
        if self.unlocks.is_unlocked(sender):
            return True
        # Before a PIN exists, a user may manage their own account.
        return (not self.pin_record and target_user is not None and
                target_user == self._caller_user(sender))

    def _require_manage(self, sender, target_user=None):
        if not self._may_manage(sender, target_user):
            raise DBusError('PinRequired', 'the parent PIN is needed for this')

    def _require_self_or_manage(self, sender, user):
        if self._caller_user(sender) != user:
            self._require_manage(sender, user)

    # ---- D-Bus: methods ------------------------------------------------------

    def _reply(self, invocation, handler):
        try:
            result = handler()
        except DBusError as e:
            invocation.return_dbus_error(e.name, e.message)
        except PolicyError as e:
            invocation.return_dbus_error(ERROR_PREFIX + 'InvalidPolicy', str(e))
        except PinError as e:
            invocation.return_dbus_error(ERROR_PREFIX + 'InvalidPin', str(e))
        except Exception as e:  # Keep the daemon alive on bugs.
            print(f'kancil: internal error: {e!r}')
            invocation.return_dbus_error(ERROR_PREFIX + 'Failed', str(e))
        else:
            invocation.return_value(result)

    def _status_of(self, user):
        date, minute = _today()
        return build_status(user, self.policies.get(user), self.ledger, date, minute)

    def _usage_of(self, user, days):
        if not 1 <= days <= MAX_USAGE_DAYS:
            raise DBusError('InvalidArgs', f'days must be between 1 and {MAX_USAGE_DAYS}')
        self.activity.commit()
        start = _local_midnight(days - 1)
        report = usage_report(self.activity.query(user, start, time.time()))
        report['days_requested'] = days
        return report

    @staticmethod
    def _json(value):
        return GLib.Variant('(s)', (json.dumps(value),))

    def _handlers(self, sender, args):
        """Method name -> function computing the reply (or raising)."""
        def get_status():
            return self._json(self._status_of(self._caller_user(sender)))

        def app_allowed():
            user = self._caller_user(sender)
            app = _desktop_id(args[0])
            status = self._status_of(user)
            allowed = is_parent_app(app) or (
                is_app_allowed(self.policies.get(user), app) and
                app not in status.get('apps_time_up', []))
            return GLib.Variant('(b)', (allowed,))

        def report_activity():
            app_id, idle = args
            user = self._caller_user(sender)
            if user in self.policies:
                self._reports[user] = {'app': _desktop_id(app_id), 'idle': bool(idle),
                                       'at': time.monotonic()}
            return None

        def get_youtube_allow_list():
            policy = self.policies.get(self._caller_user(sender))
            return self._json(None if policy is None else enabled_entries(policy.get('youtube', [])))

        def get_touchscreen():
            return self._json(self.touchscreen.state())

        def set_touchscreen():
            # The whole computer, every account: parents only.
            self._require_manage(sender)
            try:
                self.touchscreen.set_enabled(bool(args[0]))
            except TouchscreenError as e:
                raise DBusError('Failed', str(e))
            return None

        def get_auth_state():
            return self._json({
                'pin_set': bool(self.pin_record),
                'unlocked': self._may_manage(sender) if self.pin_record else False,
                'wait_seconds': self.backoff.wait_seconds(),
            })

        def unlock():
            wait = self.backoff.wait_seconds()
            if wait > 0:
                raise DBusError('TooManyAttempts', f'try again in {wait} seconds')
            if not self.pin_record:
                return GLib.Variant('(b)', (True,))
            if verify_pin(self.pin_record, args[0]):
                self.backoff.succeeded()
                self.unlocks.unlock(sender)
                return GLib.Variant('(b)', (True,))
            self.backoff.failed()
            return GLib.Variant('(b)', (False,))

        def lock():
            self.unlocks.lock(sender)
            return None

        def set_pin():
            if self.pin_record:
                self._require_manage(sender)
            self.pin_record = hash_pin(validate_pin(args[0]))
            self._save_auth()
            # Whoever set it is unlocked for the rest of their setup.
            self.unlocks.lock_all()
            self.unlocks.unlock(sender)
            self._emit('AuthChanged', None, None)
            return None

        def reset_pin():
            if not (self.args.no_auth or self._caller_uid(sender) == 0):
                raise DBusError('NotAuthorized', 'only root can reset the parent PIN '
                                '(sudo kancilctl reset-pin)')
            self.pin_record = None
            self._save_auth()
            self.unlocks.lock_all()
            self.backoff.succeeded()
            self._emit('AuthChanged', None, None)
            return None

        def get_user_status():
            user = _lookup_user(args[0]).pw_name
            self._require_self_or_manage(sender, user)
            return self._json(self._status_of(user))

        def list_policies():
            if self._may_manage(sender):
                return self._json(self.policies)
            user = self._caller_user(sender)
            return self._json({u: p for u, p in self.policies.items() if u == user})

        def get_policy():
            user = _lookup_user(args[0]).pw_name
            self._require_self_or_manage(sender, user)
            return self._json(self.policies.get(user))

        def set_policy():
            user, policy_json = args
            _lookup_user(user)
            self._require_manage(sender, user)
            try:
                data = json.loads(policy_json)
            except ValueError as e:
                raise PolicyError(f'policy is not valid JSON: {e}')
            self.policies[user] = validate_policy(data)
            self._save_policies()
            self._changed(user)
            return None

        def remove_policy():
            user = args[0]
            self._require_manage(sender, user)
            if self.policies.pop(user, None) is not None:
                self._save_policies()
                self._reports.pop(user, None)
                self._changed(user)
            return None

        def grant_extra_time():
            user, minutes = args
            _lookup_user(user)
            self._require_manage(sender, user)
            if not 0 < minutes <= MAX_EXTRA_MINUTES:
                raise DBusError('InvalidArgs', f'minutes must be between 1 and {MAX_EXTRA_MINUTES}')
            self.ledger.grant_extra(user, _today()[0], minutes * 60)
            self._usage_dirty = True
            self._save_usage(force=True)
            self._changed(user)
            return None

        def grant_app_extra_time():
            user, app_id, minutes = args
            _lookup_user(user)
            self._require_manage(sender, user)
            app = _desktop_id(app_id)
            if not app:
                raise DBusError('InvalidArgs', 'an app id is needed')
            if not 0 < minutes <= MAX_EXTRA_MINUTES:
                raise DBusError('InvalidArgs', f'minutes must be between 1 and {MAX_EXTRA_MINUTES}')
            self.ledger.grant_app_extra(user, _today()[0], app, minutes * 60)
            self._usage_dirty = True
            self._save_usage(force=True)
            self._changed(user)
            return None

        def reset_usage():
            user = args[0]
            _lookup_user(user)
            self._require_manage(sender, user)
            self.ledger.reset(user, _today()[0])
            self._usage_dirty = True
            self._save_usage(force=True)
            self._changed(user)
            return None

        def get_usage():
            user, days = args
            user = _lookup_user(user).pw_name
            self._require_self_or_manage(sender, user)
            return self._json(self._usage_of(user, days))

        return {
            'GetStatus': get_status,
            'IsAppAllowed': app_allowed,
            'ReportActivity': report_activity,
            'GetYoutubeAllowList': get_youtube_allow_list,
            'GetTouchscreen': get_touchscreen,
            'SetTouchscreen': set_touchscreen,
            'GetAuthState': get_auth_state,
            'Unlock': unlock,
            'Lock': lock,
            'SetPin': set_pin,
            'ResetPin': reset_pin,
            'GetUserStatus': get_user_status,
            'ListPolicies': list_policies,
            'GetPolicy': get_policy,
            'SetPolicy': set_policy,
            'RemovePolicy': remove_policy,
            'GrantExtraTime': grant_extra_time,
            'GrantAppExtraTime': grant_app_extra_time,
            'ResetUsage': reset_usage,
            'GetUsage': get_usage,
        }

    def _on_method_call(self, connection, sender, path, iface, method, params, invocation):
        handler = self._handlers(sender, params.unpack()).get(method)
        if handler is None:
            invocation.return_dbus_error('org.freedesktop.DBus.Error.UnknownMethod',
                                         f'unknown method {method}')
            return
        self._reply(invocation, handler)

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
        self.activity.close()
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
              f'{"" if self.args.enforce else " (not enforcing)"}'
              f'{" (no auth)" if self.args.no_auth else ""}', flush=True)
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
                        help='count time and report, but never end sessions or stop apps')
    parser.add_argument('--no-auth', action='store_true',
                        help='let every caller manage, ignoring the PIN (development only)')
    args = parser.parse_args(argv)
    if args.tick < 1:
        parser.error('--tick must be at least 1')
    if args.no_auth and not args.session:
        parser.error('--no-auth is only allowed together with --session')
    return args


def main(argv=None):
    args = parse_args(argv)
    sys.stdout.reconfigure(line_buffering=True)
    Daemon(args).run()


if __name__ == '__main__':
    main()
