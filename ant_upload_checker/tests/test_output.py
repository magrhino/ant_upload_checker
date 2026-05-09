import pandas as pd
import pytest

from ant_upload_checker.output import write_dataframe_to_csv


def test_write_dataframe_to_csv_overwrites_existing_file(tmp_path):
    output_file = tmp_path / "report.csv"
    output_file.write_text("old content", encoding="utf-8")

    write_dataframe_to_csv(
        pd.DataFrame({"Movie title": ["New Movie"]}), tmp_path, "report.csv"
    )

    output_text = output_file.read_text(encoding="utf-8-sig")
    assert "New Movie" in output_text
    assert "old content" not in output_text


def test_write_dataframe_to_csv_rejects_output_folder_that_is_file(tmp_path):
    output_path = tmp_path / "output"
    output_path.write_text("not a directory", encoding="utf-8")

    with pytest.raises(RuntimeError, match="exists but is not a directory"):
        write_dataframe_to_csv(
            pd.DataFrame({"Movie title": ["New Movie"]}),
            output_path,
            "report.csv",
        )
