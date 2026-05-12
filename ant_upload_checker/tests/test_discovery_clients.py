from datetime import date

import pytest
import requests

from ant_upload_checker.discovery_clients import (
    ProwlarrClient,
    TmdbClient,
    TmdbMovie,
    imdb_title_url,
    normalize_imdb_id,
    parse_release_title,
    tmdb_movie_url,
)


class FakeResponse:
    def __init__(self, response_json):
        self.response_json = response_json

    def raise_for_status(self):
        return None

    def json(self):
        return self.response_json


class FakeFailedResponse:
    status_code = 401
    reason = "Unauthorized"

    def raise_for_status(self):
        raise requests.exceptions.HTTPError(
            "401 Client Error: Unauthorized for url: https://example.test/?api_key=secret",
            response=self,
        )


class FakeJsonFailedResponse(FakeFailedResponse):
    def json(self):
        return {"status_message": "Invalid API key"}


class FakeSession:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def get(self, url, params=None, headers=None, timeout=None):
        self.calls.append(
            {
                "url": url,
                "params": params,
                "headers": headers,
                "timeout": timeout,
            }
        )
        return self.responses.pop(0)


class FakeRandom:
    def __init__(self, values):
        self.values = list(values)
        self.calls = []

    def randint(self, start, end):
        self.calls.append((start, end))
        return self.values.pop(0)


def test_tmdb_client_get_rolling_movies_paginates_merges_and_dedupes():
    session = FakeSession(
        [
            FakeResponse(
                {
                    "total_pages": 2,
                    "results": [
                        {
                            "id": 1,
                            "title": "First Movie",
                            "original_title": "First Original",
                            "release_date": "2026-04-01",
                        }
                    ],
                }
            ),
            FakeResponse(
                {
                    "results": [
                        {
                            "id": 2,
                            "title": "Second Movie",
                            "release_date": "2026-04-02",
                        }
                    ],
                }
            ),
            FakeResponse(
                {
                    "total_pages": 1,
                    "results": [
                        {
                            "id": 2,
                            "title": "Second Movie",
                            "release_date": "2026-04-02",
                        },
                        {
                            "id": 3,
                            "title": "Trending Movie",
                            "release_date": "2026-04-03",
                        },
                    ],
                }
            ),
            FakeResponse({"imdb_id": "tt0000001"}),
            FakeResponse({"imdb_id": "tt0000002"}),
            FakeResponse({"imdb_id": "tt0000003"}),
        ]
    )
    client = TmdbClient("tmdb_token", session=session)

    movies = client.get_rolling_movies(
        lookback_days=30,
        lookahead_days=7,
        region="US",
        include_trending=True,
        max_pages=2,
        today=date(2026, 5, 7),
    )

    assert [movie.tmdb_id for movie in movies] == [1, 2, 3]
    assert movies[0].title == "First Movie"
    assert movies[0].original_title == "First Original"
    assert movies[0].year == 2026
    assert movies[0].imdb_id == "tt0000001"
    assert session.calls[0]["params"]["primary_release_date.gte"] == "2026-04-07"
    assert session.calls[0]["params"]["primary_release_date.lte"] == "2026-05-14"
    assert session.calls[0]["headers"]["Authorization"] == "Bearer tmdb_token"
    assert session.calls[2]["url"].endswith("/trending/movie/week")


def test_tmdb_client_get_random_movies_samples_pages_filters_and_dedupes():
    session = FakeSession(
        [
            FakeResponse(
                {
                    "total_pages": 3,
                    "results": [
                        {
                            "id": 99,
                            "title": "Ignored First Page",
                            "release_date": "1991-01-01",
                        }
                    ],
                }
            ),
            FakeResponse(
                {
                    "results": [
                        {
                            "id": 11,
                            "title": "Remembered Movie",
                            "release_date": "1991-02-01",
                        },
                        {
                            "id": 12,
                            "title": "Adult Movie",
                            "release_date": "1991-03-01",
                            "adult": True,
                        },
                        {
                            "id": 13,
                            "title": "Video Movie",
                            "release_date": "1991-04-01",
                            "video": True,
                        },
                        {
                            "id": 16,
                            "title": "Rolling Window Movie",
                            "release_date": "1991-04-15",
                        },
                        {
                            "id": 14,
                            "title": "Random Movie",
                            "original_title": "Random Original",
                            "release_date": "1991-05-01",
                        },
                    ]
                }
            ),
            FakeResponse({"imdb_id": "tt0000014"}),
            FakeResponse(
                {
                    "total_pages": 1,
                    "results": [
                        {
                            "id": 14,
                            "title": "Random Movie",
                            "release_date": "1991-05-01",
                        },
                        {
                            "id": 15,
                            "title": "Second Random Movie",
                            "release_date": "1990-06-01",
                        },
                    ],
                }
            ),
            FakeResponse({"imdb_id": "tt0000015"}),
        ]
    )
    random_source = FakeRandom([1991, 2, 1990, 1])
    client = TmdbClient("tmdb_token", session=session)

    movies = client.get_random_movies(
        start_year=1990,
        end_year=1991,
        sample_size=2,
        min_vote_count=10,
        region="GB",
        excluded_tmdb_ids={11},
        random_generator=random_source,
        excluded_release_date_start=date(1991, 4, 1),
        excluded_release_date_end=date(1991, 4, 30),
    )

    assert [movie.tmdb_id for movie in movies] == [14, 15]
    assert movies[0].original_title == "Random Original"
    assert movies[0].year == 1991
    assert [movie.imdb_id for movie in movies] == ["tt0000014", "tt0000015"]
    assert random_source.calls == [(1990, 1991), (1, 3), (1990, 1991), (1, 1)]
    assert session.calls[0]["params"] == {
        "include_adult": "false",
        "include_video": "false",
        "language": "en-US",
        "primary_release_year": 1991,
        "region": "GB",
        "sort_by": "popularity.desc",
        "vote_count.gte": 10,
        "page": 1,
    }
    assert session.calls[1]["params"]["page"] == 2
    assert session.calls[3]["params"]["primary_release_year"] == 1990
    assert session.calls[2]["url"].endswith("/movie/14/external_ids")
    assert session.calls[4]["url"].endswith("/movie/15/external_ids")


def test_tmdb_client_does_not_duplicate_bearer_prefix():
    client = TmdbClient("Bearer tmdb_token")

    assert client.headers["Authorization"] == "Bearer tmdb_token"


def test_tmdb_client_check_connection_uses_configuration_endpoint():
    session = FakeSession([FakeResponse({"images": {}})])
    client = TmdbClient("tmdb_token", session=session)

    client.check_connection()

    assert session.calls[0]["url"].endswith("/configuration")
    assert session.calls[0]["headers"]["Authorization"] == "Bearer tmdb_token"


def test_tmdb_client_find_movie_ids_by_imdb_id_uses_movie_results_only():
    session = FakeSession(
        [
            FakeResponse(
                {
                    "movie_results": [{"id": 100}, {"id": "101"}, {"id": None}],
                    "tv_results": [{"id": 200}],
                    "person_results": [{"id": 300}],
                }
            )
        ]
    )
    client = TmdbClient("tmdb_token", session=session)

    movie_ids = client.find_movie_ids_by_imdb_id(123456)

    assert movie_ids == {100, 101}
    assert session.calls[0]["url"].endswith("/find/tt0123456")
    assert session.calls[0]["params"] == {"external_source": "imdb_id"}


def test_tmdb_client_error_message_omits_request_url():
    session = FakeSession([FakeFailedResponse()])
    client = TmdbClient("tmdb_token", session=session)

    with pytest.raises(RuntimeError) as error:
        client.check_connection()

    assert str(error.value) == "TMDb request failed for /configuration: 401 Unauthorized"
    assert "secret" not in str(error.value)
    assert "example.test" not in str(error.value)


def test_tmdb_client_error_message_includes_response_message():
    session = FakeSession([FakeJsonFailedResponse()])
    client = TmdbClient("tmdb_token", session=session)

    with pytest.raises(RuntimeError) as error:
        client.check_connection()

    assert (
        str(error.value)
        == "TMDb request failed for /configuration: 401 Unauthorized (Invalid API key)"
    )


def test_prowlarr_client_search_movie_filters_to_verified_linked_results():
    session = FakeSession(
        [
            FakeResponse(
                [
                    {
                        "guid": "guid-tmdb",
                        "title": "Unparsed title",
                        "tmdbId": 100,
                        "indexer": "Indexer",
                        "downloadUrl": "https://example.test/download",
                    },
                    {
                        "guid": "guid-imdb",
                        "title": "Different.Title.2026.1080p.WEB-DL.x264-GROUP",
                        "imdbId": 123456,
                        "indexer": "Indexer",
                    },
                    {
                        "guid": "guid-zero-tmdb-imdb",
                        "title": "Zero.TMDb.Movie.2026.1080p.WEB-DL.x264-GROUP",
                        "tmdbId": 0,
                        "imdbId": 123456,
                        "indexer": "Indexer",
                    },
                    {
                        "guid": "guid-wrong-tmdb",
                        "title": "Test.Movie.2026.2160p.BluRay.x265-TEAM",
                        "tmdbId": 999,
                        "indexer": "Indexer",
                    },
                    {
                        "guid": "guid-wrong-imdb",
                        "title": "Test.Movie.2026.2160p.BluRay.x265-TEAM",
                        "imdbId": "tt9999999",
                        "indexer": "Indexer",
                    },
                    {
                        "guid": "guid-zero-tmdb-wrong-imdb",
                        "title": "Wrong.Zero.TMDb.Movie.2026.1080p.WEB-DL.x264-GROUP",
                        "tmdbId": "0",
                        "imdbId": "tt9999999",
                        "indexer": "Indexer",
                    },
                    {
                        "guid": "guid-title-year-only",
                        "title": "Test.Movie.2026.2160p.BluRay.x265-TEAM",
                        "indexer": "Indexer",
                        "size": 2147483648,
                        "seeders": 10,
                        "publishDate": "2026-05-07T00:00:00Z",
                    },
                    {
                        "guid": "",
                        "title": "Test.Movie.2026.1080p.WEB-DL.x264-GROUP",
                        "indexer": "Indexer",
                    },
                    {
                        "guid": "guid-mismatch",
                        "title": "Another.Movie.2026.1080p.WEB-DL.x264-GROUP",
                        "indexer": "Indexer",
                    },
                ]
            )
        ]
    )
    client = ProwlarrClient("http://localhost:9696", "prowlarr_key", session=session)
    movie = TmdbMovie(
        tmdb_id=100,
        title="Test Movie",
        original_title="Test Movie",
        year=2026,
        release_date="2026-05-01",
        imdb_id="tt0123456",
    )

    releases = client.search_movie(
        movie,
        categories=(2000, 2040),
        limit=25,
        tmdb_ids_by_imdb_id=lambda imdb_id: (
            {100} if imdb_id == "tt0123456" else {999}
        ),
    )

    assert [release.guid for release in releases] == [
        "guid-tmdb",
        "guid-imdb",
        "guid-zero-tmdb-imdb",
    ]
    assert releases[2].tmdb_id is None
    assert ("categories", 2000) in session.calls[0]["params"]
    assert ("categories", 2040) in session.calls[0]["params"]
    assert session.calls[0]["headers"]["X-Api-Key"] == "prowlarr_key"


def test_prowlarr_client_keeps_imdb_only_results_for_pipeline_verification():
    session = FakeSession(
        [
            FakeResponse(
                [
                    {
                        "guid": "guid-imdb",
                        "title": "Test.Movie.2026.1080p.WEB-DL.x264-GROUP",
                        "imdbId": 123456,
                        "indexer": "Indexer",
                    }
                ]
            )
        ]
    )
    client = ProwlarrClient("http://localhost:9696", "prowlarr_key", session=session)
    movie = TmdbMovie(
        tmdb_id=100,
        title="Test Movie",
        original_title="Test Movie",
        year=2026,
        release_date="2026-05-01",
        imdb_id="tt0123456",
    )

    releases = client.search_movie(movie, categories=(2000,), limit=25)

    assert [release.guid for release in releases] == ["guid-imdb"]
    assert releases[0].imdb_id == "tt0123456"


def test_prowlarr_client_check_connection_uses_system_status_endpoint():
    session = FakeSession([FakeResponse({"version": "1.0.0"})])
    client = ProwlarrClient("http://localhost:9696", "prowlarr_key", session=session)

    client.check_connection()

    assert session.calls[0]["url"].endswith("/api/v1/system/status")
    assert session.calls[0]["headers"]["X-Api-Key"] == "prowlarr_key"


def test_parse_release_title_and_normalize_imdb_id():
    parsed = parse_release_title(
        "Example.Movie.2026.1080p.Ultra.HD.BluRay.x264-GROUP"
    )

    assert parsed.title == "Example Movie"
    assert parsed.year == 2026
    assert parsed.resolution == "1080p"
    assert parsed.codec == "H264"
    assert parsed.source == "Blu-ray"
    assert parsed.release_group == "group"
    assert normalize_imdb_id("tt0123456") == "tt0123456"
    assert normalize_imdb_id(123456) == "tt0123456"
    assert normalize_imdb_id("nm0123456") == ""


def test_tmdb_and_imdb_url_helpers_use_plain_urls():
    assert tmdb_movie_url(100) == "https://www.themoviedb.org/movie/100"
    assert imdb_title_url("tt0123456") == "https://www.imdb.com/title/tt0123456/"
    assert tmdb_movie_url("") == ""
    assert imdb_title_url("") == ""
