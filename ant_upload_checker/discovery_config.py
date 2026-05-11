from __future__ import annotations

from dataclasses import dataclass
from datetime import date
import os
from pathlib import Path
from typing import Mapping, Tuple

from dotenv import dotenv_values

from ant_upload_checker import setup_functions


@dataclass(frozen=True)
class DiscoverySettings:
    ant_api_key: str
    tmdb_bearer_token: str
    prowlarr_url: str
    prowlarr_api_key: str
    output_folder: Path
    tmdb_lookback_days: int = 90
    tmdb_lookahead_days: int = 0
    tmdb_region: str = "US"
    tmdb_include_trending: bool = True
    tmdb_max_pages: int = 10
    discovery_mode: str = "rolling"
    tmdb_random_start_year: int = 1900
    tmdb_random_end_year: int = date.today().year
    tmdb_random_sample_size: int = 100
    tmdb_random_min_vote_count: int = 10
    discovery_memory_file: Path = Path("Discovery search history.csv")
    prowlarr_movie_categories: Tuple[int, ...] = (2000,)
    prowlarr_result_limit: int = 50

    @classmethod
    def from_env_file(
        cls, env_file_path: Path = setup_functions.ENV_FILE_PATH
    ) -> "DiscoverySettings":
        return cls.from_mapping({**dotenv_values(env_file_path), **os.environ})

    @classmethod
    def from_mapping(cls, settings: Mapping[str, str | None]) -> "DiscoverySettings":
        required_settings = [
            "API_KEY",
            "TMDB_BEARER_TOKEN",
            "PROWLARR_URL",
            "PROWLARR_API_KEY",
            "OUTPUT_FOLDER",
        ]
        missing_settings = [
            setting
            for setting in required_settings
            if not _clean_setting(settings.get(setting))
        ]

        if missing_settings:
            raise ValueError(
                "The following discovery settings were not found in the '.env' file: "
                f"{','.join(missing_settings)}\nPlease restart"
            )

        output_folder = (
            Path(_clean_setting(settings["OUTPUT_FOLDER"])).expanduser().resolve()
        )
        tmdb_random_start_year = _get_positive_int(
            settings, "TMDB_RANDOM_START_YEAR", 1900
        )
        tmdb_random_end_year = _get_positive_int(
            settings, "TMDB_RANDOM_END_YEAR", date.today().year
        )
        if tmdb_random_start_year > tmdb_random_end_year:
            raise ValueError(
                "TMDB_RANDOM_START_YEAR must be less than or equal to "
                "TMDB_RANDOM_END_YEAR"
            )

        return cls(
            ant_api_key=_clean_setting(settings["API_KEY"]),
            tmdb_bearer_token=_clean_setting(settings["TMDB_BEARER_TOKEN"]),
            prowlarr_url=_strip_trailing_slash(settings["PROWLARR_URL"]),
            prowlarr_api_key=_clean_setting(settings["PROWLARR_API_KEY"]),
            output_folder=output_folder,
            tmdb_lookback_days=_get_non_negative_int(
                settings, "TMDB_LOOKBACK_DAYS", 90
            ),
            tmdb_lookahead_days=_get_non_negative_int(
                settings, "TMDB_LOOKAHEAD_DAYS", 0
            ),
            tmdb_region=(settings.get("TMDB_REGION") or "US").strip() or "US",
            tmdb_include_trending=_get_bool(
                settings, "TMDB_INCLUDE_TRENDING", True
            ),
            tmdb_max_pages=_get_positive_int(settings, "TMDB_MAX_PAGES", 10),
            discovery_mode=_get_discovery_mode(settings),
            tmdb_random_start_year=tmdb_random_start_year,
            tmdb_random_end_year=tmdb_random_end_year,
            tmdb_random_sample_size=_get_positive_int(
                settings, "TMDB_RANDOM_SAMPLE_SIZE", 100
            ),
            tmdb_random_min_vote_count=_get_non_negative_int(
                settings, "TMDB_RANDOM_MIN_VOTE_COUNT", 10
            ),
            discovery_memory_file=_get_memory_file(settings, output_folder),
            prowlarr_movie_categories=_get_categories(
                settings, "PROWLARR_MOVIE_CATEGORIES", (2000,)
            ),
            prowlarr_result_limit=_get_positive_int(
                settings, "PROWLARR_RESULT_LIMIT", 50
            ),
        )


def _clean_setting(value: str | None) -> str:
    return (value or "").strip()


def _strip_trailing_slash(value: str | None) -> str:
    return _clean_setting(value).rstrip("/")


def _get_non_negative_int(
    settings: Mapping[str, str | None], key: str, default: int
) -> int:
    value = _get_int(settings, key, default)
    if value < 0:
        raise ValueError(f"{key} must be 0 or greater")
    return value


def _get_positive_int(settings: Mapping[str, str | None], key: str, default: int) -> int:
    value = _get_int(settings, key, default)
    if value <= 0:
        raise ValueError(f"{key} must be greater than 0")
    return value


def _get_int(settings: Mapping[str, str | None], key: str, default: int) -> int:
    raw_value = settings.get(key)
    if raw_value in (None, ""):
        return default

    try:
        return int(raw_value)
    except ValueError as err:
        raise ValueError(f"{key} must be an integer") from err


def _get_bool(settings: Mapping[str, str | None], key: str, default: bool) -> bool:
    raw_value = settings.get(key)
    if raw_value in (None, ""):
        return default

    normalized_value = raw_value.strip().lower()
    if normalized_value in {"1", "true", "yes", "y"}:
        return True
    if normalized_value in {"0", "false", "no", "n"}:
        return False

    raise ValueError(f"{key} must be true or false")


def _get_discovery_mode(settings: Mapping[str, str | None]) -> str:
    mode = (settings.get("DISCOVERY_MODE") or "rolling").strip().lower()
    if mode not in {"rolling", "random"}:
        raise ValueError("DISCOVERY_MODE must be rolling or random")

    return mode


def _get_memory_file(
    settings: Mapping[str, str | None], output_folder: Path
) -> Path:
    raw_value = _clean_setting(settings.get("DISCOVERY_MEMORY_FILE"))
    memory_file_path = Path(raw_value or "Discovery search history.csv").expanduser()
    if not memory_file_path.is_absolute():
        memory_file_path = output_folder / memory_file_path

    return memory_file_path.resolve()


def _get_categories(
    settings: Mapping[str, str | None], key: str, default: Tuple[int, ...]
) -> Tuple[int, ...]:
    raw_value = settings.get(key)
    if raw_value in (None, ""):
        return default

    try:
        categories = tuple(
            int(category.strip())
            for category in raw_value.split(",")
            if category.strip()
        )
    except ValueError as err:
        raise ValueError(f"{key} must contain comma-separated integers") from err

    if not categories:
        raise ValueError(f"{key} must contain at least one category")

    return categories
