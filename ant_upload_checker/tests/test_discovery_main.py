import logging
from pathlib import Path

import pandas as pd
import pytest

from ant_upload_checker import discovery_main
from ant_upload_checker.discovery_config import DiscoverySettings
from ant_upload_checker.discovery_pipeline import DiscoveryRunInterrupted


def test_discovery_main_writes_partial_report_after_interruption(
    tmp_path, monkeypatch, caplog
):
    settings = make_settings(tmp_path)
    partial_report_df = pd.DataFrame(
        {
            "Movie title": ["Partial Movie"],
            "Guid": ["partial-guid"],
        }
    )

    class FakePreflight:
        def __init__(self, discovery_settings):
            self.discovery_settings = discovery_settings

        def run(self):
            return None

    class FakePipeline:
        def __init__(self, discovery_settings):
            self.discovery_settings = discovery_settings

        def run(self):
            raise DiscoveryRunInterrupted(
                "Prowlarr did not recover while searching Down Movie",
                partial_report_df,
            )

    monkeypatch.setattr(discovery_main.setup_functions, "setup_logging", lambda: None)
    monkeypatch.setattr(
        discovery_main.DiscoverySettings,
        "from_env_file",
        staticmethod(lambda: settings),
    )
    monkeypatch.setattr(discovery_main, "DiscoveryPreflight", FakePreflight)
    monkeypatch.setattr(discovery_main, "DiscoveryPipeline", FakePipeline)
    caplog.set_level(logging.WARNING)

    with pytest.raises(SystemExit) as error:
        discovery_main.main()

    assert error.value.code == 1
    output_file = tmp_path / "Available works not on ANT.csv"
    assert output_file.exists()
    output_df = pd.read_csv(output_file)
    assert list(output_df["Movie title"]) == ["Partial Movie"]
    assert "Writing incomplete discovery report with 1 rows" in caplog.text


def make_settings(output_folder: Path) -> DiscoverySettings:
    return DiscoverySettings(
        ant_api_key="ant_key",
        tmdb_bearer_token="tmdb_token",
        prowlarr_url="http://localhost:9696",
        prowlarr_api_key="prowlarr_key",
        output_folder=output_folder,
        tmdb_lookback_days=30,
        tmdb_lookahead_days=7,
        tmdb_region="US",
        tmdb_include_trending=True,
        tmdb_max_pages=2,
        prowlarr_movie_categories=(2000,),
        prowlarr_result_limit=25,
    )
