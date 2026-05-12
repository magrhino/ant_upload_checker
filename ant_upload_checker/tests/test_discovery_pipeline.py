from datetime import date, timedelta
import logging
from pathlib import Path

import pandas as pd
import pytest

from ant_upload_checker.discovery_clients import (
    ProwlarrRelease,
    TmdbMovie,
    parse_release_title,
)
from ant_upload_checker.discovery_config import DiscoverySettings
from ant_upload_checker.discovery_memory import DISCOVERY_MEMORY_COLUMNS
from ant_upload_checker.discovery_pipeline import (
    DiscoveryPipeline,
    DiscoveryRunInterrupted,
)


class FakeTmdbClient:
    def __init__(self, movies):
        self.movies = movies
        self.calls = []

    def get_rolling_movies(
        self,
        lookback_days,
        lookahead_days,
        region,
        include_trending,
        max_pages,
    ):
        self.calls.append(
            {
                "lookback_days": lookback_days,
                "lookahead_days": lookahead_days,
                "region": region,
                "include_trending": include_trending,
                "max_pages": max_pages,
            }
        )
        return self.movies

    def get_random_movies(
        self,
        start_year,
        end_year,
        sample_size,
        min_vote_count,
        region,
        excluded_tmdb_ids,
        excluded_release_date_start,
        excluded_release_date_end,
    ):
        self.calls.append(
            {
                "method": "random",
                "start_year": start_year,
                "end_year": end_year,
                "sample_size": sample_size,
                "min_vote_count": min_vote_count,
                "region": region,
                "excluded_tmdb_ids": set(excluded_tmdb_ids),
                "excluded_release_date_start": excluded_release_date_start,
                "excluded_release_date_end": excluded_release_date_end,
            }
        )
        return self.movies


class FakeProwlarrClient:
    def __init__(self, releases_by_tmdb_id, connection_responses=None):
        self.releases_by_tmdb_id = releases_by_tmdb_id
        self.connection_responses = list(connection_responses or [])
        self.calls = []
        self.connection_calls = 0
        self.response_indexes = {}

    def search_movie(self, movie, categories, limit):
        self.calls.append(
            {
                "movie": movie,
                "categories": categories,
                "limit": limit,
            }
        )
        response = self.releases_by_tmdb_id.get(movie.tmdb_id, [])
        if isinstance(response, tuple):
            response_index = self.response_indexes.get(movie.tmdb_id, 0)
            self.response_indexes[movie.tmdb_id] = response_index + 1
            response = response[min(response_index, len(response) - 1)]

        if isinstance(response, Exception):
            raise response

        return response

    def check_connection(self):
        self.connection_calls += 1
        if self.connection_responses:
            response = self.connection_responses.pop(0)
            if isinstance(response, Exception):
                raise response


class FakeAntSearcher:
    def __init__(self, responses_by_title):
        self.responses_by_title = responses_by_title
        self.calls = []

    def check_if_film_exists_on_ant(self, film_title):
        self.calls.append(film_title)
        return self.responses_by_title.get(film_title, [])


class FakeClock:
    def __init__(self):
        self.current_time = 0
        self.sleeps = []

    def monotonic(self):
        return self.current_time

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.current_time += seconds


def test_discovery_pipeline_reports_missing_work_and_potential_variants():
    movies = [
        TmdbMovie(1, "Missing Movie", "Missing Movie", 2026, "2026-05-01", "tt1"),
        TmdbMovie(2, "Variant Movie", "Variant Movie", 2026, "2026-05-02", "tt2"),
        TmdbMovie(3, "Duplicate Movie", "Duplicate Movie", 2026, "2026-05-03", "tt3"),
        TmdbMovie(4, "Banned Movie", "Banned Movie", 2026, "2026-05-04", "tt4"),
    ]
    releases_by_tmdb_id = {
        1: [
            make_release(
                "Missing.Movie.2026.1080p.WEB-DL.x264-GROUP",
                guid="missing-guid",
            )
        ],
        2: [
            make_release(
                "Variant.Movie.2026.1080p.WEB-DL.x264-GROUP",
                guid="variant-guid",
            )
        ],
        3: [
            make_release(
                "Duplicate.Movie.2026.1080p.WEB-DL.x264-GROUP",
                guid="duplicate-guid",
            )
        ],
        4: [
            make_release(
                "Banned.Movie.2026.1080p.WEB-DL.x264-YIFY",
                guid="banned-guid",
            )
        ],
    }
    ant_responses = {
        "Variant Movie": [
            {
                "guid": "ant-variant",
                "resolution": "720p",
                "codec": "H264",
                "media": "Web",
            }
        ],
        "Duplicate Movie": [
            {
                "guid": "ant-duplicate",
                "resolution": "1080p",
                "codec": "H264",
                "media": "Web",
            }
        ],
    }
    settings = make_settings()
    pipeline = DiscoveryPipeline(
        settings,
        tmdb_client=FakeTmdbClient(movies),
        prowlarr_client=FakeProwlarrClient(releases_by_tmdb_id),
        ant_searcher=FakeAntSearcher(ant_responses),
    )

    report_df = pipeline.run()

    assert list(report_df["ANT section"]) == [
        "Missing work",
        "Potential release variant",
    ]
    assert list(report_df["Movie title"]) == ["Missing Movie", "Variant Movie"]
    assert list(report_df["Guid"]) == ["missing-guid", "variant-guid"]
    assert report_df.loc[0, "Candidate status"] == "Available - missing from ANT"
    assert report_df.loc[1, "Candidate status"] == "Uploadable"
    assert "does not already exist" in report_df.loc[1, "Info"]


def test_discovery_pipeline_rolling_mode_uses_rolling_tmdb_path():
    tmdb_client = FakeTmdbClient([TmdbMovie(1, "Movie", "Movie", 2026, "", "")])
    pipeline = DiscoveryPipeline(
        make_settings(discovery_mode="rolling"),
        tmdb_client=tmdb_client,
        prowlarr_client=FakeProwlarrClient({}),
        ant_searcher=FakeAntSearcher({}),
    )

    pipeline.run()

    assert tmdb_client.calls == [
        {
            "lookback_days": 30,
            "lookahead_days": 7,
            "region": "US",
            "include_trending": True,
            "max_pages": 2,
        }
    ]


def test_discovery_pipeline_random_mode_skips_memory_and_appends_attempts(
    tmp_path,
):
    memory_file_path = tmp_path / "Discovery search history.csv"
    memory_file_path.write_text(
        ",".join(DISCOVERY_MEMORY_COLUMNS)
        + "\n1,tt1,Remembered Movie,2026,2026-05-01,2026-05-07T00:00:00+00:00,Already searched\n",
        encoding="utf-8",
    )
    remembered_movie = TmdbMovie(
        1, "Remembered Movie", "Remembered Movie", 2026, "2026-05-01", "tt1"
    )
    new_movie = TmdbMovie(
        2, "No Release Movie", "No Release Movie", 1985, "1985-05-01", "tt2"
    )
    tmdb_client = FakeTmdbClient([remembered_movie, new_movie])
    prowlarr_client = FakeProwlarrClient({})
    pipeline = DiscoveryPipeline(
        make_settings(
            discovery_mode="random",
            output_folder=tmp_path,
            tmdb_region="CA",
            tmdb_random_start_year=1970,
            tmdb_random_end_year=1990,
            tmdb_random_sample_size=5,
            tmdb_random_min_vote_count=25,
            discovery_memory_file=memory_file_path,
        ),
        tmdb_client=tmdb_client,
        prowlarr_client=prowlarr_client,
        ant_searcher=FakeAntSearcher({}),
    )

    report_df = pipeline.run()

    assert report_df.empty
    today = date.today()
    assert tmdb_client.calls == [
        {
            "method": "random",
            "start_year": 1970,
            "end_year": 1990,
            "sample_size": 5,
            "min_vote_count": 25,
            "region": "CA",
            "excluded_tmdb_ids": {1},
            "excluded_release_date_start": today - timedelta(days=30),
            "excluded_release_date_end": today + timedelta(days=7),
        }
    ]
    assert [call["movie"].tmdb_id for call in prowlarr_client.calls] == [2]
    memory_df = pd.read_csv(memory_file_path)
    assert list(memory_df["TMDb ID"]) == [1, 2]
    assert memory_df.loc[1, "IMDb ID"] == "tt2"
    assert memory_df.loc[1, "Movie title"] == "No Release Movie"
    assert memory_df.loc[1, "Movie year"] == 1985
    assert memory_df.loc[1, "Release date"] == "1985-05-01"
    assert memory_df.loc[1, "Outcome"] == "No Prowlarr releases"
    assert memory_df.loc[1, "Searched at"]


def test_discovery_pipeline_random_mode_creates_memory_file_on_first_write(tmp_path):
    memory_file_path = tmp_path / "new-history.csv"
    movie = TmdbMovie(
        10, "New Memory Movie", "New Memory Movie", 1977, "1977-05-01", "tt10"
    )
    pipeline = DiscoveryPipeline(
        make_settings(
            discovery_mode="random",
            output_folder=tmp_path,
            discovery_memory_file=memory_file_path,
        ),
        tmdb_client=FakeTmdbClient([movie]),
        prowlarr_client=FakeProwlarrClient({}),
        ant_searcher=FakeAntSearcher({}),
    )

    pipeline.run()

    memory_df = pd.read_csv(memory_file_path)
    assert list(memory_df.columns) == DISCOVERY_MEMORY_COLUMNS
    assert list(memory_df["TMDb ID"]) == [10]
    assert list(memory_df["Outcome"]) == ["No Prowlarr releases"]


def test_discovery_pipeline_random_mode_does_not_remember_prowlarr_outage(
    tmp_path,
    caplog,
):
    memory_file_path = tmp_path / "Discovery search history.csv"
    memory_file_path.write_text(
        ",".join(DISCOVERY_MEMORY_COLUMNS)
        + "\n1,tt1,Remembered Movie,2026,2026-05-01,2026-05-07T00:00:00+00:00,Already searched\n",
        encoding="utf-8",
    )
    remembered_movie = TmdbMovie(
        1, "Remembered Movie", "Remembered Movie", 2026, "2026-05-01", "tt1"
    )
    down_movie = TmdbMovie(
        2, "Down Movie", "Down Movie", 1985, "1985-05-01", "tt2"
    )
    prowlarr_client = FakeProwlarrClient(
        {
            2: RuntimeError(
                "Prowlarr request failed for /api/v1/search: 502 Bad Gateway"
            ),
        },
        connection_responses=[
            RuntimeError("Prowlarr request failed for /api/v1/system/status: 502"),
            RuntimeError("Prowlarr request failed for /api/v1/system/status: 502"),
            RuntimeError("Prowlarr request failed for /api/v1/system/status: 502"),
        ],
    )
    fake_clock = FakeClock()
    pipeline = DiscoveryPipeline(
        make_settings(
            discovery_mode="random",
            output_folder=tmp_path,
            discovery_memory_file=memory_file_path,
        ),
        tmdb_client=FakeTmdbClient([remembered_movie, down_movie]),
        prowlarr_client=prowlarr_client,
        ant_searcher=FakeAntSearcher({}),
        sleep_function=fake_clock.sleep,
        monotonic_function=fake_clock.monotonic,
        prowlarr_recovery_timeout_seconds=10,
        prowlarr_recovery_poll_interval_seconds=5,
    )
    caplog.set_level(logging.WARNING)

    with pytest.raises(DiscoveryRunInterrupted) as error:
        pipeline.run()

    assert str(error.value) == "Prowlarr did not recover while searching Down Movie"
    assert error.value.partial_report_df.empty
    assert [call["movie"].tmdb_id for call in prowlarr_client.calls] == [2]
    assert prowlarr_client.connection_calls == 3
    memory_df = pd.read_csv(memory_file_path)
    assert list(memory_df["TMDb ID"]) == [1]
    assert "Prowlarr did not recover within 10 seconds" in caplog.text


def test_discovery_pipeline_returns_empty_report_when_no_releases():
    pipeline = DiscoveryPipeline(
        make_settings(),
        tmdb_client=FakeTmdbClient([TmdbMovie(1, "Movie", "Movie", 2026, "", "")]),
        prowlarr_client=FakeProwlarrClient({}),
        ant_searcher=FakeAntSearcher({}),
    )

    report_df = pipeline.run()

    assert report_df.empty
    assert list(report_df.columns)


def test_discovery_pipeline_deduplicates_repeated_prowlarr_release_guid():
    movie = TmdbMovie(1, "Missing Movie", "Missing Movie", 2026, "2026-05-01", "tt1")
    release = make_release("Missing.Movie.2026.1080p.WEB-DL.x264-GROUP", "same-guid")
    pipeline = DiscoveryPipeline(
        make_settings(),
        tmdb_client=FakeTmdbClient([movie]),
        prowlarr_client=FakeProwlarrClient({1: [release, release]}),
        ant_searcher=FakeAntSearcher({}),
    )

    report_df = pipeline.run()

    assert list(report_df["Guid"]) == ["same-guid"]


def test_discovery_pipeline_filters_disallowed_releases_before_ant_search():
    movies = [
        TmdbMovie(1, "Mixed Movie", "Mixed Movie", 2026, "2026-05-01", "tt1"),
        TmdbMovie(2, "Filtered Movie", "Filtered Movie", 2026, "2026-05-02", "tt2"),
    ]
    ant_searcher = FakeAntSearcher({})
    pipeline = DiscoveryPipeline(
        make_settings(),
        tmdb_client=FakeTmdbClient(movies),
        prowlarr_client=FakeProwlarrClient(
            {
                1: [
                    make_release(
                        "Mixed.Movie.2026.1080p.CAM.x264-GROUP",
                        "cam-guid",
                    ),
                    make_release(
                        "Mixed.Movie.2026.1080p.TELESYNC.x264-GROUP",
                        "telesync-guid",
                    ),
                    make_release(
                        "Mixed.Movie.2026.Sample.1080p.WEB-DL.x264-GROUP",
                        "sample-guid",
                    ),
                    make_release(
                        "Mixed.Movie.2026.1080p.WEB-DL.x264-SM737",
                        "banned-group-guid",
                    ),
                    make_release(
                        "Mixed.Movie.2026.1080p.WEB-DL.x264-GROUP",
                        "allowed-guid",
                    ),
                ],
                2: [
                    make_release(
                        "Filtered.Movie.2026.1080p.TELESYNC.x264-GROUP",
                        "filtered-telesync-guid",
                    ),
                    make_release(
                        "Filtered.Movie.2026.1080p.WEB-DL.x264-YIFY",
                        "filtered-banned-group-guid",
                    ),
                ],
            }
        ),
        ant_searcher=ant_searcher,
    )

    report_df = pipeline.run()

    assert list(report_df["Guid"]) == ["allowed-guid"]
    assert ant_searcher.calls == ["Mixed Movie"]


def test_discovery_pipeline_recovers_after_prowlarr_search_failure(caplog):
    movies = [
        TmdbMovie(1, "First Movie", "First Movie", 2026, "2026-05-01", "tt1"),
        TmdbMovie(2, "Recovered Movie", "Recovered Movie", 2026, "2026-05-02", "tt2"),
        TmdbMovie(3, "Third Movie", "Third Movie", 2026, "2026-05-03", "tt3"),
    ]
    prowlarr_client = FakeProwlarrClient(
        {
            1: [make_release("First.Movie.2026.1080p.WEB-DL.x264-GROUP", "first-guid")],
            2: (
                RuntimeError(
                    "Prowlarr request failed for /api/v1/search: 502 Bad Gateway"
                ),
                [
                    make_release(
                        "Recovered.Movie.2026.1080p.WEB-DL.x264-GROUP",
                        "recovered-guid",
                    )
                ],
            ),
            3: [make_release("Third.Movie.2026.1080p.WEB-DL.x264-GROUP", "third-guid")],
        }
    )
    fake_clock = FakeClock()
    pipeline = DiscoveryPipeline(
        make_settings(),
        tmdb_client=FakeTmdbClient(movies),
        prowlarr_client=prowlarr_client,
        ant_searcher=FakeAntSearcher({}),
        sleep_function=fake_clock.sleep,
        monotonic_function=fake_clock.monotonic,
    )
    caplog.set_level(logging.WARNING)

    report_df = pipeline.run()

    assert list(report_df["Movie title"]) == [
        "First Movie",
        "Recovered Movie",
        "Third Movie",
    ]
    assert list(report_df["Guid"]) == ["first-guid", "recovered-guid", "third-guid"]
    assert [call["movie"].title for call in prowlarr_client.calls] == [
        "First Movie",
        "Recovered Movie",
        "Recovered Movie",
        "Third Movie",
    ]
    assert prowlarr_client.connection_calls == 1
    assert fake_clock.sleeps == [30]
    assert "Prowlarr search failed for Recovered Movie" in caplog.text
    assert "502 Bad Gateway" in caplog.text


def test_discovery_pipeline_stops_with_partial_report_after_prowlarr_recovery_timeout(
    caplog,
):
    movies = [
        TmdbMovie(1, "First Movie", "First Movie", 2026, "2026-05-01", "tt1"),
        TmdbMovie(2, "Down Movie", "Down Movie", 2026, "2026-05-02", "tt2"),
        TmdbMovie(3, "Third Movie", "Third Movie", 2026, "2026-05-03", "tt3"),
    ]
    prowlarr_client = FakeProwlarrClient(
        {
            1: [make_release("First.Movie.2026.1080p.WEB-DL.x264-GROUP", "first-guid")],
            2: RuntimeError(
                "Prowlarr request failed for /api/v1/search: 502 Bad Gateway"
            ),
            3: [make_release("Third.Movie.2026.1080p.WEB-DL.x264-GROUP", "third-guid")],
        },
        connection_responses=[
            RuntimeError("Prowlarr request failed for /api/v1/system/status: 502"),
            RuntimeError("Prowlarr request failed for /api/v1/system/status: 502"),
            RuntimeError("Prowlarr request failed for /api/v1/system/status: 502"),
        ],
    )
    fake_clock = FakeClock()
    pipeline = DiscoveryPipeline(
        make_settings(),
        tmdb_client=FakeTmdbClient(movies),
        prowlarr_client=prowlarr_client,
        ant_searcher=FakeAntSearcher({}),
        sleep_function=fake_clock.sleep,
        monotonic_function=fake_clock.monotonic,
        prowlarr_recovery_timeout_seconds=10,
        prowlarr_recovery_poll_interval_seconds=5,
    )
    caplog.set_level(logging.WARNING)

    with pytest.raises(DiscoveryRunInterrupted) as error:
        pipeline.run()

    assert str(error.value) == "Prowlarr did not recover while searching Down Movie"
    assert list(error.value.partial_report_df["Movie title"]) == ["First Movie"]
    assert list(error.value.partial_report_df["Guid"]) == ["first-guid"]
    assert [call["movie"].title for call in prowlarr_client.calls] == [
        "First Movie",
        "Down Movie",
    ]
    assert prowlarr_client.connection_calls == 3
    assert fake_clock.sleeps == [30, 5, 5]
    assert "Prowlarr did not recover within 10 seconds" in caplog.text


def make_settings(**overrides):
    values = {
        "ant_api_key": "ant_key",
        "tmdb_bearer_token": "tmdb_token",
        "prowlarr_url": "http://localhost:9696",
        "prowlarr_api_key": "prowlarr_key",
        "output_folder": Path("."),
        "tmdb_lookback_days": 30,
        "tmdb_lookahead_days": 7,
        "tmdb_region": "US",
        "tmdb_include_trending": True,
        "tmdb_max_pages": 2,
        "prowlarr_movie_categories": (2000,),
        "prowlarr_result_limit": 25,
    }
    values.update(overrides)
    return DiscoverySettings(**values)


def make_release(title, guid):
    return ProwlarrRelease(
        guid=guid,
        title=title,
        indexer="Indexer",
        size_bytes=1073741824,
        seeders=5,
        leechers=1,
        publish_date="2026-05-07T00:00:00Z",
        comment_url="https://example.test/comment",
        download_url="",
        info_url="https://example.test/info",
        magnet_url="",
        tmdb_id=None,
        imdb_id="",
        parsed=parse_release_title(title),
    )
