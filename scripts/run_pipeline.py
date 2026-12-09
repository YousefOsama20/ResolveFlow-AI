"""Provide the command-line entry point for dataset acquisition, validation, and import."""

import argparse

from scripts.download_datasets import SOURCES, download


def main() -> None:
    """Run the selected dataset pipeline stages.

    The all stage downloads pinned inputs, writes processed artifacts and
    profiles, and imports data into PostgreSQL. A catalog limit of zero
    selects the full Electronics metadata set.

    Raises:
        SystemExit: If arguments are invalid or help is requested.
    """
    parser = argparse.ArgumentParser()
    parser.add_argument("--stage", choices=("download", "explore", "validate", "import", "all"), default="all")
    parser.add_argument("--amazon-limit", type=int, default=10000, help="Zero processes all ten Electronics metadata shards")
    args = parser.parse_args()
    if args.amazon_limit < 0:
        parser.error("--amazon-limit must be nonnegative")
    if args.stage in ("download", "all"):
        for source in SOURCES:
            download(source, full=args.amazon_limit == 0)
    if args.stage in ("explore", "validate", "all"):
        from scripts.validate_data import validate
        validate(args.amazon_limit)
    if args.stage in ("import", "all"):
        from scripts.import_retail import run_import
        run_import(args.amazon_limit)


if __name__ == "__main__":
    main()
