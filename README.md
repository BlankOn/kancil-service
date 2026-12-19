# Kancil Service

Kancil is the BlankOn desktop for children: the
[Kancil GNOME Shell extension](https://github.com/BlankOn/kancil-gnome-shell-extension)
(package `kancil-gnome-shell-extension`) together with this service.
It has two modes:

- **preschool**: a very simple, tablet-like interface with a few big apps.
- **school**: a normal desktop, with parental limits.

This repository is the **system service** behind it. `kancild` runs as root
on the system D-Bus and enforces each child's policy. The desktop extension
shows the interface and the rest screen; the parents' **Kancil Control
Center** (shipped with the extension) talks to `kancild` from inside the
child's session.

Kancil is a **soft layer** on a computer and an account that belong to the
child. It does not change account types or admin rights: a child who can get
around it with `sudo` has outgrown it.

## What it does

For every managed child account:

- **Mode**: `preschool` or `school`, read by the desktop to pick its interface.
- **Apps**: an allow-list (only these apps run, required for preschool) or a
  block-list (everything but these). Forbidden apps are stopped by killing
  their systemd unit (`app-*.scope`, `app-*.service`, D-Bus activated
  `app-dbus-*.slice`), however they were launched. System helpers (desktop
  files installed system-wide with `NoDisplay`/`Hidden`, or in
  `/etc/xdg/autostart`) are spared by an allow-list.
- **Screen time**, overall and **per app**: a daily limit in minutes, and
  optional daily limits for single apps (`app_limits`). Time counts while one
  of the child's sessions is active, unlocked and not idle. Parents can grant
  extra minutes for today, overall or for one app.
- **Allowed hours**: e.g. `07:00-19:00`, or past midnight like `20:00-02:00`.
- **When time is up** (or outside allowed hours) the desktop shows a rest
  screen (`on_time_up: rest`, the default). When the desktop is not showing
  it (the extension stopped reporting) or with `on_time_up: logout`, the
  session is ended. The GNOME lock screen is not used: the account password
  is the child's. When **one app's** time is up, that app is closed and
  cannot be opened again today, while other apps stay usable.
- **Detailed history**: the desktop reports the app in front and whether the
  child is idle; `kancild` checks the reports against the apps really running
  and records focus intervals in SQLite (kept 90 days). `GetUsage` returns
  totals per app, per day and per hour of the day for the Control Center's
  dashboard. Time that cannot be attributed is recorded as app `""`.
- **Parents' tools**: the Kancil Control Center, Warsi (the BlankOn app
  store, to install more apps) and GNOME Settings (opened from the Control
  Center for Wi-Fi and networks) are never stopped, and time while one of them
  is in front does not count as the child's screen time.
- **Touchscreen switch**: parents can turn the computer's touchscreen off
  (for every account), so only the mouse and keyboard work. It is a udev
  rule (`/etc/udev/rules.d/90-kancil-touchscreen.rules`) telling libinput to
  ignore touchscreens; it lasts across reboots and applies at once.
- **YouTube allow-list**: the channels, videos and playlists a child may
  watch (the Control Center's "Watch" page), starting with a default list of
  children's channels. `kancild` only keeps it: a video app for children
  reads it with `GetYoutubeAllowList()` and shows only what is on it.
- **Signals** for the desktop: warnings at 10, 5 and 1 minute left (overall
  and per app), time up, app blocked, policy changed.

Users without a policy are not affected. The root account cannot be managed.

State lives in `/var/lib/kancil` (`policies.json`, `usage.json`, `auth.json`,
`activity.db`, all root-only).

## Parent PIN

Parents authenticate with a **Kancil parent PIN**, not the account password:

- Until a PIN is set, a user may manage their own account (the Control
  Center's first-run setup), and anyone may set the PIN.
- Once set, changes need an unlock with the PIN (or root). An unlock lasts
  10 minutes for that connection. Wrong PINs make the next attempt wait (2,
  4, 8 … seconds, at most 5 minutes).
- A user can always read their own status, policy and usage.
- Forgotten PIN: `sudo kancilctl reset-pin`, then set a new one.

## Managing from a terminal

```sh
kancilctl set ani --mode preschool --allow tuxpaint --allow org.gnome.Calculator --limit 60
kancilctl set budi --mode school --block steam --limit 120 --hours 07:00-20:00 \
    --app-limit org.kde.krita=30
kancilctl status ani
kancilctl extra ani 15                 # 15 more minutes today
kancilctl extra ani 10 --app tuxpaint  # 10 more minutes of Tux Paint
kancilctl usage ani --days 7
kancilctl pin set
sudo kancilctl reset-pin
```

Commands that change settings ask for the parent PIN once one is set.

See [DBUS.md](DBUS.md) for the D-Bus API.

## Development

```sh
make test       # unit tests (no D-Bus, no root)
make run-dev    # daemon on your session bus: no root, no enforcement
python3 -m kancil.ctl --session status
make deb        # build the Debian package
```

The development daemon counts your own session's time so you can watch the
numbers move, but never ends sessions or stops apps. Pass `--tick 1` to
`python3 -m kancil.daemon` for faster updates, and `--no-auth` to skip the PIN.
The Kancil extension and the Control Center talk to such a daemon when started
with `KANCIL_BUS=session` (the extension's `make run-kancil` does this for you).

## Known limits

- Programs started from inside an allowed app (for example from a terminal)
  run in that app's unit and are not checked separately. Keep terminals off
  the allow-list for young children.
- Per-app time relies on the desktop's reports. When they stop, time still
  counts overall (as app `""`), and time-up ends the session.

## License

MIT.
