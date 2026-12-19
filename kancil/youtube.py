"""The YouTube allow-list of a policy ("Nonton" in the Control Center).

kancild does not play videos or filter the network. It only keeps the list
that a parent chose, so that a video app for children can ask for it over
D-Bus (`GetYoutubeAllowList`) and show only what is on it.

Each entry is an object:

    {"kind": "channel",  "id": "@SesameStreet", "title": "Sesame Street"}
    {"kind": "channel",  "id": "UCu0yQD7NFMyLu_-TmKa4Hqg", "title": "Kok Bisa?"}
    {"kind": "video",    "id": "dQw4w9WgXcQ", "title": "..."}
    {"kind": "playlist", "id": "PL...", "title": "..."}

A channel is a channel id (`UC` + 22 characters) or a handle (`@name`).
`title` is what the parent sees and may be empty. `enabled` (default true)
lets a parent switch an entry off without removing it; only enabled
entries are given to video apps (enabled_entries).

No gi imports, so it can be unit tested with plain Python.
"""

import re

KINDS = ('channel', 'video', 'playlist')
MAX_ENTRIES = 500
MAX_TITLE = 200

_CHANNEL_ID_RE = re.compile(r'^UC[A-Za-z0-9_-]{22}$')
_HANDLE_RE = re.compile(r'^@[A-Za-z0-9._-]{3,30}$')
_VIDEO_RE = re.compile(r'^[A-Za-z0-9_-]{11}$')
_PLAYLIST_RE = re.compile(r'^[A-Za-z0-9_-]{10,64}$')

# What a new policy, or one from before the list existed, starts with.
# Parents add their own and may remove these. Channel ids rather than
# handles: a channel can change its handle, never its id (checked on
# YouTube, Dec 2026; the handle is in the comment).
DEFAULT_YOUTUBE = [
    # @RiriEducaStudio
    {'kind': 'channel', 'id': 'UC7GZguUCh8gdEs-VKhWqkWA', 'title': 'Riri - Magic Tales Everywhere'},
    # @NussaOfficialSeries
    {'kind': 'channel', 'id': 'UCV2jNjJEtO0Hr3b1Es3xPJg', 'title': 'Nussa Official'},
    # @KokBisa
    {'kind': 'channel', 'id': 'UCu0yQD7NFMyLu_-TmKa4Hqg', 'title': 'Kok Bisa?'},
    # @babalilitata (Indonesian children's songs)
    {'kind': 'channel', 'id': 'UC5Tg_aUYKBtpnGipTVqDDuQ', 'title': 'BaLiTa - Baba Lili Tata'},
    # @kastarisentra (letters, numbers, Indonesian folk tales)
    {'kind': 'channel', 'id': 'UCMTkiQTmwbAqZtUDpyXqs2A', 'title': 'Kastari Sentra'},
    # @uwaandfriends (songs and cartoons with Indonesian animals)
    {'kind': 'channel', 'id': 'UC7YHMGElI5sFPtx4fW19pvA', 'title': 'Uwa and Friends'},
    # @KikoAnimation (MNC Animation)
    {'kind': 'channel', 'id': 'UCBVOkj2ZvE9W7j5cEH7NPcg', 'title': 'KIKO Animasi'},
    # @MDAnimationOfficial (Adit Sopo Jarwo)
    {'kind': 'channel', 'id': 'UCA2p86KD2QIIP0j8b-xkyPw', 'title': 'MD Animation'},
    # @JalanSesama (Sesame Street in Indonesia)
    {'kind': 'channel', 'id': 'UCXns7yQ3LRweX5EbxJ7Qs0g', 'title': 'Jalan Sesama'},
    # Indonesian-language channels of children's brands:
    # @CoComelonIndonesia
    {'kind': 'channel', 'id': 'UCmvt6nTpB0nOEtfZY1Jgp2g', 'title': 'CoComelon Bahasa Indonesia'},
    # @Pinkfong_Indonesian
    {'kind': 'channel', 'id': 'UCXwsMF9YYVHiTaIDKyHV8bw', 'title': 'Pinkfong Bahasa Indonesia'},
    # @BabyBusID
    {'kind': 'channel', 'id': 'UC5v3gjCQLFeg8eBXO7ShdpQ', 'title': 'BabyBus Bahasa Indonesia'},
    # @didiandfriendsindonesia
    {'kind': 'channel', 'id': 'UCvEyucb-7MaSM9gGLvPslqA', 'title': 'Didi & Friends Indonesia'},
    # In English:
    # @SesameStreet
    {'kind': 'channel', 'id': 'UCoookXUzPciGrEZEXmh4Jjg', 'title': 'Sesame Street'},
    # @Numberblocks
    {'kind': 'channel', 'id': 'UCPlwvN0w4qFSP1FllALB92w', 'title': 'Numberblocks'},
    # @SuperSimpleSongs
    {'kind': 'channel', 'id': 'UCLsooMJoIpl_7ux2jvdPB-Q', 'title': 'Super Simple Songs'},
    # @SciShowKids
    {'kind': 'channel', 'id': 'UCRFIPG2u1DxKLNuE3y2SjHA', 'title': 'SciShow Kids'},
    # @PBSKIDS
    {'kind': 'channel', 'id': 'UCrNnk0wFBnCS1awGjq_ijGQ', 'title': 'PBS KIDS'},
]


class YoutubeError(ValueError):
    """An entry of the list is not valid."""


def _valid_id(kind, value):
    if kind == 'channel':
        return bool(_CHANNEL_ID_RE.match(value) or _HANDLE_RE.match(value))
    if kind == 'video':
        return bool(_VIDEO_RE.match(value))
    return bool(_PLAYLIST_RE.match(value))


def entry_key(entry):
    """What makes two entries the same. Handles are not case sensitive."""
    value = entry['id']
    if entry['kind'] == 'channel' and value.startswith('@'):
        value = value.lower()
    return entry['kind'], value


def validate_youtube(value):
    """Check the list from a caller and return it normalized (deduplicated).

    None (the key missing) gives the default list.
    """
    if value is None:
        return [dict(entry, enabled=True) for entry in DEFAULT_YOUTUBE]
    if not isinstance(value, list):
        raise YoutubeError('youtube must be a list of entries')
    if len(value) > MAX_ENTRIES:
        raise YoutubeError(f'youtube may have at most {MAX_ENTRIES} entries')
    result, seen = [], set()
    for item in value:
        if not isinstance(item, dict):
            raise YoutubeError('youtube entries must be objects')
        unknown = sorted(set(item) - {'kind', 'id', 'title', 'enabled'})
        if unknown:
            raise YoutubeError(f'youtube entry has unknown keys: {", ".join(unknown)}')
        kind = item.get('kind')
        if kind not in KINDS:
            raise YoutubeError(f'youtube entry kind must be one of {", ".join(KINDS)}')
        ident = item.get('id')
        if not isinstance(ident, str) or not _valid_id(kind, ident.strip()):
            raise YoutubeError(f'youtube entry has an invalid {kind} id: {ident!r}')
        title = item.get('title', '')
        if not isinstance(title, str):
            raise YoutubeError('youtube entry title must be a string')
        enabled = item.get('enabled', True)
        if not isinstance(enabled, bool):
            raise YoutubeError('youtube entry enabled must be true or false')
        entry = {'kind': kind, 'id': ident.strip(), 'title': title.strip()[:MAX_TITLE],
                 'enabled': enabled}
        key = entry_key(entry)
        if key not in seen:
            seen.add(key)
            result.append(entry)
    return result


def enabled_entries(entries):
    """The entries a video app may show: the enabled ones, without the flag."""
    return [{k: v for k, v in entry.items() if k != 'enabled'}
            for entry in entries or [] if entry.get('enabled', True)]
