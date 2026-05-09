import logging

from ant_upload_checker import setup_functions
from ant_upload_checker.discovery_config import DiscoverySettings
from ant_upload_checker.discovery_pipeline import DiscoveryPipeline
from ant_upload_checker.discovery_preflight import DiscoveryPreflight
from ant_upload_checker.output import write_discovery_report_to_csv


def main():
    setup_functions.setup_logging()
    logging.info("Starting ANT discovery checker...")

    try:
        settings = DiscoverySettings.from_env_file()
        DiscoveryPreflight(settings).run()
        discovery_pipeline = DiscoveryPipeline(settings)
        discovery_report_df = discovery_pipeline.run()

        write_discovery_report_to_csv(discovery_report_df, settings.output_folder)
    except (RuntimeError, ValueError) as err:
        logging.error("%s", err)
        raise SystemExit(1)

    logging.info("\nScript has ended")


if __name__ == "__main__":
    main()
