"""Turn the computer's touchscreen off and on, for every account.

Small children tap everything; a parent may want only the mouse and keyboard
to work. The touchscreen is a device of the whole computer, so this is not
per child: it is a udev rule telling libinput (which GNOME uses) to ignore
touchscreens. The rule file is the setting, so it lasts across reboots.

After writing or removing the rule, the touchscreens are "replugged" (a
remove and an add event), so GNOME picks the change up at once.

No gi imports, so it can be unit tested with plain Python.
"""

import os
import subprocess

RULE_PATH = '/etc/udev/rules.d/90-kancil-touchscreen.rules'
UDEV_DATA_DIR = '/run/udev/data'

RULE = (
    '# Written by kancild (Kancil Control Center, "Touchscreen" switch).\n'
    '# Remove this file, or switch the touchscreen on there, to use it again.\n'
    'ACTION=="add|change", SUBSYSTEM=="input", ENV{ID_INPUT_TOUCHSCREEN}=="1", '
    'ENV{LIBINPUT_IGNORE_DEVICE}="1"\n'
)


class TouchscreenError(Exception):
    """The touchscreen could not be switched."""


def _run(argv):
    subprocess.run(argv, check=True, capture_output=True, timeout=30)


class Touchscreen:
    def __init__(self, rule_path=RULE_PATH, udev_data_dir=UDEV_DATA_DIR, run=_run):
        self.rule_path = rule_path
        self.udev_data_dir = udev_data_dir
        self._run = run

    def present(self):
        """Whether the computer has a touchscreen (udev tags it, also while
        it is switched off)."""
        try:
            names = os.listdir(self.udev_data_dir)
        except OSError:
            return False
        for name in names:
            if not name.startswith('c13:'):  # input device nodes
                continue
            try:
                with open(os.path.join(self.udev_data_dir, name), encoding='utf-8',
                          errors='replace') as f:
                    if any(line.strip() == 'E:ID_INPUT_TOUCHSCREEN=1' for line in f):
                        return True
            except OSError:
                continue
        return False

    def enabled(self):
        return not os.path.exists(self.rule_path)

    def state(self):
        return {'present': self.present(), 'enabled': self.enabled()}

    def set_enabled(self, enabled):
        if enabled == self.enabled():
            return
        try:
            if enabled:
                os.unlink(self.rule_path)
            else:
                tmp = self.rule_path + '.tmp'
                with open(tmp, 'w', encoding='utf-8') as f:
                    f.write(RULE)
                os.chmod(tmp, 0o644)
                os.replace(tmp, self.rule_path)
        except OSError as e:
            raise TouchscreenError(f'cannot write {self.rule_path}: {e.strerror}') from None
        self._replug()

    def _replug(self):
        """Let udev and GNOME see the change now, without a reboot."""
        match = ['--subsystem-match=input', '--property-match=ID_INPUT_TOUCHSCREEN=1']
        try:
            self._run(['udevadm', 'control', '--reload'])
            self._run(['udevadm', 'trigger', '--action=remove', *match])
            self._run(['udevadm', 'settle', '--timeout=5'])
            self._run(['udevadm', 'trigger', '--action=add', *match])
        except (OSError, subprocess.SubprocessError) as e:
            # The rule is written; it applies at the next restart at the latest.
            print(f'kancil: could not replug the touchscreen: {e}')
