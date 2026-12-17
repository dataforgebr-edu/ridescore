"""Spark transformations used by the pipeline, kept free of `dp` so they can be tested.

Lateness is a business rule on the *arrival date* (the `date=` folder the file landed in), not on
the streaming watermark: a point is accepted when it arrives at most TOLERANCE_DAYS after the day
it was recorded. The dedup watermark tracks *ingestion* time, which only increases, so it bounds
the dedup state without ever discarding an accepted point, whatever order the files are read in.
"""

from pyspark.sql import Column, DataFrame
from pyspark.sql import functions as F

TOLERANCE_DAYS = 3
DEDUP_WATERMARK = "4 days"
METADATA_COLUMNS = ("_source_file", "_arrival_date", "_ingested_at", "_rescued_data")


def with_file_metadata(df: DataFrame, path: Column | None = None) -> DataFrame:
    """Source file, arrival date (from its `date=` folder) and ingestion time."""
    path = F.col("_metadata.file_path") if path is None else path
    return (
        df.withColumn("_source_file", path)
        .withColumn(
            "_arrival_date",
            F.regexp_extract("_source_file", r"date=(\d{4}-\d{2}-\d{2})", 1),
        )
        .withColumn("_arrival_date", parse_date("_arrival_date"))
        .withColumn("_ingested_at", F.current_timestamp())
    )


def parse_timestamp(column: str) -> Column:
    """Timestamp from text; null (not an error, even with ANSI mode on) when unreadable."""
    return F.expr(f"try_to_timestamp({column})")


def parse_date(column: str) -> Column:
    """Date from text; null (not an error, even with ANSI mode on) when unreadable."""
    return F.expr(f"try_cast({column} AS DATE)")


def typed_telemetry(df: DataFrame) -> DataFrame:
    """Event time as a timestamp, its UTC date, and how many days late the point arrived."""
    return (
        df.withColumn("event_ts", parse_timestamp("event_ts"))
        .withColumn("event_date", F.to_date("event_ts"))
        .withColumn("lateness_days", F.datediff("_arrival_date", "event_date"))
    )


def is_late() -> Column:
    """Beyond the tolerance (rows with an unreadable event time are not "late")."""
    return F.coalesce(F.col("lateness_days") > TOLERANCE_DAYS, F.lit(False))


def dedup_points(df: DataFrame) -> DataFrame:
    """Drop resent points (same device and event time).

    On a stream, keys are remembered for DEDUP_WATERMARK of ingestion time (resends arrive in the
    same or a later delivery); a batch DataFrame needs no watermark.
    """
    keys = ["device_id", "event_ts"]
    if not df.isStreaming:
        return df.dropDuplicates(keys)
    return df.withWatermark("_ingested_at", DEDUP_WATERMARK).dropDuplicatesWithinWatermark(keys)


def _check_digit(d: str, n: int) -> str:
    """SQL for the CPF check digit over the first n digits of the array expression d."""
    total = f"aggregate(sequence(0, {n - 1}), 0, (acc, i) -> acc + get({d}, i) * ({n + 1} - i))"
    return f"(CASE WHEN {total} % 11 < 2 THEN 0 ELSE 11 - {total} % 11 END)"


def cpf_valid(column: str) -> Column:
    """True when the CPF has 11 digits, not all equal, and both check digits match."""
    d = f"transform(split(regexp_replace({column}, '[^0-9]', ''), ''), x -> cast(x AS INT))"
    check = (
        f"size({d}) = 11 AND size(array_distinct({d})) > 1 "
        f"AND {_check_digit(d, 9)} = get({d}, 9) AND {_check_digit(d, 10)} = get({d}, 10)"
    )
    return F.coalesce(F.expr(check), F.lit(False))
