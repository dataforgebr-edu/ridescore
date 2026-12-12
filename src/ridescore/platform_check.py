"""Deployment smoke check: verifies the Unity Catalog layout the bundle creates."""

import argparse
import os
from collections.abc import Iterable, Sequence

from ridescore import __version__

EXPECTED_SCHEMAS: tuple[str, ...] = ("landing", "bronze", "silver", "gold", "ml", "governed", "ops")
LANDING_VOLUME = "landing/raw"


def missing_schemas(
    existing: Iterable[str], expected: Sequence[str] = EXPECTED_SCHEMAS
) -> list[str]:
    """Return expected schema names absent from ``existing`` (case-insensitive), in order."""
    present = {name.lower() for name in existing}
    return [name for name in expected if name.lower() not in present]


def main() -> None:
    parser = argparse.ArgumentParser(description="Check the ridescore Unity Catalog layout.")
    parser.add_argument("--catalog", required=True)
    args = parser.parse_args()

    from pyspark.sql import SparkSession

    spark = SparkSession.builder.getOrCreate()
    print(f"ridescore {__version__}")

    rows = spark.sql(f"SHOW SCHEMAS IN `{args.catalog}`").collect()
    missing = missing_schemas(row[0] for row in rows)
    if missing:
        raise SystemExit(f"Missing schemas in {args.catalog}: {', '.join(missing)}")

    volume_path = f"/Volumes/{args.catalog}/{LANDING_VOLUME}"
    if not os.path.isdir(volume_path):
        raise SystemExit(f"Landing volume not found: {volume_path}")

    print(f"OK: {args.catalog} has all {len(EXPECTED_SCHEMAS)} schemas and {volume_path}")
