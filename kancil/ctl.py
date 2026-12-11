"""kancilctl: manage Kancil parental controls from a terminal.

Examples:
    kancilctl status                       # your own status
    kancilctl status ani                   # a child's status (parent)
    kancilctl set ani --mode preschool --allow tuxpaint --allow org.gnome.Calculator
    kancilctl set ani --limit 90 --hours 07:00-19:00
    kancilctl extra ani 15
    kancilctl list

Parent commands ask for an administrator password through polkit.
"""

import argparse
import json
import re
import sys

import gi
gi.require_version('Gio', '2.0')
from gi.repository import Gio, GLib

from . import BUS_NAME, INTERFACE, OBJECT_PATH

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
            Gio.DBusCallFlags.ALLOW_INTERACTIVE_AUTHORIZATION,
            5 * 60 * 1000, None)
        return result.unpack() if reply else None


def _print_json(text):
    print(json.dumps(json.loads(text), indent=2, sort_keys=True))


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
    p.add_argument('--limit', type=_parse_limit, default=_UNSET, metavar='MINUTES', help='daily screen time, or "none"')
    p.add_argument('--hours', type=_parse_hours, default=_UNSET, metavar='HH:MM-HH:MM', help='allowed hours, or "none"')
    p.add_argument('--on-time-up', choices=('lock', 'logout'))
    p.add_argument('--json', metavar='FILE', help='replace the whole policy with this JSON file ("-" for stdin)')

    p = sub.add_parser('remove', help='stop managing a user')
    p.add_argument('user')

    p = sub.add_parser('extra', help='give extra minutes for today')
    p.add_argument('user')
    p.add_argument('minutes', type=int)

    p = sub.add_parser('reset', help="reset today's used time")
    p.add_argument('user')

    p = sub.add_parser('allowed', help='check whether you may run an app')
    p.add_argument('app')
    return parser


def run(args):
    client = Client(args.session)
    cmd = args.command

    if cmd == 'status':
        if args.user:
            _print_json(client.call('GetUserStatus', '(s)', (args.user,), '(s)')[0])
        else:
            _print_json(client.call('GetStatus', reply='(s)')[0])
    elif cmd == 'list':
        _print_json(client.call('ListPolicies', reply='(s)')[0])
    elif cmd == 'get':
        _print_json(client.call('GetPolicy', '(s)', (args.user,), '(s)')[0])
    elif cmd == 'set':
        if args.json:
            text = sys.stdin.read() if args.json == '-' else open(args.json).read()
            policy = json.loads(text)
        else:
            current = json.loads(client.call('GetPolicy', '(s)', (args.user,), '(s)')[0])
            policy = current or {'mode': 'school'}
            if args.mode:
                policy['mode'] = args.mode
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
            if args.on_time_up:
                policy['on_time_up'] = args.on_time_up
        client.call('SetPolicy', '(ss)', (args.user, json.dumps(policy)))
        _print_json(client.call('GetPolicy', '(s)', (args.user,), '(s)')[0])
    elif cmd == 'remove':
        client.call('RemovePolicy', '(s)', (args.user,))
    elif cmd == 'extra':
        client.call('GrantExtraTime', '(su)', (args.user, args.minutes))
    elif cmd == 'reset':
        client.call('ResetUsage', '(s)', (args.user,))
    elif cmd == 'allowed':
        allowed = client.call('IsAppAllowed', '(s)', (args.app,), '(b)')[0]
        print('allowed' if allowed else 'not allowed')
        return 0 if allowed else 1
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
