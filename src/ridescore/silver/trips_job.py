"""Silver trips and riding events, recomputed for the days that can still change.

A telemetry point is accepted up to 3 days after its event day (see ridescore.pipeline), so after
each pipeline update only the last days can gain points. This job rebuilds those days from
`silver.telemetry_clean` with the pure-pandas logic of ridescore.telemetry (one pandas call per
device-day) and replaces exactly those days in `silver.trips` and `silver.riding_events`.
Trip and event ids are deterministic, so rerunning it gives the same tables.
"""

import argparse
from datetime import date, timedelta

import pandas as pd
from pyspark.sql import DataFrame, SparkSession
from pyspark.sql import functions as F

from ridescore.datagen.trips import TELEMETRY_COLUMNS
from ridescore.pipeline.transforms import TOLERANCE_DAYS
from ridescore.telemetry.events import EVENT_COLUMNS, detect_events
from ridescore.telemetry.segment import TRIP_COLUMNS, prepare_points, segment_trips, summarize_trips

TRIPS_SCHEMA = (
    "trip_id string, device_id string, event_date date, start_ts timestamp, end_ts timestamp, "
    "duration_s double, distance_km double, n_points bigint, gps_outliers bigint, "
    "avg_speed_kmh double, max_speed_kmh double, app_version string, sampling_rate_hz double"
)
EVENTS_SCHEMA = (
    "event_id string, trip_id string, device_id string, event_date date, event_type string, "
    "start_ts timestamp, end_ts timestamp, peak_value double, n_points bigint"
)


def recompute_window(
    trips_max: date | None,
    clean_min: date | None,
    clean_max: date | None,
    tolerance_days: int = TOLERANCE_DAYS,
) -> tuple[date, date] | None:
    """Event days to rebuild: from `tolerance_days` before the last built day to the newest.

    If trips already go past the clean telemetry (it was rebuilt with fewer days), the window
    stretches to the last trip day so those days are emptied instead of left stale.
    """
    if clean_max is None:
        return None
    if trips_max is None:
        return clean_min, clean_max
    start = min(max(clean_min, trips_max - timedelta(days=tolerance_days)), clean_max)
    return start, max(clean_max, trips_max)


def _columns(ddl: str) -> dict[str, str]:
    return dict(field.strip().split(" ", 1) for field in ddl.split(","))


TRIP_FIELDS, EVENT_FIELDS = _columns(TRIPS_SCHEMA), _columns(EVENTS_SCHEMA)
COMBINED_FIELDS = {"record": "string", **TRIP_FIELDS, **EVENT_FIELDS}
COMBINED_SCHEMA = ", ".join(f"{name} {kind}" for name, kind in COMBINED_FIELDS.items())


def trips_and_events(points: pd.DataFrame) -> pd.DataFrame:
    """Trips and riding events of one device-day, segmented once, tagged by `record`."""
    segmented = segment_trips(prepare_points(points))
    trips = summarize_trips(segmented)[list(TRIP_COLUMNS)].assign(record="trip")
    events = detect_events(segmented)[list(EVENT_COLUMNS)].assign(record="event")
    out = pd.concat([trips, events], ignore_index=True).reindex(columns=list(COMBINED_FIELDS))
    return out.astype({"n_points": "Int64", "gps_outliers": "Int64"})


def segment_records(points: DataFrame) -> DataFrame:
    """Trips and riding events together (one pandas call per device-day), tagged by `record`."""
    return (
        points.select(*TELEMETRY_COLUMNS, "event_date")
        .groupBy("device_id", "event_date")
        .applyInPandas(trips_and_events, COMBINED_SCHEMA)
    )


def split_records(combined: DataFrame) -> tuple[DataFrame, DataFrame]:
    def part(record: str, fields: dict[str, str]) -> DataFrame:
        return combined.where(F.col("record") == record).select(*fields)

    return part("trip", TRIP_FIELDS), part("event", EVENT_FIELDS)


def compute_trips(points: DataFrame) -> tuple[DataFrame, DataFrame]:
    """Trips and riding events from clean telemetry points."""
    return split_records(segment_records(points))


def replace_window(df: DataFrame, table: str, start: date, end: date) -> None:
    """Overwrite the event days [start, end] of `table` with `df` (creating it if needed)."""
    spark = df.sparkSession
    schema = ", ".join(f"{f.name} {f.dataType.simpleString()}" for f in df.schema.fields)
    spark.sql(f"CREATE TABLE IF NOT EXISTS {table} ({schema}) CLUSTER BY (event_date)")
    (
        df.where(F.col("event_date").between(start, end))
        .write.mode("overwrite")
        .option("replaceWhere", f"event_date BETWEEN '{start}' AND '{end}'")
        .saveAsTable(table)
    )


def build_trips(spark: SparkSession, catalog: str, start: date, end: date) -> None:
    points = spark.read.table(f"{catalog}.silver.telemetry_clean").where(
        F.col("event_date").between(start, end)
    )
    # staged once so the pandas segmentation runs once for both tables (serverless has no cache)
    staging = f"{catalog}.ops.trips_staging"
    segment_records(points).write.mode("overwrite").saveAsTable(staging)
    try:
        trips, events = split_records(spark.read.table(staging))
        # trips last: its newest day anchors the next window, so a run that stops after the
        # events write is redone in full next time
        replace_window(events, f"{catalog}.silver.riding_events", start, end)
        replace_window(trips, f"{catalog}.silver.trips", start, end)
    finally:
        spark.sql(f"DROP TABLE IF EXISTS {staging}")


def _max_date(spark: SparkSession, table: str, agg=F.max) -> date | None:
    if not spark.catalog.tableExists(table):
        return None
    return spark.read.table(table).agg(agg("event_date")).first()[0]


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--catalog", required=True)
    args = parser.parse_args(argv)

    spark = SparkSession.builder.getOrCreate()
    spark.conf.set("spark.sql.session.timeZone", "UTC")
    clean = f"{args.catalog}.silver.telemetry_clean"
    window = recompute_window(
        _max_date(spark, f"{args.catalog}.silver.trips"),
        _max_date(spark, clean, F.min),
        _max_date(spark, clean),
    )
    if window is None:
        print("No clean telemetry yet: nothing to do.")
    else:
        print(f"Rebuilding trips and riding events for {window[0]}..{window[1]}")
        build_trips(spark, args.catalog, *window)


if __name__ == "__main__":
    main()
