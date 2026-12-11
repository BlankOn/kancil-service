"""systemd-logind access: who is logged in, and locking or ending sessions."""

from gi.repository import Gio, GLib

LOGIND = 'org.freedesktop.login1'
MANAGER_PATH = '/org/freedesktop/login1'
MANAGER_IFACE = 'org.freedesktop.login1.Manager'
SESSION_IFACE = 'org.freedesktop.login1.Session'
TIMEOUT_MS = 5000


class Logind:
    def __init__(self, connection=None):
        # logind lives on the system bus even when the daemon itself is run
        # on the session bus for development.
        self._bus = connection or Gio.bus_get_sync(Gio.BusType.SYSTEM, None)

    def _call(self, path, iface, method, params=None, reply=None):
        return self._bus.call_sync(
            LOGIND, path, iface, method, params,
            GLib.VariantType(reply) if reply else None,
            Gio.DBusCallFlags.NONE, TIMEOUT_MS, None)

    def sessions_by_uid(self):
        """Return {uid: [session dict]} for local user sessions."""
        result = {}
        try:
            reply = self._call(MANAGER_PATH, MANAGER_IFACE, 'ListSessions',
                               reply='(a(susso))')
        except GLib.Error as e:
            print(f'kancil: cannot list logind sessions: {e.message}')
            return result

        for session_id, uid, user, _seat, path in reply.unpack()[0]:
            try:
                props = self._call(path, 'org.freedesktop.DBus.Properties', 'GetAll',
                                   GLib.Variant('(s)', (SESSION_IFACE,)),
                                   '(a{sv})').unpack()[0]
            except GLib.Error:
                continue  # The session went away meanwhile.
            if props.get('Class') != 'user':
                continue
            result.setdefault(uid, []).append({
                'id': session_id,
                'user': user,
                'path': path,
                'active': bool(props.get('Active')),
                'locked': bool(props.get('LockedHint')),
                'type': props.get('Type', ''),
                'remote': bool(props.get('Remote')),
            })
        return result

    def lock(self, session):
        self._session_call(session, 'Lock')

    def terminate(self, session):
        self._session_call(session, 'Terminate')

    def _session_call(self, session, method):
        try:
            self._call(session['path'], SESSION_IFACE, method)
        except GLib.Error as e:
            print(f'kancil: {method} on session {session["id"]} failed: {e.message}')
