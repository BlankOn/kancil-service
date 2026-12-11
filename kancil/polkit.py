"""Asynchronous polkit authorization checks for D-Bus callers."""

from gi.repository import Gio, GLib

AUTHORITY = 'org.freedesktop.PolicyKit1'
AUTHORITY_PATH = '/org/freedesktop/PolicyKit1/Authority'
AUTHORITY_IFACE = 'org.freedesktop.PolicyKit1.Authority'
ALLOW_USER_INTERACTION = 1
# Leave the parent plenty of time to type their password.
TIMEOUT_MS = 5 * 60 * 1000


def check_authorization(sender, action_id, callback, interactive=True):
    """Ask polkit whether the D-Bus @sender may perform @action_id.

    @callback(authorized: bool, error: str|None) is called from the main
    loop. The check is async because an interactive check waits for the
    parent to authenticate in the child's session.
    """
    bus = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
    subject = ('system-bus-name', {'name': GLib.Variant('s', sender)})
    params = GLib.Variant('((sa{sv})sa{ss}us)', (
        subject, action_id, {},
        ALLOW_USER_INTERACTION if interactive else 0, ''))

    def done(conn, result):
        try:
            reply = conn.call_finish(result)
            is_authorized, _is_challenge, _details = reply.unpack()[0]
            callback(bool(is_authorized), None)
        except GLib.Error as e:
            callback(False, e.message)

    bus.call(AUTHORITY, AUTHORITY_PATH, AUTHORITY_IFACE, 'CheckAuthorization',
             params, GLib.VariantType('((bba{ss}))'),
             Gio.DBusCallFlags.NONE, TIMEOUT_MS, None, done)
