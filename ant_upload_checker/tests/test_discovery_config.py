from pathlib import Path

import pytest

from ant_upload_checker.discovery_config import DiscoverySettings


def test_discovery_settings_from_mapping_uses_defaults():
    settings = DiscoverySettings.from_mapping(
        {
            "API_KEY": "ant_key",
            "TMDB_BEARER_TOKEN": "tmdb_token",
            "PROWLARR_URL": "http://localhost:9696/",
            "PROWLARR_API_KEY": "prowlarr_key",
            "OUTPUT_FOLDER": ".",
        }
    )

    assert settings.ant_api_key == "ant_key"
    assert settings.tmdb_bearer_token == "tmdb_token"
    assert settings.prowlarr_url == "http://localhost:9696"
    assert settings.prowlarr_api_key == "prowlarr_key"
    assert settings.output_folder == Path(".").resolve()
    assert settings.tmdb_lookback_days == 90
    assert settings.tmdb_lookahead_days == 0
    assert settings.tmdb_region == "US"
    assert settings.tmdb_include_trending is True
    assert settings.tmdb_max_pages == 10
    assert settings.prowlarr_movie_categories == (2000,)
    assert settings.prowlarr_result_limit == 50


def test_discovery_settings_from_mapping_parses_optional_values():
    settings = DiscoverySettings.from_mapping(
        {
            "API_KEY": "ant_key",
            "TMDB_BEARER_TOKEN": "tmdb_token",
            "PROWLARR_URL": "http://localhost:9696",
            "PROWLARR_API_KEY": "prowlarr_key",
            "OUTPUT_FOLDER": ".",
            "TMDB_LOOKBACK_DAYS": "30",
            "TMDB_LOOKAHEAD_DAYS": "7",
            "TMDB_REGION": "GB",
            "TMDB_INCLUDE_TRENDING": "false",
            "TMDB_MAX_PAGES": "2",
            "PROWLARR_MOVIE_CATEGORIES": "2000,2040",
            "PROWLARR_RESULT_LIMIT": "25",
        }
    )

    assert settings.tmdb_lookback_days == 30
    assert settings.tmdb_lookahead_days == 7
    assert settings.tmdb_region == "GB"
    assert settings.tmdb_include_trending is False
    assert settings.tmdb_max_pages == 2
    assert settings.prowlarr_movie_categories == (2000, 2040)
    assert settings.prowlarr_result_limit == 25


def test_discovery_settings_from_mapping_strips_required_values():
    settings = DiscoverySettings.from_mapping(
        {
            "API_KEY": " ant_key ",
            "TMDB_BEARER_TOKEN": " tmdb_token ",
            "PROWLARR_URL": " http://localhost:9696/ ",
            "PROWLARR_API_KEY": " prowlarr_key ",
            "OUTPUT_FOLDER": " . ",
            "TMDB_REGION": "",
        }
    )

    assert settings.ant_api_key == "ant_key"
    assert settings.tmdb_bearer_token == "tmdb_token"
    assert settings.prowlarr_url == "http://localhost:9696"
    assert settings.prowlarr_api_key == "prowlarr_key"
    assert settings.output_folder == Path(".").resolve()
    assert settings.tmdb_region == "US"


def test_discovery_settings_from_mapping_requires_discovery_settings():
    with pytest.raises(ValueError, match="TMDB_BEARER_TOKEN,PROWLARR_URL"):
        DiscoverySettings.from_mapping(
            {
                "API_KEY": "ant_key",
                "PROWLARR_API_KEY": "prowlarr_key",
                "OUTPUT_FOLDER": ".",
            }
        )


def test_discovery_settings_from_mapping_rejects_invalid_bool():
    with pytest.raises(ValueError, match="TMDB_INCLUDE_TRENDING must be true or false"):
        DiscoverySettings.from_mapping(
            {
                "API_KEY": "ant_key",
                "TMDB_BEARER_TOKEN": "tmdb_token",
                "PROWLARR_URL": "http://localhost:9696",
                "PROWLARR_API_KEY": "prowlarr_key",
                "OUTPUT_FOLDER": ".",
                "TMDB_INCLUDE_TRENDING": "sometimes",
            }
        )


def test_discovery_settings_from_env_file_merges_environment_values(
    tmp_path, monkeypatch
):
    env_file_path = tmp_path / ".env"
    env_file_path.write_text(
        "\n".join(
            [
                "API_KEY=file_ant_key",
                "TMDB_BEARER_TOKEN=file_tmdb_token",
                "PROWLARR_URL=http://file-prowlarr:9696",
                "PROWLARR_API_KEY=file_prowlarr_key",
                "OUTPUT_FOLDER=.",
            ]
        )
    )
    monkeypatch.setenv("PROWLARR_URL", "http://env-prowlarr:9696")
    monkeypatch.setenv("PROWLARR_API_KEY", "env_prowlarr_key")

    settings = DiscoverySettings.from_env_file(env_file_path)

    assert settings.ant_api_key == "file_ant_key"
    assert settings.tmdb_bearer_token == "file_tmdb_token"
    assert settings.prowlarr_url == "http://env-prowlarr:9696"
    assert settings.prowlarr_api_key == "env_prowlarr_key"
