# Kancil D-Bus API

- Bus: **system**
- Name: `id.blankonlinux.Kancil`
- Object: `/id/blankonlinux/Kancil`
- Interface: `id.blankonlinux.Kancil1`

Policies and statuses are passed as JSON strings, which keeps the API easy to
use from the GNOME Shell extension (GJS).

## For the child's desktop

| Method | Returns | Notes |
|---|---|---|
| `GetStatus()` | `s` status JSON | Status of the calling user. |
| `IsAppAllowed(s app_id)` | `b` | For the calling user. `app_id` with or without `.desktop`. |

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
  "on_time_up": "lock",
  "can_use": true
}
```

`remaining_seconds` and `daily_limit_seconds` are `null` without a daily limit.
For a user without a policy: `{"user": "...", "managed": false, "mode": null, "can_use": true}`.

## For parents

These need the polkit action `id.blankonlinux.kancil.manage` (administrator
authentication). A user may always read their *own* policy and status.

| Method | Notes |
|---|---|
| `GetUserStatus(s user) → s` | Status JSON of `user`. |
| `ListPolicies() → s` | `{"user": policy, ...}` |
| `GetPolicy(s user) → s` | Policy JSON, or `null` when not managed. |
| `SetPolicy(s user, s policy_json)` | Create or replace. Applied immediately. |
| `RemovePolicy(s user)` | Stop managing `user`. |
| `GrantExtraTime(s user, u minutes)` | Extra minutes for today (1..1440). |
| `ResetUsage(s user)` | Reset today's used time and extra time. |

Policy JSON:

```json
{
  "mode": "school",
  "allowed_apps": null,
  "blocked_apps": ["steam.desktop"],
  "daily_limit_minutes": 120,
  "allowed_hours": {"start": "07:00", "end": "20:00"},
  "on_time_up": "lock"
}
```

- `mode`: `preschool` or `school`. Preschool requires `allowed_apps`.
- `allowed_apps`: list of desktop ids, or `null` for no allow-list.
- `blocked_apps`: always blocked, even if also allowed.
- `daily_limit_minutes`: `0`..`1440`, or `null` for no limit.
- `allowed_hours`: `{"start": "HH:MM", "end": "HH:MM"}` or `null`.
- `on_time_up`: `lock` (default) or `logout`.

Errors (`id.blankonlinux.Kancil1.Error.*`): `NotAuthorized`, `NoSuchUser`,
`InvalidUser`, `InvalidPolicy`, `InvalidArgs`, `Failed`.

## Signals

Broadcast to everyone; filter on the `user` argument.

| Signal | When |
|---|---|
| `PolicyChanged(s user)` | Policy, extra time or usage changed. Re-read the status. |
| `TimeWarning(s user, u seconds_left)` | Once each at 10, 5 and 1 minute left. |
| `TimeUp(s user)` | Time is used up or outside allowed hours. |
| `AppBlocked(s user, s app_id)` | A forbidden app was stopped. |

## Examples

```sh
gdbus call --system --dest id.blankonlinux.Kancil --object-path /id/blankonlinux/Kancil \
  --method id.blankonlinux.Kancil1.GetStatus

gdbus monitor --system --dest id.blankonlinux.Kancil
```
