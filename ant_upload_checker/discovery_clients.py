from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
import logging
import random
import re
from typing import Any, Iterable, Optional

from guessit import guessit
import requests


BYTES_PER_GB = 1073741824
MAX_TMDB_DISCOVER_PAGES = 500


@dataclass(frozen=True)
class TmdbMovie:
    tmdb_id: int
    title: str
    original_title: str
    year: Optional[int]
    release_date: str
    imdb_id: str = ""


@dataclass(frozen=True)
class ParsedRelease:
    title: str
    year: Optional[int]
    resolution: str
    codec: str
    source: str
    release_group: str


@dataclass(frozen=True)
class ProwlarrRelease:
    guid: str
    title: str
    indexer: str
    size_bytes: int
    seeders: Optional[int]
    leechers: Optional[int]
    publish_date: str
    comment_url: str
    download_url: str
    info_url: str
    magnet_url: str
    tmdb_id: Optional[int]
    imdb_id: str
    parsed: ParsedRelease

    @property
    def size_gb(self) -> float:
        return round(self.size_bytes / BYTES_PER_GB, 2) if self.size_bytes else 0

    @property
    def has_useful_link(self) -> bool:
        return any(
            [
                self.guid,
                self.comment_url,
                self.download_url,
                self.info_url,
                self.magnet_url,
            ]
        )


def get_rolling_release_window(
    lookback_days: int, lookahead_days: int, today: Optional[date] = None
) -> tuple[date, date]:
    today = today or date.today()
    return today - timedelta(days=lookback_days), today + timedelta(days=lookahead_days)


class TmdbClient:
    def __init__(
        self,
        bearer_token: str,
        session: Optional[requests.Session] = None,
        base_url: str = "https://api.themoviedb.org/3",
    ):
        self.base_url = base_url.rstrip("/")
        self.session = session or requests.Session()
        self.headers = {
            "Authorization": _tmdb_authorization_header(bearer_token),
            "accept": "application/json",
        }

    def get_rolling_movies(
        self,
        lookback_days: int,
        lookahead_days: int,
        region: str,
        include_trending: bool,
        max_pages: int,
        today: Optional[date] = None,
    ) -> list[TmdbMovie]:
        start_date, end_date = get_rolling_release_window(
            lookback_days, lookahead_days, today
        )

        params = {
            "include_adult": "false",
            "include_video": "false",
            "language": "en-US",
            "primary_release_date.gte": start_date.isoformat(),
            "primary_release_date.lte": end_date.isoformat(),
            "region": region,
            "sort_by": "popularity.desc",
        }
        results = self._get_paged_results("/discover/movie", params, max_pages)

        if include_trending:
            results.extend(
                self._get_paged_results("/trending/movie/week", {}, max_pages=1)
            )

        movies_by_tmdb_id: dict[int, TmdbMovie] = {}
        for result in results:
            movie = self._tmdb_result_to_movie(result)
            if movie is None or movie.tmdb_id in movies_by_tmdb_id:
                continue

            imdb_id = self.get_imdb_id(movie.tmdb_id)
            movies_by_tmdb_id[movie.tmdb_id] = TmdbMovie(
                tmdb_id=movie.tmdb_id,
                title=movie.title,
                original_title=movie.original_title,
                year=movie.year,
                release_date=movie.release_date,
                imdb_id=imdb_id,
            )

        return list(movies_by_tmdb_id.values())

    def get_random_movies(
        self,
        start_year: int,
        end_year: int,
        sample_size: int,
        min_vote_count: int,
        region: str,
        excluded_tmdb_ids: Iterable[int] = (),
        random_generator: Optional[random.Random] = None,
        excluded_release_date_start: Optional[date] = None,
        excluded_release_date_end: Optional[date] = None,
    ) -> list[TmdbMovie]:
        random_source = random_generator or random
        excluded_ids = set(excluded_tmdb_ids)
        movies_by_tmdb_id: dict[int, TmdbMovie] = {}
        max_attempts = max(sample_size * 10, 20)

        for _ in range(max_attempts):
            if len(movies_by_tmdb_id) >= sample_size:
                break

            release_year = random_source.randint(start_year, end_year)
            params = {
                "include_adult": "false",
                "include_video": "false",
                "language": "en-US",
                "primary_release_year": release_year,
                "region": region,
                "sort_by": "popularity.desc",
                "vote_count.gte": min_vote_count,
            }
            first_page = self._get_json("/discover/movie", {**params, "page": 1})
            total_pages = min(
                _optional_int(first_page.get("total_pages")) or 1,
                MAX_TMDB_DISCOVER_PAGES,
            )
            total_pages = max(total_pages, 1)
            random_page = random_source.randint(1, total_pages)
            if random_page == 1:
                results = first_page.get("results", [])
            else:
                page_json = self._get_json(
                    "/discover/movie", {**params, "page": random_page}
                )
                results = page_json.get("results", [])

            for result in results:
                if len(movies_by_tmdb_id) >= sample_size:
                    break
                if result.get("adult") is True or result.get("video") is True:
                    continue
                if _is_release_date_in_window(
                    result.get("release_date") or "",
                    excluded_release_date_start,
                    excluded_release_date_end,
                ):
                    continue

                movie = self._tmdb_result_to_movie(result)
                if (
                    movie is None
                    or movie.tmdb_id in excluded_ids
                    or movie.tmdb_id in movies_by_tmdb_id
                ):
                    continue

                imdb_id = self.get_imdb_id(movie.tmdb_id)
                movies_by_tmdb_id[movie.tmdb_id] = TmdbMovie(
                    tmdb_id=movie.tmdb_id,
                    title=movie.title,
                    original_title=movie.original_title,
                    year=movie.year,
                    release_date=movie.release_date,
                    imdb_id=imdb_id,
                )

        return list(movies_by_tmdb_id.values())

    def get_imdb_id(self, tmdb_id: int) -> str:
        response_json = self._get_json(f"/movie/{tmdb_id}/external_ids")
        return response_json.get("imdb_id") or ""

    def check_connection(self) -> None:
        self._get_json("/configuration")

    def _get_paged_results(
        self, path: str, params: dict[str, Any], max_pages: int
    ) -> list[dict[str, Any]]:
        first_page = self._get_json(path, {**params, "page": 1})
        results = list(first_page.get("results", []))
        total_pages = min(first_page.get("total_pages", 1), max_pages)

        for page in range(2, total_pages + 1):
            page_json = self._get_json(path, {**params, "page": page})
            results.extend(page_json.get("results", []))

        return results

    def _get_json(
        self, path: str, params: Optional[dict[str, Any]] = None
    ) -> dict[str, Any]:
        url = f"{self.base_url}{path}"
        try:
            response = self.session.get(
                url,
                params=params,
                headers=self.headers,
                timeout=30,
            )
            response.raise_for_status()
            return response.json()
        except requests.exceptions.RequestException as err:
            raise RuntimeError(_request_error_message("TMDb", path, err)) from err

    def _tmdb_result_to_movie(self, result: dict[str, Any]) -> Optional[TmdbMovie]:
        tmdb_id = result.get("id")
        title = result.get("title") or result.get("name") or ""
        if not tmdb_id or not title:
            return None

        release_date = result.get("release_date") or ""
        year = _extract_year_from_date(release_date)

        return TmdbMovie(
            tmdb_id=int(tmdb_id),
            title=title,
            original_title=result.get("original_title") or title,
            year=year,
            release_date=release_date,
        )


class ProwlarrClient:
    def __init__(
        self,
        base_url: str,
        api_key: str,
        session: Optional[requests.Session] = None,
    ):
        self.base_url = base_url.rstrip("/")
        self.session = session or requests.Session()
        self.headers = {
            "X-Api-Key": api_key,
            "accept": "application/json",
        }

    def search_movie(
        self, movie: TmdbMovie, categories: Iterable[int], limit: int
    ) -> list[ProwlarrRelease]:
        query = f"{movie.title} {movie.year}" if movie.year else movie.title
        params: list[tuple[str, Any]] = [
            ("query", query),
            ("type", "search"),
            ("limit", limit),
        ]
        params.extend(("categories", category) for category in categories)

        response_json = self._get_json("/api/v1/search", params)
        if not isinstance(response_json, list):
            logging.warning("Unexpected Prowlarr response for %s, skipping", query)
            return []

        releases = [
            self._prowlarr_result_to_release(result)
            for result in response_json
            if self._is_high_confidence_match(result, movie)
        ]

        return [release for release in releases if release.has_useful_link]

    def check_connection(self) -> None:
        self._get_json("/api/v1/system/status")

    def _get_json(
        self, path: str, params: Optional[list[tuple[str, Any]]] = None
    ) -> Any:
        url = f"{self.base_url}{path}"
        try:
            response = self.session.get(
                url,
                params=params,
                headers=self.headers,
                timeout=30,
            )
            response.raise_for_status()
            return response.json()
        except requests.exceptions.RequestException as err:
            raise RuntimeError(_request_error_message("Prowlarr", path, err)) from err

    def _is_high_confidence_match(
        self, result: dict[str, Any], movie: TmdbMovie
    ) -> bool:
        result_tmdb_id = result.get("tmdbId")
        if result_tmdb_id and int(result_tmdb_id) == movie.tmdb_id:
            return True

        if movie.imdb_id and normalize_imdb_id(result.get("imdbId")) == normalize_imdb_id(
            movie.imdb_id
        ):
            return True

        parsed_release = parse_release_title(result.get("title") or "")
        title_matches = normalize_title(parsed_release.title) in {
            normalize_title(movie.title),
            normalize_title(movie.original_title),
        }
        year_matches = (
            parsed_release.year is not None
            and movie.year is not None
            and parsed_release.year == movie.year
        )

        return title_matches and year_matches

    def _prowlarr_result_to_release(self, result: dict[str, Any]) -> ProwlarrRelease:
        return ProwlarrRelease(
            guid=_as_string(result.get("guid")),
            title=_as_string(result.get("title")),
            indexer=_as_string(result.get("indexer")),
            size_bytes=int(result.get("size") or 0),
            seeders=result.get("seeders"),
            leechers=result.get("leechers"),
            publish_date=_as_string(result.get("publishDate")),
            comment_url=_as_string(result.get("commentUrl")),
            download_url=_as_string(result.get("downloadUrl")),
            info_url=_as_string(result.get("infoUrl")),
            magnet_url=_as_string(result.get("magnetUrl")),
            tmdb_id=_optional_int(result.get("tmdbId")),
            imdb_id=normalize_imdb_id(result.get("imdbId")),
            parsed=parse_release_title(_as_string(result.get("title"))),
        )


def parse_release_title(release_title: str) -> ParsedRelease:
    guessed_release = guessit(release_title or "")
    title = _as_string(guessed_release.get("title"))
    year = _optional_int(guessed_release.get("year"))
    source = _as_string(guessed_release.get("source")).replace(
        "Ultra HD Blu-ray", "Blu-ray"
    )

    return ParsedRelease(
        title=title,
        year=year,
        resolution=_as_string(guessed_release.get("screen_size")),
        codec=re.sub(r"\.", "", _as_string(guessed_release.get("video_codec"))),
        source=source,
        release_group=_as_string(guessed_release.get("release_group")).lower(),
    )


def normalize_title(title: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", title.lower())


def normalize_imdb_id(imdb_id: Any) -> str:
    if imdb_id in (None, "", 0):
        return ""

    digits = re.sub(r"\D", "", str(imdb_id))
    return digits.lstrip("0") or digits


def _extract_year_from_date(date_value: str) -> Optional[int]:
    parsed_date = _date_from_iso_date(date_value)
    if parsed_date is not None:
        return parsed_date.year

    return None


def _is_release_date_in_window(
    date_value: str,
    start_date: Optional[date],
    end_date: Optional[date],
) -> bool:
    if start_date is None or end_date is None:
        return False

    parsed_date = _date_from_iso_date(date_value)
    return parsed_date is not None and start_date <= parsed_date <= end_date


def _date_from_iso_date(date_value: str) -> Optional[date]:
    if not re.match(r"^\d{4}-\d{2}-\d{2}$", date_value):
        return None

    return date.fromisoformat(date_value)


def _optional_int(value: Any) -> Optional[int]:
    if value in (None, ""):
        return None

    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _as_string(value: Any) -> str:
    if value is None:
        return ""

    if isinstance(value, list):
        return ", ".join(str(item) for item in value)

    return str(value)


def _request_error_message(
    service_name: str, path: str, err: requests.exceptions.RequestException
) -> str:
    response = getattr(err, "response", None)
    if response is None:
        return f"{service_name} request failed for {path}: {err.__class__.__name__}"

    reason = getattr(response, "reason", "") or ""
    status = getattr(response, "status_code", "")
    detail = " ".join(str(part) for part in [status, reason] if part)
    if not detail:
        detail = err.__class__.__name__

    response_message = _response_error_message(response)
    if response_message:
        detail = f"{detail} ({response_message})"

    return f"{service_name} request failed for {path}: {detail}"


def _response_error_message(response) -> str:
    try:
        response_json = response.json()
    except (AttributeError, ValueError):
        return ""

    if not isinstance(response_json, dict):
        return ""

    for key in ("status_message", "message", "error", "errorMessage"):
        value = response_json.get(key)
        if isinstance(value, str):
            return value

    return ""


def _tmdb_authorization_header(bearer_token: str) -> str:
    bearer_token = bearer_token.strip()
    if bearer_token.lower().startswith("bearer "):
        return bearer_token

    return f"Bearer {bearer_token}"
