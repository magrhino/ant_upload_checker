from __future__ import annotations

import logging
from typing import Any, Iterable, Optional

import pandas as pd

from ant_upload_checker.discovery_clients import (
    ProwlarrClient,
    ProwlarrRelease,
    TmdbClient,
    TmdbMovie,
)
from ant_upload_checker.discovery_config import DiscoverySettings
from ant_upload_checker.dupe_checker import DupeChecker
from ant_upload_checker.film_searcher import FilmSearcher
from ant_upload_checker.release_policy import is_disallowed_discovery_release


DISCOVERY_REPORT_COLUMNS = [
    "ANT section",
    "Candidate status",
    "Info",
    "TMDb ID",
    "IMDb ID",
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


class DiscoveryPipeline:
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
        self.dupe_checker = DupeChecker(pd.DataFrame())

    def run(self) -> pd.DataFrame:
        movies = self.tmdb_client.get_rolling_movies(
            lookback_days=self.settings.tmdb_lookback_days,
            lookahead_days=self.settings.tmdb_lookahead_days,
            region=self.settings.tmdb_region,
            include_trending=self.settings.tmdb_include_trending,
            max_pages=self.settings.tmdb_max_pages,
        )

        logging.info("Found %s TMDb candidate movies", len(movies))

        return self.build_report(movies)

    def build_report(self, movies: Iterable[TmdbMovie]) -> pd.DataFrame:
        rows: list[dict[str, Any]] = []
        seen_release_keys: set[tuple[int, str]] = set()

        for movie in movies:
            releases = self._search_prowlarr_for_movie(movie)
            unique_releases = []
            for release in releases:
                release_key = self._release_key(movie, release)
                if release_key in seen_release_keys:
                    continue

                seen_release_keys.add(release_key)
                unique_releases.append(release)
            releases = [
                release
                for release in unique_releases
                if not self._is_disallowed_release(release)
            ]

            if not releases:
                continue

            ant_response = self._search_ant_for_movie(movie)

            for release in releases:
                if not ant_response:
                    rows.append(
                        self._build_report_row(
                            movie=movie,
                            release=release,
                            ant_section="Missing work",
                            candidate_status="Available - missing from ANT",
                            info="Film not found on ANT - does not already exist, or title failed to match",
                        )
                    )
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

        return pd.DataFrame(rows, columns=DISCOVERY_REPORT_COLUMNS)

    def _search_prowlarr_for_movie(self, movie: TmdbMovie) -> list[ProwlarrRelease]:
        try:
            return self.prowlarr_client.search_movie(
                movie,
                self.settings.prowlarr_movie_categories,
                self.settings.prowlarr_result_limit,
            )
        except RuntimeError as err:
            logging.warning(
                "Skipping %s after Prowlarr search failed: %s",
                movie.title,
                err,
            )
            return []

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

    def _release_key(self, movie: TmdbMovie, release: ProwlarrRelease) -> tuple[int, str]:
        return (
            movie.tmdb_id,
            release.guid or f"{release.indexer}:{release.title}",
        )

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
            "IMDb ID": movie.imdb_id,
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


def _blank_if_none(value: Any) -> Any:
    return "" if value is None else value
