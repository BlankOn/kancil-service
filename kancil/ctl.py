"""kancilctl: manage Kancil parental controls from a terminal.

Examples:
    kancilctl status                       # your own status
    kancilctl status ani                   # a child's status
    kancilctl set ani --mode preschool --allow tuxpaint --allow org.gnome.Calculator
    kancilctl set ani --limit 90 --hours 07:00-19:00 --app-limit tuxpaint=30
    kancilctl extra ani 15                 # 15 more minutes today
    kancilctl extra ani 10 --app tuxpaint  # 10 more minutes of Tux Paint
    kancilctl usage ani --days 7
    kancilctl pin set                      # set or change the parent PIN
    sudo kancilctl reset-pin               # forgot the PIN

Commands that change settings ask for the parent PIN once one is set. Most
parents use the Kancil Control Center instead.
"""

import argparse
import getpass
import json
import re
import sys

import gi
gi.require_version('Gio', '2.0')
from gi.repository import Gio, GLib

from . import BUS_NAME, INTERFACE, OBJECT_PATH
from .policy import switch_mode

# Default for options where "none" is a real value, to tell "not given" apart.
_UNSET = object()


class Client:
    def __init__(self, session=False):
        self.bus = Gio.bus_get_sync(Gio.BusType.SESSION if session else Gio.BusType.SYSTEM, None)

    def call(self, method, signature=None, values=(), reply=None):
        result = self.bus.call_sync(
            BUS_NAME, OBJECT_PATH, INTERFACE, method,
            GLib.Variant(signature, values) if signature else None,
            GLib.VariantType(reply) if reply else None,
            Gio.DBusCallFlags.NONE, 30 * 1000, None)
        return result.unpack() if reply else None

    def json(self, method, signature=None, values=()):
        return json.loads(self.call(method, signature, values, '(s)')[0])

    def ensure_unlocked(self):
        """Ask for the parent PIN when one is set and this is not unlocked."""
        state = self.json('GetAuthState')
        if not state['pin_set'] or state['unlocked']:
            return
        for _ in range(3):
            pin = getpass.getpass('Parent PIN: ')
            if self.call('Unlock', '(s)', (pin,), '(b)')[0]:
                return
            print('Wrong PIN.', file=sys.stderr)
        raise SystemExit(1)


def _print_json(value):
    print(json.dumps(value, indent=2, sort_keys=True))


def _parse_hours(value):
    if value in ('', 'none', 'any'):
        return None
    try:
        start, end = value.split('-')
    except ValueError:
        raise argparse.ArgumentTypeError('use HH:MM-HH:MM, or "none"')
    return {'start': start, 'end': end}


def _parse_limit(value):
    if value in ('none', 'unlimited'):
        return None
    try:
        return int(value)
    except ValueError:
        raise argparse.ArgumentTypeError('use a number of minutes, or "none"')


def _parse_app_limit(value):
    try:
        app, minutes = value.rsplit('=', 1)
        return app, (None if minutes in ('none', '') else int(minutes))
    except ValueError:
        raise argparse.ArgumentTypeError('use APP=MINUTES, or APP=none to drop it')


def _format_seconds(seconds):
    minutes = int(seconds) // 60
    return f'{minutes // 60}h {minutes % 60:02d}m' if minutes >= 60 else f'{minutes}m'


def build_parser():
    parser = argparse.ArgumentParser(prog='kancilctl', description='Manage Kancil parental controls')
    parser.add_argument('--session', action='store_true', help='talk to a development daemon on the session bus')
    sub = parser.add_subparsers(dest='command', required=True)

    p = sub.add_parser('status', help='show remaining time and limits')
    p.add_argument('user', nargs='?')

    sub.add_parser('list', help='show every managed user')

    p = sub.add_parser('get', help="show a user's policy")
    p.add_argument('user')

    p = sub.add_parser('set', help="create or change a user's policy")
    p.add_argument('user')
    p.add_argument('--mode', choices=('preschool', 'school'))
    p.add_argument('--allow', action='append', metavar='APP', help='allow only these apps (repeatable)')
    p.add_argument('--allow-all', action='store_true', help='drop the allow-list (school mode)')
    p.add_argument('--block', action='append', metavar='APP', help='block this app (repeatable)')
    p.add_argument('--unblock-all', action='store_true', help='clear the block-list')
    p.add_argument('--limit', type=_parse_limit, default=_UNSET, metavar='MINUTES',
                   help='daily screen time, or "none"')
    p.add_argument('--hours', type=_parse_hours, default=_UNSET, metavar='HH:MM-HH:MM',
                   help='allowed hours, or "none"')
    p.add_argument('--app-limit', type=_parse_app_limit, action='append', metavar='APP=MINUTES',
                   help='daily minutes for one app, or APP=none (repeatable)')
    p.add_argument('--on-time-up', choices=('rest', 'logout'))
    p.add_argument('--json', metavar='FILE', help='replace the whole policy with this JSON file ("-" for stdin)')

    p = sub.add_parser('remove', help='stop managing a user')
    p.add_argument('user')

    p = sub.add_parser('extra', help='give extra minutes for today')
    p.add_argument('user')
    p.add_argument('minutes', type=int)
    p.add_argument('--app', help='only for this app')

    p = sub.add_parser('reset', help="reset today's used time")
    p.add_argument('user')

    p = sub.add_parser('usage', help='screen time per app and per day')
    p.add_argument('user', nargs='?')
    p.add_argument('--days', type=int, default=7)
    p.add_argument('--json', action='store_true', help='print the raw report')

    p = sub.add_parser('allowed', help='check whether you may run an app')
    p.add_argument('app')

    p = sub.add_parser('pin', help='parent PIN')
    pin_sub = p.add_subparsers(dest='pin_command', required=True)
    pin_sub.add_parser('set', help='set or change the parent PIN')
    pin_sub.add_parser('status', help='whether a PIN is set')

    sub.add_parser('reset-pin', help='remove a forgotten parent PIN (needs root: sudo)')
    return parser


def _set_policy(client, args):
    if args.json:
        text = sys.stdin.read() if args.json == '-' else open(args.json).read()
        return json.loads(text)
    policy = client.json('GetPolicy', '(s)', (args.user,)) or {'mode': 'school'}
    if args.mode:
        # Each mode keeps its own apps and limits (see switch_mode).
        policy = switch_mode(policy, args.mode)
    if args.allow_all:
        policy['allowed_apps'] = None
    if args.allow:
        policy['allowed_apps'] = args.allow
    if args.unblock_all:
        policy['blocked_apps'] = []
    if args.block:
        policy['blocked_apps'] = sorted(set(policy.get('blocked_apps') or []) | set(args.block))
    if args.limit is not _UNSET:
        policy['daily_limit_minutes'] = args.limit
    if args.hours is not _UNSET:
        policy['allowed_hours'] = args.hours
    for app, minutes in args.app_limit or []:
        limits = policy.setdefault('app_limits', {})
        key = app if app.endswith('.desktop') else app + '.desktop'
        if minutes is None:
            limits.pop(key, None)
        else:
            limits[key] = minutes
    if args.on_time_up:
        policy['on_time_up'] = args.on_time_up
    return policy


def run(args):
    client = Client(args.session)
    cmd = args.command
    me = GLib.get_user_name()

    if cmd == 'status':
        if args.user and args.user != me:
            client.ensure_unlocked()
            _print_json(client.json('GetUserStatus', '(s)', (args.user,)))
        else:
            _print_json(client.json('GetStatus'))
    elif cmd == 'list':
        client.ensure_unlocked()
        _print_json(client.json('ListPolicies'))
    elif cmd == 'get':
        if args.user != me:
            client.ensure_unlocked()
        _print_json(client.json('GetPolicy', '(s)', (args.user,)))
    elif cmd == 'set':
        client.ensure_unlocked()
        policy = _set_policy(client, args)
        client.call('SetPolicy', '(ss)', (args.user, json.dumps(policy)))
        _print_json(client.json('GetPolicy', '(s)', (args.user,)))
    elif cmd == 'remove':
        client.ensure_unlocked()
        client.call('RemovePolicy', '(s)', (args.user,))
    elif cmd == 'extra':
        client.ensure_unlocked()
        if args.app:
            client.call('GrantAppExtraTime', '(ssu)', (args.user, args.app, args.minutes))
        else:
            client.call('GrantExtraTime', '(su)', (args.user, args.minutes))
    elif cmd == 'reset':
        client.ensure_unlocked()
        client.call('ResetUsage', '(s)', (args.user,))
    elif cmd == 'usage':
        user = args.user or me
        if user != me:
            client.ensure_unlocked()
        report = client.json('GetUsage', '(su)', (user, args.days))
        if args.json:
            _print_json(report)
        else:
            print(f'{user}: {_format_seconds(report["total"])} in the last {args.days} day(s)')
            for app, seconds in sorted(report['apps'].items(), key=lambda kv: -kv[1]):
                print(f'  {_format_seconds(seconds):>8}  {app or "(other)"}')
    elif cmd == 'allowed':
        allowed = client.call('IsAppAllowed', '(s)', (args.app,), '(b)')[0]
        print('allowed' if allowed else 'not allowed')
        return 0 if allowed else 1
    elif cmd == 'pin':
        if args.pin_command == 'status':
            _print_json(client.json('GetAuthState'))
        else:
            client.ensure_unlocked()
            pin = getpass.getpass('New parent PIN: ')
            if getpass.getpass('Repeat it: ') != pin:
                print('The PINs do not match.', file=sys.stderr)
                return 1
            client.call('SetPin', '(s)', (pin,))
            print('Parent PIN set.')
    elif cmd == 'reset-pin':
        client.call('ResetPin')
        print('Parent PIN removed. Set a new one in the Kancil Control Center.')
    return 0


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        return run(args)
    except GLib.Error as e:
        # "GDBus.Error:id.blankonlinux.Kancil1.Error.NoSuchUser: no such user"
        message = re.sub(r'^GDBus\.Error:\S+: ', '', e.message)
        print(f'kancilctl: {message}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
