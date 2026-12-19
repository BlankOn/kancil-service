import os
import tempfile
import unittest

from kancil.apps import is_parent_app, is_system_helper, read_desktop_entry, units_to_stop
from kancil.policy import validate_policy
from kancil.storage import load_json, save_json
from kancil.units import list_app_units, parse_app_unit, unescape


class ParseAppUnitTest(unittest.TestCase):
    def test_real_world_names(self):
        cases = {
            'app-gnome-firefox-12345.scope': 'firefox',
            'app-com.anthropic.Claude-20929.scope': 'com.anthropic.Claude',
            'app-gnome-com.anthropic.Claude-20929.scope': 'com.anthropic.Claude',
            'app-flatpak-us.zoom.Zoom-4242.scope': 'us.zoom.Zoom',
            'app-gnome-bytedance\\x2dlark-77.scope': 'bytedance-lark',
            'app-gnome-org.gnome.Evolution\\x2dalarm\\x2dnotify-9.scope':
                'org.gnome.Evolution-alarm-notify',
            'app-gnome-tuxpaint@0a1b2c.service': 'tuxpaint',
            'app-tuxpaint.service': 'tuxpaint',
            'app-dbus\\x2d:1.1\\x2dorg.gnome.Nautilus.slice': 'org.gnome.Nautilus',
        }
        for name, expected in cases.items():
            with self.subTest(name=name):
                self.assertEqual(parse_app_unit(name), expected)

    def test_non_app_units_are_ignored(self):
        for name in ['app-gnome\\x2dsession\\x2dmanager.slice', 'app.slice',
                     'session.slice', 'app-a-b-c-d.scope', 'app-gnome-x-y-z.service',
                     'app-.scope', 'cgroup.procs', 'app-dbus\\x2d:1.1.slice']:
            with self.subTest(name=name):
                self.assertIsNone(parse_app_unit(name))

    def test_unescape(self):
        self.assertEqual(unescape('a\\x2db\\x2fc'), 'a-b/c')


class ListAppUnitsTest(unittest.TestCase):
    def test_lists_app_directories_only(self):
        with tempfile.TemporaryDirectory() as root:
            base = os.path.join(root, 'user.slice', 'user-1001.slice',
                                'user@1001.service', 'app.slice')
            os.makedirs(os.path.join(base, 'app-gnome-firefox-1.scope'))
            os.makedirs(os.path.join(base, 'app-gnome\\x2dsession\\x2dmanager.slice'))
            open(os.path.join(base, 'cgroup.procs'), 'w').close()

            units = list_app_units(root, 1001)
            self.assertEqual([(u[0], u[1]) for u in units],
                             [('app-gnome-firefox-1.scope', 'firefox')])
            self.assertEqual(list_app_units(root, 1002), [])


class UnitsToStopTest(unittest.TestCase):
    def setUp(self):
        self.units = [
            ('app-gnome-firefox-1.scope', 'firefox', '/x'),
            ('app-gnome-tuxpaint-2.scope', 'tuxpaint', '/y'),
            ('app-gnome-helper-3.scope', 'org.gnome.Helper', '/z'),
        ]

    def helper(self, app_id):
        return app_id == 'org.gnome.Helper'

    def test_no_policy(self):
        self.assertEqual(units_to_stop(None, self.units, self.helper), [])

    def test_allow_list_spares_system_helpers(self):
        policy = validate_policy({'mode': 'preschool', 'allowed_apps': ['tuxpaint']})
        stop = units_to_stop(policy, self.units, self.helper)
        self.assertEqual([u[1] for u in stop], ['firefox'])

    def test_blocked_helper_is_still_stopped(self):
        policy = validate_policy({'mode': 'preschool', 'allowed_apps': ['tuxpaint'],
                                  'blocked_apps': ['org.gnome.Helper']})
        stop = units_to_stop(policy, self.units, self.helper)
        self.assertEqual([u[1] for u in stop], ['firefox', 'org.gnome.Helper'])

    def test_parents_tools_are_never_stopped(self):
        units = self.units + [
            ('app-gnome-cc-4.scope', 'id.blankonlinux.KancilControlCenter', '/c'),
            ('app-gnome-warsi-5.scope', 'id.blankonlinux.warsi', '/w'),
        ]
        policy = validate_policy({'mode': 'preschool', 'allowed_apps': ['tuxpaint'],
                                  'blocked_apps': ['id.blankonlinux.warsi']})
        stop = units_to_stop(policy, units, self.helper)
        self.assertEqual([u[1] for u in stop], ['firefox'])

    def test_is_parent_app(self):
        self.assertTrue(is_parent_app('id.blankonlinux.warsi.desktop'))
        self.assertTrue(is_parent_app('id.blankonlinux.KancilControlCenter'))
        self.assertTrue(is_parent_app('org.gnome.Settings.desktop'))
        self.assertFalse(is_parent_app('tuxpaint.desktop'))
        self.assertFalse(is_parent_app(''))

    def test_block_list(self):
        policy = validate_policy({'mode': 'school', 'blocked_apps': ['firefox']})
        stop = units_to_stop(policy, self.units, self.helper)
        self.assertEqual([u[1] for u in stop], ['firefox'])


class SystemHelperTest(unittest.TestCase):
    def test_desktop_entries(self):
        with tempfile.TemporaryDirectory() as apps, tempfile.TemporaryDirectory() as autostart:
            with open(os.path.join(apps, 'hidden.desktop'), 'w') as f:
                f.write('[Desktop Entry]\nName=H\nNoDisplay=true\n[Desktop Action x]\nNoDisplay=false\n')
            with open(os.path.join(apps, 'visible.desktop'), 'w') as f:
                f.write('[Desktop Entry]\nName=V\nName[id]=W\n')
            open(os.path.join(autostart, 'daemon.desktop'), 'w').close()

            self.assertTrue(is_system_helper('hidden', (apps,), (autostart,)))
            self.assertFalse(is_system_helper('visible.desktop', (apps,), (autostart,)))
            self.assertTrue(is_system_helper('daemon', (apps,), (autostart,)))
            self.assertFalse(is_system_helper('unknown', (apps,), (autostart,)))
            self.assertEqual(read_desktop_entry(os.path.join(apps, 'visible.desktop')),
                             {'Name': 'V'})


class StorageTest(unittest.TestCase):
    def test_atomic_save_and_load(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, 'sub', 'state.json')
            self.assertEqual(load_json(path, {'x': 1}), {'x': 1})
            save_json(path, {'a': [1, 2]})
            self.assertEqual(load_json(path, None), {'a': [1, 2]})
            self.assertEqual(os.stat(path).st_mode & 0o777, 0o600)
            self.assertEqual(os.listdir(os.path.dirname(path)), ['state.json'])

            with open(path, 'w') as f:
                f.write('{broken')
            self.assertEqual(load_json(path, {}), {})


if __name__ == '__main__':
    unittest.main()
