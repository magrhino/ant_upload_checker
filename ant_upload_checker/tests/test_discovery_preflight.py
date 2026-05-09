from pathlib import Path
import logging

import pytest

from ant_upload_checker.discovery_config import DiscoverySettings
from ant_upload_checker.discovery_preflight import DiscoveryPreflight


TMDB_READ_TOKEN = "eyJhbGciOiJIUzI1NiJ9.eyJzY29wZXMiOlsiYXBpX3JlYWQiXX0.signature"


class FakeConnectionClient:
    def __init__(self, error=None):
        self.error = error
        self.calls = 0

    def check_connection(self):
        self.calls += 1
        if self.error:
            raise self.error


def test_discovery_preflight_checks_env_services_and_output(tmp_path, caplog):
    caplog.set_level(logging.INFO)
    tmdb_client = FakeConnectionClient()
    prowlarr_client = FakeConnectionClient()
    ant_searcher = FakeConnectionClient()
    preflight = DiscoveryPreflight(
        make_settings(tmp_path),
        tmdb_client=tmdb_client,
        prowlarr_client=prowlarr_client,
        ant_searcher=ant_searcher,
    )

    preflight.run()

    assert "API_KEY: OK - set (length 7)" in caplog.text
    assert "TMDB_BEARER_TOKEN: OK - set (length 62, api_read scope)" in caplog.text
    assert "OUTPUT_FOLDER write test: OK - folder is writable" in caplog.text
    assert "ANT API: OK - credentials accepted" in caplog.text
    assert "TMDb API: OK - credentials accepted" in caplog.text
    assert "Prowlarr API: OK - credentials accepted" in caplog.text
    assert tmdb_client.calls == 1
    assert prowlarr_client.calls == 1
    assert ant_searcher.calls == 1
    assert not (tmp_path / ".ant_upload_checker_write_test").exists()


def test_discovery_preflight_reports_all_service_failures(tmp_path):
    preflight = DiscoveryPreflight(
        make_settings(tmp_path),
        tmdb_client=FakeConnectionClient(RuntimeError("TMDb rejected token")),
        prowlarr_client=FakeConnectionClient(RuntimeError("Prowlarr rejected key")),
        ant_searcher=FakeConnectionClient(RuntimeError("ANT rejected key")),
    )

    with pytest.raises(RuntimeError) as error:
        preflight.run()

    error_message = str(error.value)
    assert "- ANT API: ANT rejected key" in error_message
    assert "- TMDb API: TMDb rejected token" in error_message
    assert "- Prowlarr API: Prowlarr rejected key" in error_message


def test_discovery_preflight_skips_service_when_env_value_is_placeholder(tmp_path):
    ant_searcher = FakeConnectionClient()
    preflight = DiscoveryPreflight(
        make_settings(tmp_path, ant_api_key="your_ant_api_key"),
        tmdb_client=FakeConnectionClient(),
        prowlarr_client=FakeConnectionClient(),
        ant_searcher=ant_searcher,
    )

    with pytest.raises(RuntimeError) as error:
        preflight.run()

    assert "API_KEY: still contains the template placeholder value" in str(error.value)
    assert "ANT API: skipped because API_KEY did not pass validation" in str(error.value)
    assert ant_searcher.calls == 0


def test_discovery_preflight_rejects_tmdb_v3_api_key_shape(tmp_path):
    tmdb_client = FakeConnectionClient()
    preflight = DiscoveryPreflight(
        make_settings(tmp_path, tmdb_bearer_token="abcdef1234567890abcdef1234567890"),
        tmdb_client=tmdb_client,
        prowlarr_client=FakeConnectionClient(),
        ant_searcher=FakeConnectionClient(),
    )

    with pytest.raises(RuntimeError) as error:
        preflight.run()

    assert (
        "TMDB_BEARER_TOKEN: looks like a TMDb API key; use the API Read Access Token"
        in str(error.value)
    )
    assert "TMDb API: skipped because TMDB_BEARER_TOKEN did not pass validation" in str(
        error.value
    )
    assert tmdb_client.calls == 0


def test_discovery_preflight_rejects_tmdb_jwt_without_api_read_scope(tmp_path):
    tmdb_client = FakeConnectionClient()
    preflight = DiscoveryPreflight(
        make_settings(
            tmp_path,
            tmdb_bearer_token=(
                "eyJhbGciOiJIUzI1NiJ9."
                "eyJzY29wZXMiOlsib3RoZXJfc2NvcGUiXX0."
                "signature"
            ),
        ),
        tmdb_client=tmdb_client,
        prowlarr_client=FakeConnectionClient(),
        ant_searcher=FakeConnectionClient(),
    )

    with pytest.raises(RuntimeError) as error:
        preflight.run()

    assert "TMDB_BEARER_TOKEN: JWT payload does not include the api_read scope" in str(
        error.value
    )
    assert tmdb_client.calls == 0


def make_settings(
    tmp_path: Path,
    ant_api_key: str = "ant_key",
    tmdb_bearer_token: str = TMDB_READ_TOKEN,
) -> DiscoverySettings:
    return DiscoverySettings(
        ant_api_key=ant_api_key,
        tmdb_bearer_token=tmdb_bearer_token,
        prowlarr_url="http://localhost:9696",
        prowlarr_api_key="prowlarr_key",
        output_folder=tmp_path,
        tmdb_lookback_days=30,
        tmdb_lookahead_days=7,
        tmdb_region="US",
        tmdb_include_trending=True,
        tmdb_max_pages=2,
        prowlarr_movie_categories=(2000,),
        prowlarr_result_limit=25,
    )
