# Kancil Service

Kancil is the BlankOn desktop for children, built on the
[Praya GNOME Shell extension](https://github.com/BlankOn/praya-gnome-shell-extension).
It has two modes:

- **preschool**: a very simple, tablet-like interface with a few big apps.
- **school**: a normal desktop, with parental limits.

This repository is the **system service** behind it. `kancild` runs as root
on the system D-Bus and enforces each child's policy. The desktop extension is
only a client that shows the status; turning it off does not lift any limit.

## What it does

For every managed child account:

- **Mode**: `preschool` or `school`, read by the desktop to pick its interface.
- **Apps**: an allow-list (only these apps run, required for preschool) or a
  block-list (everything but these). Forbidden apps are stopped by killing
  their systemd unit (`app-*.scope`, `app-*.service`, D-Bus activated
  `app-dbus-*.slice`), however they were launched. System helpers (desktop
  files installed system-wide with `NoDisplay`/`Hidden`, or in
  `/etc/xdg/autostart`) are spared by an allow-list.
- **Screen time**: a daily limit in minutes. Time counts while one of the
  child's sessions is active and unlocked (from systemd-logind). Parents can
  grant extra minutes for today.
- **Allowed hours**: e.g. `07:00-19:00`, or past midnight like `20:00-02:00`.
- **When time is up** or outside allowed hours: the child's sessions are
  locked (and locked again if unlocked), or ended (`on_time_up: logout`).
- **Signals** for the desktop: warnings at 10, 5 and 1 minute left, time up,
  app blocked, policy changed.

Users without a policy are not affected. The root account cannot be managed.

State lives in `/var/lib/kancil` (`policies.json`, `usage.json`, mode 0600).

## Managing children

Parent actions need the `id.blankonlinux.kancil.manage` polkit action
(an administrator password, remembered briefly):

```sh
kancilctl set ani --mode preschool --allow tuxpaint --allow org.gnome.Calculator --limit 60
kancilctl set budi --mode school --block steam --limit 120 --hours 07:00-20:00
kancilctl status ani
kancilctl extra ani 15
kancilctl list
kancilctl remove ani
```

A child can check their own status with `kancilctl status`.

See [DBUS.md](DBUS.md) for the D-Bus API.

## Development

```sh
make test       # unit tests (no D-Bus, no root)
make run-dev    # daemon on your session bus: no root, no polkit, no enforcement
python3 -m kancil.ctl --session status
make deb        # build the Debian package
```

The development daemon counts your own session's time so you can watch the
numbers move, but never locks sessions or stops apps. Pass `--tick 1` to
`python3 -m kancil.daemon` for faster updates.

## Known limits

- Programs started from inside an allowed app (for example from a terminal)
  run in that app's unit and are not checked separately. Keep terminals off
  the allow-list for young children.
- The desktop should still lock down the child's GNOME settings (dconf
  locks) so the interface cannot be rearranged; that is not done here yet.

## License

MIT.
