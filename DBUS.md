# Kancil D-Bus API

- Bus: **system**
- Name: `id.blankonlinux.Kancil`
- Object: `/id/blankonlinux/Kancil`
- Interface: `id.blankonlinux.Kancil1`

Policies, statuses and reports are passed as JSON strings, which keeps the
API easy to use from GJS (the extension) and Python (the Control Center).

## For the child's desktop (the calling user)

| Method | Returns | Notes |
|---|---|---|
| `GetStatus()` | `s` status JSON | Status of the calling user. |
| `IsAppAllowed(s app_id)` | `b` | False when the policy forbids it or its time is up today. |
| `ReportActivity(s app_id, b idle)` | | The app in front (`""` for none) and whether the user is idle. Send on every change and at least every 30 s; reports older than 90 s are ignored. |
| `GetYoutubeAllowList()` | `s` list JSON | The YouTube channels, videos and playlists the calling user may watch (the enabled entries of `youtube`, see below, without the `enabled` flag), or `null` when not managed. For a video app for children. |

Status JSON for a managed user:

```json
{
  "user": "ani",
  "managed": true,
  "mode": "preschool",
  "allowed_apps": ["tuxpaint.desktop"],
  "blocked_apps": [],
  "allowed_hours": {"start": "07:00", "end": "19:00"},
  "within_allowed_hours": true,
  "daily_limit_seconds": 3600,
  "used_seconds": 1200,
  "extra_seconds": 0,
  "remaining_seconds": 2400,
  "on_time_up": "rest",
  "show_time_left": true,
  "app_names": {"drawy.desktop": "Menggambar"},
  "apps": {
    "tuxpaint.desktop": {"limit_seconds": 1800, "used_seconds": 600,
                         "extra_seconds": 0, "remaining_seconds": 1200}
  },
  "apps_time_up": [],
  "app_usage_today": {"tuxpaint.desktop": 600},
  "can_use": true
}
```

`remaining_seconds` and `daily_limit_seconds` are `null` without a daily
limit. For a user without a policy: `{"user": "...", "managed": false,
"mode": null, "can_use": true}`.

## Parent PIN

| Method | Notes |
|---|---|
| `GetAuthState() → s` | `{"pin_set": b, "unlocked": b, "wait_seconds": n}` for the caller. |
| `Unlock(s pin) → b` | Unlocks this connection for 10 minutes. False on a wrong PIN; error `TooManyAttempts` while backing off. Always true when no PIN is set. |
| `Lock()` | Drop this connection's unlock. |
| `SetPin(s pin)` | Set or change the PIN (4 to 64 characters). Without a PIN anyone may set it; after that the caller must be unlocked. |
| `ResetPin()` | Remove the PIN. Root only (`sudo kancilctl reset-pin`). |

## For parents

These need the caller to be unlocked with the PIN (or root). A user may
always read their own status, policy and usage, and while no PIN is set may
also change their own policy.

| Method | Notes |
|---|---|
| `GetUserStatus(s user) → s` | Status JSON of `user`. |
| `ListPolicies() → s` | `{"user": policy, ...}` (only the caller's own without PIN). |
| `GetPolicy(s user) → s` | Policy JSON, or `null` when not managed. |
| `SetPolicy(s user, s policy_json)` | Create or replace. Applied immediately. |
| `RemovePolicy(s user)` | Stop managing `user`. |
| `GetTouchscreen() → s` | `{"present": b, "enabled": b}` for the whole computer. Anyone may read it. |
| `SetTouchscreen(b enabled)` | Switch the computer's touchscreen on or off, for every account (a udev rule in `/etc/udev/rules.d/90-kancil-touchscreen.rules`; touchscreens are replugged so it applies at once). Needs the PIN (or root). |
| `GrantExtraTime(s user, u minutes)` | Extra minutes for today (1..1440). |
| `GrantAppExtraTime(s user, s app_id, u minutes)` | Extra minutes of one app for today. |
| `ResetUsage(s user)` | Reset today's used and extra time. |
| `GetUsage(s user, u days) → s` | Report for today and the `days - 1` days before (1..90). |

Policy JSON:

```json
{
  "mode": "school",
  "allowed_apps": null,
  "blocked_apps": ["steam.desktop"],
  "daily_limit_minutes": 120,
  "allowed_hours": {"start": "07:00", "end": "20:00"},
  "app_limits": {"org.kde.krita.desktop": 30},
  "on_time_up": "rest",
  "saved_modes": {
    "preschool": {"allowed_apps": ["tuxpaint.desktop"], "daily_limit_minutes": 45}
  },
  "youtube": [
    {"kind": "channel", "id": "@SesameStreet", "title": "Sesame Street"},
    {"kind": "video", "id": "dQw4w9WgXcQ", "title": ""}
  ],
  "show_time_left": true
}
```

- `mode`: `preschool` or `school`. Preschool requires `allowed_apps`.
- `allowed_apps`: list of desktop ids, or `null` for no allow-list. The
  order of the preschool home is the child's, kept by the desktop.
- `blocked_apps`: always blocked, even if also allowed.
- `daily_limit_minutes`: `0`..`1440`, or `null` for no limit.
- `allowed_hours`: `{"start": "HH:MM", "end": "HH:MM"}` or `null`.
- `app_limits`: daily minutes per app; app time also counts overall.
- `on_time_up`: `rest` (default; older `lock` means the same) or `logout`.
- `saved_modes`: the settings above (all but `mode`) of the mode not in use,
  so switching to school and back to preschool brings the preschool apps and
  limits back. Not enforced. `kancilctl set --mode` switches this way.
- `app_names`: names a parent gave apps for the child (`{"drawy.desktop":
  "Menggambar"}`, at most 60 characters; an empty name means the app's own),
  shown on the child's home. Shared by both modes. Also in the status.
- `show_time_left`: whether the desktop shows the time left on the top bar
  (default `true`), shared by both modes.
- `youtube`: the YouTube allow-list ("Nonton" in the Control Center), shared
  by both modes, at most 500 entries. `kind` is `channel` (id `UC…` or a
  handle `@name`), `video` (11-character id) or `playlist`; `title` is for
  people and may be empty; `enabled` (default `true`) switches an entry off
  without removing it. A policy without the key gets a default list of
  children's channels; `[]` means nothing may be watched. kancild only keeps
  the list: the video app reads it with `GetYoutubeAllowList()` and re-reads
  it on `PolicyChanged` for its user.

Usage JSON (`GetUsage`), in local time; app `""` is time that could not be
attributed to an app:

```json
{
  "total": 5400,
  "apps": {"tuxpaint.desktop": 3600, "": 1800},
  "days": {"2026-12-12": {"total": 5400, "apps": {"tuxpaint.desktop": 3600, "": 1800}}},
  "hours": [0, 0, 0, 0, 0, 0, 0, 0, 1800, 3600, 0, "… 24 values"],
  "days_requested": 7
}
```

Errors (`id.blankonlinux.Kancil1.Error.*`): `PinRequired`, `TooManyAttempts`,
`InvalidPin`, `NotAuthorized`, `NoSuchUser`, `InvalidUser`, `InvalidPolicy`,
`InvalidArgs`, `Failed`.

## Signals

Broadcast to everyone; filter on the `user` argument.

| Signal | When |
|---|---|
| `PolicyChanged(s user)` | Policy, extra time or usage changed. Re-read the status. |
| `AuthChanged()` | The PIN was set, changed or reset. |
| `TimeWarning(s user, u seconds_left)` | Once each at 10, 5 and 1 minute left today. |
| `TimeUp(s user)` | Time is used up or outside allowed hours. |
| `AppTimeWarning(s user, s app_id, u seconds_left)` | Same, for one app. |
| `AppTimeUp(s user, s app_id)` | One app's time for today is used up. |
| `AppBlocked(s user, s app_id)` | An app was stopped (forbidden, or its time is up). |

## Examples

```sh
gdbus call --system --dest id.blankonlinux.Kancil --object-path /id/blankonlinux/Kancil \
  --method id.blankonlinux.Kancil1.GetStatus

gdbus monitor --system --dest id.blankonlinux.Kancil
```
