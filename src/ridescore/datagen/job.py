"""Databricks entry point: keeps the generator state in ``ops.datagen_state`` and runs the days.

Thin Spark shell around the pure-Python runner; files go to the landing volume through its
local path (/Volumes/...), which serverless compute mounts as a regular filesystem.
"""

from __future__ import annotations

import argparse
from datetime import date
from pathlib import Path

from ridescore import __version__
from ridescore.datagen.config import DatagenConfig, config_fingerprint, load_config
from ridescore.datagen.runner import ConfigMismatchError, plan_run, run_days

STATE_TABLE = "ops.datagen_state"


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="datagen")
    parser.add_argument("--catalog", required=True)
    parser.add_argument("--days", type=int, default=1, help="days to advance after the backfill")
    parser.add_argument(
        "--max-days",
        type=int,
        default=0,
        help="cap on days per run (0 = no cap), to slice the backfill",
    )
    args = parser.parse_args(argv)
    if args.days < 1 or args.max_days < 0:
        parser.error("--days must be >= 1 and --max-days >= 0")
    return args


def check_state(state_row: dict | None, cfg: DatagenConfig) -> date | None:
    """Last simulated day, or None for a fresh catalog; refuses state from another world."""
    if state_row is None:
        return None
    if state_row["config_hash"] != config_fingerprint(cfg):
        raise ConfigMismatchError(
            f"{STATE_TABLE} was written with config {state_row['config_hash']}, the current config "
            f"is {config_fingerprint(cfg)}. Changing generator parameters creates another world: "
            "reset the catalog's landing volume and state first."
        )
    return state_row["last_simulated_day"]


def main(argv: list[str] | None = None) -> None:
    from pyspark.sql import SparkSession

    args = parse_args(argv)
    cfg = load_config()
    spark = SparkSession.builder.getOrCreate()
    table = f"`{args.catalog}`.{STATE_TABLE}"
    spark.sql(
        f"CREATE TABLE IF NOT EXISTS {table} (id INT, config_hash STRING, seed BIGINT, "
        "start_date DATE, last_simulated_day DATE, updated_at TIMESTAMP) "
        "COMMENT 'Synthetic generator clock: last simulated day written to the landing volume.'"
    )
    rows = spark.table(table).where("id = 1").collect()
    last_day = check_state(rows[0].asDict() if rows else None, cfg)

    days = plan_run(last_day, cfg, args.days)
    if args.max_days:
        days = days[: args.max_days]
    print(f"ridescore {__version__} datagen: {days[0]} .. {days[-1]} ({len(days)} days)")

    report = run_days(cfg, Path(f"/Volumes/{args.catalog}/landing/raw"), days)
    spark.sql(
        f"""
        MERGE INTO {table} AS t
        USING (SELECT 1 AS id, '{config_fingerprint(cfg)}' AS config_hash, {cfg.seed} AS seed,
                      DATE'{cfg.start_date}' AS start_date,
                      DATE'{days[-1]}' AS last_simulated_day,
                      current_timestamp() AS updated_at) AS s
        ON t.id = s.id
        WHEN MATCHED THEN UPDATE SET *
        WHEN NOT MATCHED THEN INSERT *
        """
    )
    print(f"rows: {dict(report.rows)}; files: {report.files}; pending: {report.pending_files}")
