import re
from typing import Iterable

from ant_upload_checker import constants


BANNED_RELEASE_GROUPS = frozenset(
    release_group.lower() for release_group in constants.BANNED_GROUPS
)

DISALLOWED_RELEASE_TOKENS = frozenset(
    [
        "cam",
        "camera",
        "hdcam",
        "ts",
        "telesync",
        "tc",
        "telecine",
        "hdtc",
        "r5",
        "dvdscr",
        "dvdscreener",
        "screener",
        "workprint",
        "hdrip",
        "vodrip",
        "brrip",
        "mhd",
        "nhd",
        "nsd",
        "psp",
        "ipad",
        "mobile",
        "sample",
        "samples",
    ]
)

DISALLOWED_RELEASE_PATTERNS = [
    re.compile(pattern, re.IGNORECASE)
    for pattern in [
        r"(^|[^a-z0-9])br[\s._-]*rip(?=$|[^a-z0-9])",
        r"(^|[^a-z0-9])dvd[\s._-]*scr(?:eener)?(?=$|[^a-z0-9])",
        r"(^|[^a-z0-9])hd[\s._-]*rip(?=$|[^a-z0-9])",
        r"(^|[^a-z0-9])vod[\s._-]*rip(?=$|[^a-z0-9])",
    ]
]

TV_EPISODE_PATTERN = re.compile(
    r"(^|[^a-z0-9])(?:s\d{1,2}e\d{1,3}|\d{1,2}x\d{1,3})(?=$|[^a-z0-9])",
    re.IGNORECASE,
)
PACK_PATTERN = re.compile(
    r"(^|[^a-z0-9])(?:box[\s._-]*set|film[\s._-]+pack|movie[\s._-]+pack)(?=$|[^a-z0-9])",
    re.IGNORECASE,
)


def is_banned_release_group(release_group: object) -> bool:
    normalized_group = _as_text(release_group).strip().lower()
    if normalized_group in BANNED_RELEASE_GROUPS:
        return True

    return bool(set(_tokenize([normalized_group])) & BANNED_RELEASE_GROUPS)


def is_disallowed_discovery_release(
    release_title: str, source: str, release_group: str
) -> bool:
    if is_banned_release_group(release_group):
        return True

    release_title = _as_text(release_title)
    release_evidence = " ".join([release_title, _as_text(source)])
    release_tokens = set(_tokenize([release_evidence]))
    if release_tokens & DISALLOWED_RELEASE_TOKENS:
        return True

    if any(pattern.search(release_evidence) for pattern in DISALLOWED_RELEASE_PATTERNS):
        return True

    return bool(
        TV_EPISODE_PATTERN.search(release_title)
        or PACK_PATTERN.search(release_title)
    )


def _tokenize(values: Iterable[str]) -> list[str]:
    tokens: list[str] = []
    for value in values:
        tokens.extend(re.findall(r"[a-z0-9]+", value.lower()))

    return tokens


def _as_text(value: object) -> str:
    if value is None:
        return ""

    return str(value)
