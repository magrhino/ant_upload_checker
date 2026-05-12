from __future__ import annotations

import logging
import time
from typing import Any, Callable, Iterable, Optional

import pandas as pd

from ant_upload_checker.discovery_clients import (
    ProwlarrClient,
    ProwlarrRelease,
    TmdbClient,
    TmdbMovie,
    get_rolling_release_window,
    imdb_title_url,
    normalize_imdb_id,
    tmdb_movie_url,
)
from ant_upload_checker.discovery_config import DiscoverySettings
from ant_upload_checker.discovery_memory import DiscoveryMemory
from ant_upload_checker.dupe_checker import DupeChecker
from ant_upload_checker.film_searcher import FilmSearcher
from ant_upload_checker.release_policy import is_disallowed_discovery_release


DISCOVERY_REPORT_COLUMNS = [
    "ANT section",
    "Candidate status",
    "Info",
    "TMDb ID",
    "TMDb URL",
    "IMDb ID",
    "IMDb URL",
    "Movie title",
    "Original title",
    "Movie year",
    "Release date",
    "Prowlarr title",
    "Parsed release title",
    "Release year",
    "Resolution",
    "Codec",
    "Source",
    "Release group",
    "Indexer",
    "Size (GB)",
    "Seeders",
    "Leechers",
    "Publish date",
    "Info URL",
    "Comment URL",
    "Download URL",
    "Magnet URL",
    "Guid",
]


class DiscoveryRunInterrupted(RuntimeError):
    def __init__(self, message: str, partial_report_df: pd.DataFrame):
        super().__init__(message)
        self.partial_report_df = partial_report_df


class ProwlarrRecoveryFailed(RuntimeError):
    pass


class DiscoveryPipeline:
    def __init__(
        self,
        settings: DiscoverySettings,
        tmdb_client: Optional[TmdbClient] = None,
        prowlarr_client: Optional[ProwlarrClient] = None,
        ant_searcher: Optional[FilmSearcher] = None,
        *,
        sleep_function: Callable[[float], None] = time.sleep,
        monotonic_function: Callable[[], float] = time.monotonic,
        prowlarr_recovery_initial_sleep_seconds: float = 30,
        prowlarr_recovery_timeout_seconds: float = 60,
        prowlarr_recovery_poll_interval_seconds: float = 5,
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
        self.dupe_checker = DupeChecker(pd.DataFrame())
        self.sleep_function = sleep_function
        self.monotonic_function = monotonic_function
        self.prowlarr_recovery_initial_sleep_seconds = (
            prowlarr_recovery_initial_sleep_seconds
        )
        self.prowlarr_recovery_timeout_seconds = prowlarr_recovery_timeout_seconds
        self.prowlarr_recovery_poll_interval_seconds = (
            prowlarr_recovery_poll_interval_seconds
        )

    def run(self) -> pd.DataFrame:
        if self.settings.discovery_mode == "random":
            memory = DiscoveryMemory(self.settings.discovery_memory_file)
            remembered_tmdb_ids = memory.load_tmdb_ids()
            rolling_window_start, rolling_window_end = get_rolling_release_window(
                self.settings.tmdb_lookback_days,
                self.settings.tmdb_lookahead_days,
            )
            movies = self.tmdb_client.get_random_movies(
                start_year=self.settings.tmdb_random_start_year,
                end_year=self.settings.tmdb_random_end_year,
                sample_size=self.settings.tmdb_random_sample_size,
                min_vote_count=self.settings.tmdb_random_min_vote_count,
                region=self.settings.tmdb_region,
                excluded_tmdb_ids=remembered_tmdb_ids,
                excluded_release_date_start=rolling_window_start,
                excluded_release_date_end=rolling_window_end,
            )
            movies = [
                movie
                for movie in movies
                if movie.tmdb_id not in remembered_tmdb_ids
            ]

            logging.info(
                "Found %s random TMDb candidate movies (%s remembered movies skipped)",
                len(movies),
                len(remembered_tmdb_ids),
            )

            return self.build_report(movies, memory)

        movies = self.tmdb_client.get_rolling_movies(
            lookback_days=self.settings.tmdb_lookback_days,
            lookahead_days=self.settings.tmdb_lookahead_days,
            region=self.settings.tmdb_region,
            include_trending=self.settings.tmdb_include_trending,
            max_pages=self.settings.tmdb_max_pages,
        )

        logging.info("Found %s TMDb candidate movies", len(movies))

        return self.build_report(movies)

    def build_report(
        self,
        movies: Iterable[TmdbMovie],
        memory: Optional[DiscoveryMemory] = None,
    ) -> pd.DataFrame:
        rows: list[dict[str, Any]] = []
        seen_release_keys: set[tuple[int, str]] = set()

        for movie in movies:
            try:
                releases = self._search_prowlarr_for_movie(movie)
            except ProwlarrRecoveryFailed as err:
                raise DiscoveryRunInterrupted(
                    str(err), self._rows_to_report_df(rows)
                ) from err

            unique_releases = []
            for release in releases:
                release_key = self._release_key(movie, release)
                if release_key in seen_release_keys:
                    continue

                seen_release_keys.add(release_key)
                unique_releases.append(release)
            verified_releases = [
                release
                for release in unique_releases
                if self._is_verified_release_match(movie, release)
            ]
            releases = [
                release
                for release in verified_releases
                if not self._is_disallowed_release(release)
            ]

            if not releases:
                if not unique_releases:
                    outcome = "No Prowlarr releases"
                elif not verified_releases:
                    outcome = "No verified Prowlarr releases"
                else:
                    outcome = "No allowed Prowlarr releases"
                self._append_memory(memory, movie, outcome)
                continue

            ant_response = self._search_ant_for_movie(movie)
            movie_outcomes = []

            for release in releases:
                if not ant_response:
                    candidate_status = "Available - missing from ANT"
                    rows.append(
                        self._build_report_row(
                            movie=movie,
                            release=release,
                            ant_section="Missing work",
                            candidate_status=candidate_status,
                            info="Film not found on ANT - does not already exist, or title failed to match",
                        )
                    )
                    movie_outcomes.append(candidate_status)
                    continue

                duplicate_status, duplicate_info = (
                    self.dupe_checker.check_if_remote_release_is_duplicate(
                        release.parsed.resolution,
                        release.parsed.codec,
                        release.parsed.source,
                        release.parsed.release_group,
                        ant_response,
                    )
                )

                if duplicate_status.startswith("Duplicate") or duplicate_status.startswith(
                    "Banned"
                ):
                    movie_outcomes.append(duplicate_status)
                    continue

                rows.append(
                    self._build_report_row(
                        movie=movie,
                        release=release,
                        ant_section="Potential release variant",
                        candidate_status=duplicate_status,
                        info=duplicate_info,
                    )
                )
                movie_outcomes.append(duplicate_status)

            self._append_memory(memory, movie, _summarize_outcomes(movie_outcomes))

        return pd.DataFrame(rows, columns=DISCOVERY_REPORT_COLUMNS)

    def _search_prowlarr_for_movie(self, movie: TmdbMovie) -> list[ProwlarrRelease]:
        try:
            return self._call_prowlarr_search(movie)
        except RuntimeError as err:
            logging.warning(
                "Prowlarr search failed for %s: %s",
                movie.title,
                err,
            )

        logging.warning(
            "Sleeping %.0f seconds before checking whether Prowlarr has recovered...",
            self.prowlarr_recovery_initial_sleep_seconds,
        )
        self.sleep_function(self.prowlarr_recovery_initial_sleep_seconds)

        if not self._wait_for_prowlarr_recovery():
            raise ProwlarrRecoveryFailed(
                f"Prowlarr did not recover while searching {movie.title}"
            )

        logging.info("Prowlarr recovered; retrying %s...", movie.title)
        try:
            return self._call_prowlarr_search(movie)
        except RuntimeError as err:
            raise ProwlarrRecoveryFailed(
                f"Prowlarr recovered but retry failed for {movie.title}: {err}"
            ) from err

    def _call_prowlarr_search(self, movie: TmdbMovie) -> list[ProwlarrRelease]:
        return self.prowlarr_client.search_movie(
            movie,
            self.settings.prowlarr_movie_categories,
            self.settings.prowlarr_result_limit,
        )

    def _wait_for_prowlarr_recovery(self) -> bool:
        deadline = (
            self.monotonic_function() + self.prowlarr_recovery_timeout_seconds
        )

        while True:
            try:
                self.prowlarr_client.check_connection()
                return True
            except RuntimeError as err:
                current_time = self.monotonic_function()
                if current_time >= deadline:
                    logging.error(
                        "Prowlarr did not recover within %.0f seconds: %s",
                        self.prowlarr_recovery_timeout_seconds,
                        err,
                    )
                    return False

                sleep_seconds = min(
                    self.prowlarr_recovery_poll_interval_seconds,
                    deadline - current_time,
                )
                logging.warning(
                    "Prowlarr is still unavailable: %s. Checking again in %.0f seconds...",
                    err,
                    sleep_seconds,
                )
                self.sleep_function(sleep_seconds)

    def _search_ant_for_movie(self, movie: TmdbMovie) -> list[dict[str, Any]]:
        titles = [movie.title, movie.original_title]
        titles_to_search = [
            title
            for index, title in enumerate(titles)
            if title and title not in titles[:index]
        ]

        for title in titles_to_search:
            search_result = self.ant_searcher.check_if_film_exists_on_ant(title)
            if search_result:
                return search_result

        return []

    def _is_disallowed_release(self, release: ProwlarrRelease) -> bool:
        return is_disallowed_discovery_release(
            release.title, release.parsed.source, release.parsed.release_group
        )

    def _is_verified_release_match(
        self, movie: TmdbMovie, release: ProwlarrRelease
    ) -> bool:
        movie_imdb_id = normalize_imdb_id(movie.imdb_id)
        if release.tmdb_id is not None and release.tmdb_id > 0:
            if release.tmdb_id != movie.tmdb_id:
                return False
            if movie_imdb_id and release.imdb_id and release.imdb_id != movie_imdb_id:
                return False
            return True

        if release.imdb_id:
            if movie_imdb_id:
                return release.imdb_id == movie_imdb_id
            return movie.tmdb_id in self.tmdb_client.find_movie_ids_by_imdb_id(
                release.imdb_id
            )

        return False

    def _release_key(self, movie: TmdbMovie, release: ProwlarrRelease) -> tuple[int, str]:
        return (
            movie.tmdb_id,
            release.guid or f"{release.indexer}:{release.title}",
        )

    def _rows_to_report_df(self, rows: list[dict[str, Any]]) -> pd.DataFrame:
        return pd.DataFrame(rows, columns=DISCOVERY_REPORT_COLUMNS)

    def _build_report_row(
        self,
        movie: TmdbMovie,
        release: ProwlarrRelease,
        ant_section: str,
        candidate_status: str,
        info: str,
    ) -> dict[str, Any]:
        return {
            "ANT section": ant_section,
            "Candidate status": candidate_status,
            "Info": info,
            "TMDb ID": movie.tmdb_id,
            "TMDb URL": tmdb_movie_url(movie.tmdb_id),
            "IMDb ID": movie.imdb_id,
            "IMDb URL": imdb_title_url(movie.imdb_id),
            "Movie title": movie.title,
            "Original title": movie.original_title,
            "Movie year": movie.year or "",
            "Release date": movie.release_date,
            "Prowlarr title": release.title,
            "Parsed release title": release.parsed.title,
            "Release year": release.parsed.year or "",
            "Resolution": release.parsed.resolution,
            "Codec": release.parsed.codec,
            "Source": release.parsed.source,
            "Release group": release.parsed.release_group,
            "Indexer": release.indexer,
            "Size (GB)": release.size_gb,
            "Seeders": _blank_if_none(release.seeders),
            "Leechers": _blank_if_none(release.leechers),
            "Publish date": release.publish_date,
            "Info URL": release.info_url,
            "Comment URL": release.comment_url,
            "Download URL": release.download_url,
            "Magnet URL": release.magnet_url,
            "Guid": release.guid,
        }

    def _append_memory(
        self,
        memory: Optional[DiscoveryMemory],
        movie: TmdbMovie,
        outcome: str,
    ) -> None:
        if memory is not None:
            memory.append_movie(movie, outcome)


def _blank_if_none(value: Any) -> Any:
    return "" if value is None else value


def _summarize_outcomes(outcomes: Iterable[str]) -> str:
    unique_outcomes = []
    for outcome in outcomes:
        if outcome and outcome not in unique_outcomes:
            unique_outcomes.append(outcome)

    return "; ".join(unique_outcomes) if unique_outcomes else "No report rows"
