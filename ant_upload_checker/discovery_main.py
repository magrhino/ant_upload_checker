import logging

from ant_upload_checker import setup_functions
from ant_upload_checker.discovery_config import DiscoverySettings
from ant_upload_checker.discovery_pipeline import DiscoveryPipeline
from ant_upload_checker.output import write_discovery_report_to_csv


def main():
    setup_functions.setup_logging()
    logging.info("Starting ANT discovery checker...")

    settings = DiscoverySettings.from_env_file()
    discovery_pipeline = DiscoveryPipeline(settings)
    discovery_report_df = discovery_pipeline.run()

    write_discovery_report_to_csv(discovery_report_df, settings.output_folder)

    logging.info("\nScript has ended")


if __name__ == "__main__":
    main()
