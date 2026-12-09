"""Refresh Phase 4 evidence from the existing PostgreSQL source tables."""

import argparse

from backend.app.db.session import connect
from backend.app.models.platform import BENCHMARK_ORG
from backend.app.repositories.knowledge import refresh_evidence


def main() -> None:
    """Parse a source selection, refresh its evidence, and print committed counts.

    PostgreSQL commits the selected refreshes together. The default policy
    scope is the imported benchmark organization.

    Raises:
        ValueError: If a selected source has no usable evidence.
        SQLAlchemyError: If a source cannot be read or refreshed.
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", choices=("all", "policy", "catalog"), default="all")
    parser.add_argument("--organization-id", default=BENCHMARK_ORG)
    args = parser.parse_args()
    engine = connect()
    counts = {}
    try:
        with engine.begin() as db:
            if args.source in ("all", "policy"):
                counts["policy"] = refresh_evidence(db, "policy", args.organization_id)
            if args.source in ("all", "catalog"):
                counts["catalog"] = refresh_evidence(db, "catalog")
    finally:
        engine.dispose()
    for kind, count in counts.items():
        print(f"{kind}: {count:,} active evidence chunks")


if __name__ == "__main__":
    main()
