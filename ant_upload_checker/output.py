from pathlib import Path
import logging
import pandas as pd


def write_film_list_to_csv(output_df: pd.DataFrame, output_folder: Path) -> None:
    write_dataframe_to_csv(output_df, output_folder, "Film list.csv")


def write_discovery_report_to_csv(output_df: pd.DataFrame, output_folder: Path) -> None:
    write_dataframe_to_csv(output_df, output_folder, "Available works not on ANT.csv")


def write_dataframe_to_csv(
    output_df: pd.DataFrame, output_folder: Path, output_file_name: str
) -> None:
    if not output_df.empty:
        output_file_path = Path(output_folder).joinpath(output_file_name)

        parent_directory = output_file_path.parents[0]
        try:
            parent_directory.mkdir(parents=True, exist_ok=True)
        except FileExistsError as err:
            raise RuntimeError(
                f"Output path '{parent_directory}' exists but is not a directory"
            ) from err
        except OSError as err:
            raise RuntimeError(
                f"Could not create output directory '{parent_directory}': {err}"
            ) from err

        if not parent_directory.is_dir():
            raise RuntimeError(
                f"Output path '{parent_directory}' exists but is not a directory"
            )

        logging.info("Writing list of films to %s...", output_file_path)

        try:
            output_df.to_csv(output_file_path, index=False, encoding="utf-8-sig")
        except OSError as err:
            raise RuntimeError(
                f"Could not write output file '{output_file_path}': {err}"
            ) from err
    else:
        logging.warning("\nThe film list is empty, no file is being created.")
