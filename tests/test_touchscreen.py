import os
import tempfile
import unittest

from kancil.touchscreen import RULE, Touchscreen


class TouchscreenTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.rule = os.path.join(self.dir.name, 'rules.d', '90-kancil-touchscreen.rules')
        os.makedirs(os.path.dirname(self.rule))
        self.udev = os.path.join(self.dir.name, 'udev')
        os.makedirs(self.udev)
        self.calls = []
        self.ts = Touchscreen(self.rule, self.udev, run=self.calls.append)

    def tearDown(self):
        self.dir.cleanup()

    def write_udev(self, name, lines):
        with open(os.path.join(self.udev, name), 'w') as f:
            f.write('\n'.join(lines) + '\n')

    def test_present(self):
        self.assertFalse(self.ts.present())
        self.write_udev('c13:65', ['E:ID_INPUT=1', 'E:ID_INPUT_TOUCHPAD=1'])
        self.write_udev('b8:0', ['E:ID_INPUT_TOUCHSCREEN=1'])  # not an input node
        self.assertFalse(self.ts.present())
        self.write_udev('c13:66', ['E:ID_INPUT=1', 'E:ID_INPUT_TOUCHSCREEN=1'])
        self.assertTrue(self.ts.present())
        self.assertFalse(Touchscreen(self.rule, '/nonexistent/kancil').present())

    def test_switch_off_and_on(self):
        self.assertEqual(self.ts.state(), {'present': False, 'enabled': True})
        self.ts.set_enabled(False)
        self.assertFalse(self.ts.enabled())
        with open(self.rule) as f:
            self.assertEqual(f.read(), RULE)
        self.assertEqual(oct(os.stat(self.rule).st_mode & 0o777), '0o644')
        self.assertIn('LIBINPUT_IGNORE_DEVICE', RULE)
        self.assertEqual([c[:3] for c in self.calls], [
            ['udevadm', 'control', '--reload'],
            ['udevadm', 'trigger', '--action=remove'],
            ['udevadm', 'settle', '--timeout=5'],
            ['udevadm', 'trigger', '--action=add'],
        ])
        self.calls.clear()
        self.ts.set_enabled(False)  # already off: nothing to do
        self.assertEqual(self.calls, [])
        self.ts.set_enabled(True)
        self.assertTrue(self.ts.enabled())
        self.assertFalse(os.path.exists(self.rule))
        self.assertEqual(len(self.calls), 4)

    def test_replug_failure_keeps_the_setting(self):
        def fail(argv):
            raise OSError('no udevadm')
        ts = Touchscreen(self.rule, self.udev, run=fail)
        ts.set_enabled(False)
        self.assertFalse(ts.enabled())


if __name__ == '__main__':
    unittest.main()
