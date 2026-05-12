import pytest

from ant_upload_checker.release_policy import (
    is_banned_release_group,
    is_disallowed_discovery_release,
)


@pytest.mark.parametrize(
    "release_group",
    [
        "KiNGDOM",
        "sm737",
        "dovi hdr10x265-sm737",
    ],
)
def test_is_banned_release_group_matches_exact_and_tokenized_groups(release_group):
    assert is_banned_release_group(release_group)


@pytest.mark.parametrize(
    "release_title,source,release_group",
    [
        ("Movie.2026.1080p.CAM.x264-GROUP", "Web", "group"),
        ("Movie.2026.1080p.TELESYNC.x264-GROUP", "Web", "group"),
        ("Movie.2026.DVD.SCR.x264-GROUP", "", "group"),
        ("Movie.2026.1080p.HDRip.x264-GROUP", "", "group"),
        ("Movie.2026.1080p.BRRip.x264-GROUP", "", "group"),
        ("Movie.2026.1080p.mHD.x264-GROUP", "", "group"),
        ("Movie.2026.Sample.1080p.WEB-DL.x264-GROUP", "Web", "group"),
        ("Movie.2026.S01E02.1080p.WEB-DL.x264-GROUP", "Web", "group"),
        ("Movie.2026.Box-Set.1080p.BluRay.x264-GROUP", "Blu-ray", "group"),
        ("Movie.2026.Film.Pack.1080p.BluRay.x264-GROUP", "Blu-ray", "group"),
        ("Movie.2026.1080p.WEB-DL.x264-GROUP", "Camera", "group"),
    ],
)
def test_is_disallowed_discovery_release_rejects_banned_signals(
    release_title, source, release_group
):
    assert is_disallowed_discovery_release(release_title, source, release_group)


@pytest.mark.parametrize(
    "release_title,source,release_group",
    [
        ("Movie.2026.1080p.WEBRip.x264-GROUP", "Web", "group"),
        ("Movie.2026.1080p.WEB-DL.x264-GROUP", "Web", "group"),
        ("Movie.2026.1080p.BluRay.x264-GROUP", "Blu-ray", "group"),
    ],
)
def test_is_disallowed_discovery_release_keeps_allowed_sources(
    release_title, source, release_group
):
    assert not is_disallowed_discovery_release(release_title, source, release_group)
