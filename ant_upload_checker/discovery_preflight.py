from __future__ import annotations

import base64
import binascii
from dataclasses import dataclass
import json
import logging
import re
from typing import Optional
from urllib.parse import urlparse

import pandas as pd

from ant_upload_checker.discovery_clients import ProwlarrClient, TmdbClient
from ant_upload_checker.discovery_config import DiscoverySettings
from ant_upload_checker.film_searcher import FilmSearcher


DISCOVERY_OUTPUT_FILE_NAME = "Available works not on ANT.csv"


@dataclass(frozen=True)
class PreflightResult:
    name: str
    passed: bool
    message: str


class DiscoveryPreflight:
    def __init__(
        self,
        settings: DiscoverySettings,
        tmdb_client: Optional[TmdbClient] = None,
        prowlarr_client: Optional[ProwlarrClient] = None,
        ant_searcher: Optional[FilmSearcher] = None,
    ):
        self.settings = settings
        self.tmdb_client = tmdb_client or TmdbClient(settings.tmdb_bearer_token)
        self.prowlarr_client = prowlarr_client or ProwlarrClient(
            settings.prowlarr_url,
            settings.prowlarr_api_key,
        )
        self.ant_searcher = ant_searcher or FilmSearcher(
            pd.DataFrame(), settings.ant_api_key
        )

    def run(self) -> None:
        logging.info("Running discovery startup checks...")

        results = self._check_env_settings()
        results.append(self._check_output_folder())
        if self.settings.discovery_mode == "random":
            results.append(self._check_memory_file())
        results.extend(self._check_external_services(results))

        for result in results:
            status = "OK" if result.passed else "FAILED"
            logging.info("%s: %s - %s", result.name, status, result.message)

        failures = [result for result in results if not result.passed]
        if failures:
            failure_messages = "\n".join(
                f"- {result.name}: {result.message}" for result in failures
            )
            raise RuntimeError(f"Discovery startup checks failed:\n{failure_messages}")

    def _check_env_settings(self) -> list[PreflightResult]:
        return [
            _check_secret_setting("API_KEY", self.settings.ant_api_key),
            _check_tmdb_bearer_token(self.settings.tmdb_bearer_token),
            _check_url_setting("PROWLARR_URL", self.settings.prowlarr_url),
            _check_secret_setting(
                "PROWLARR_API_KEY", self.settings.prowlarr_api_key
            ),
            _ok(
                "OUTPUT_FOLDER",
                f"{self.settings.output_folder} -> {DISCOVERY_OUTPUT_FILE_NAME}",
            ),
            _ok("TMDB_LOOKBACK_DAYS", str(self.settings.tmdb_lookback_days)),
            _ok("TMDB_LOOKAHEAD_DAYS", str(self.settings.tmdb_lookahead_days)),
            _ok("TMDB_REGION", self.settings.tmdb_region),
            _ok("TMDB_INCLUDE_TRENDING", str(self.settings.tmdb_include_trending)),
            _ok("TMDB_MAX_PAGES", str(self.settings.tmdb_max_pages)),
            _ok("DISCOVERY_MODE", self.settings.discovery_mode),
            _ok("TMDB_RANDOM_START_YEAR", str(self.settings.tmdb_random_start_year)),
            _ok("TMDB_RANDOM_END_YEAR", str(self.settings.tmdb_random_end_year)),
            _ok("TMDB_RANDOM_SAMPLE_SIZE", str(self.settings.tmdb_random_sample_size)),
            _ok(
                "TMDB_RANDOM_MIN_VOTE_COUNT",
                str(self.settings.tmdb_random_min_vote_count),
            ),
            _ok("DISCOVERY_MEMORY_FILE", str(self.settings.discovery_memory_file)),
            _ok(
                "PROWLARR_MOVIE_CATEGORIES",
                ",".join(
                    str(category)
                    for category in self.settings.prowlarr_movie_categories
                ),
            ),
            _ok("PROWLARR_RESULT_LIMIT", str(self.settings.prowlarr_result_limit)),
        ]

    def _check_output_folder(self) -> PreflightResult:
        test_file_path = self.settings.output_folder / ".ant_upload_checker_write_test"
        try:
            self.settings.output_folder.mkdir(parents=True, exist_ok=True)
            test_file_path.write_text("", encoding="utf-8")
            test_file_path.unlink(missing_ok=True)
        except OSError as err:
            return _failed("OUTPUT_FOLDER write test", str(err))

        return _ok("OUTPUT_FOLDER write test", "folder is writable")

    def _check_memory_file(self) -> PreflightResult:
        if self.settings.discovery_memory_file.exists() and (
            not self.settings.discovery_memory_file.is_file()
        ):
            return _failed("DISCOVERY_MEMORY_FILE", "path exists but is not a file")

        parent_directory = self.settings.discovery_memory_file.parent
        test_file_path = parent_directory / ".ant_discovery_memory_write_test"
        try:
            parent_directory.mkdir(parents=True, exist_ok=True)
            test_file_path.write_text("", encoding="utf-8")
            test_file_path.unlink(missing_ok=True)
        except OSError as err:
            return _failed("DISCOVERY_MEMORY_FILE write test", str(err))

        return _ok("DISCOVERY_MEMORY_FILE write test", "parent folder is writable")

    def _check_external_services(
        self, previous_results: list[PreflightResult]
    ) -> list[PreflightResult]:
        return [
            self._check_service(
                "ANT API",
                self.ant_searcher.check_connection,
                previous_results,
                ["API_KEY"],
            ),
            self._check_service(
                "TMDb API",
                self.tmdb_client.check_connection,
                previous_results,
                ["TMDB_BEARER_TOKEN"],
            ),
            self._check_service(
                "Prowlarr API",
                self.prowlarr_client.check_connection,
                previous_results,
                ["PROWLARR_URL", "PROWLARR_API_KEY"],
            ),
        ]

    def _check_service(
        self,
        name: str,
        check_connection,
        previous_results: list[PreflightResult],
        required_settings: list[str],
    ) -> PreflightResult:
        failed_settings = [
            result.name
            for result in previous_results
            if result.name in required_settings and not result.passed
        ]
        if failed_settings:
            return _failed(
                name,
                f"skipped because {','.join(failed_settings)} did not pass validation",
            )

        try:
            check_connection()
        except RuntimeError as err:
            return _failed(name, str(err))

        return _ok(name, "credentials accepted")


def _check_secret_setting(name: str, value: str) -> PreflightResult:
    if _looks_like_template_value(value):
        return _failed(name, "still contains the template placeholder value")

    return _ok(name, f"set (length {len(value)})")


def _check_tmdb_bearer_token(value: str) -> PreflightResult:
    if _looks_like_template_value(value):
        return _failed(
            "TMDB_BEARER_TOKEN", "still contains the template placeholder value"
        )

    token = _strip_bearer_prefix(value)
    if _looks_like_tmdb_v3_api_key(token):
        return _failed(
            "TMDB_BEARER_TOKEN",
            "looks like a TMDb API key; use the API Read Access Token",
        )

    if not _looks_like_jwt(token):
        return _failed(
            "TMDB_BEARER_TOKEN",
            "does not look like a TMDb API Read Access Token JWT",
        )

    token_payload = _decode_jwt_payload(token)
    if not token_payload:
        return _failed("TMDB_BEARER_TOKEN", "JWT payload could not be decoded")

    if "api_read" not in token_payload.get("scopes", []):
        return _failed(
            "TMDB_BEARER_TOKEN",
            "JWT payload does not include the api_read scope",
        )

    return _ok("TMDB_BEARER_TOKEN", f"set (length {len(value)}, api_read scope)")


def _check_url_setting(name: str, value: str) -> PreflightResult:
    parsed_url = urlparse(value)
    if parsed_url.scheme not in {"http", "https"} or not parsed_url.netloc:
        return _failed(name, "must include http:// or https:// and a host")

    return _ok(name, value)


def _looks_like_template_value(value: str) -> bool:
    return value.strip().lower().startswith("your_")


def _strip_bearer_prefix(value: str) -> str:
    value = value.strip()
    if value.lower().startswith("bearer "):
        return value[7:].strip()

    return value


def _looks_like_tmdb_v3_api_key(value: str) -> bool:
    return bool(re.fullmatch(r"[a-fA-F0-9]{32}", value))


def _looks_like_jwt(value: str) -> bool:
    parts = value.split(".")
    return len(parts) == 3 and all(parts)


def _decode_jwt_payload(value: str) -> dict:
    payload_segment = value.split(".")[1]
    payload_segment += "=" * (-len(payload_segment) % 4)

    try:
        payload = base64.urlsafe_b64decode(payload_segment.encode("utf-8"))
        decoded_payload = json.loads(payload)
    except (binascii.Error, ValueError, TypeError):
        return {}

    return decoded_payload if isinstance(decoded_payload, dict) else {}


def _ok(name: str, message: str) -> PreflightResult:
    return PreflightResult(name, True, message)


def _failed(name: str, message: str) -> PreflightResult:
    return PreflightResult(name, False, message)
