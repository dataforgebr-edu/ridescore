import numpy as np
import pytest
from pyspark.sql import functions as F

from ridescore.datagen.population import cpf_is_valid, make_cpf
from ridescore.pipeline.transforms import (
    TOLERANCE_DAYS,
    cpf_valid,
    dedup_points,
    is_late,
    typed_telemetry,
    with_file_metadata,
)

pytestmark = pytest.mark.integration

ARRIVAL = "2026-01-10"


def test_lateness_split_and_dedup(spark):
    """Up to 3 days late (inclusive) is accepted; beyond goes to quarantine; resends are dropped."""
    rows = [
        (f"DV{lateness:06d}", f"2026-01-{10 - lateness:02d}T12:00:00Z", 40.0)
        for lateness in (0, 2, 3, 4, 5)
    ]
    rows.append(rows[0])  # the app resent a point
    path = f"/Volumes/c/landing/raw/telemetry/date={ARRIVAL}/part-20260110-000.json.gz"
    raw = spark.createDataFrame(rows, "device_id string, event_ts string, speed_kmh double")
    typed = typed_telemetry(with_file_metadata(raw.withColumn("path", F.lit(path)), F.col("path")))

    late = typed.where(is_late()).select("device_id").collect()
    accepted = dedup_points(typed.where(~is_late())).select("device_id", "lateness_days").collect()

    assert TOLERANCE_DAYS == 3
    assert sorted(r.device_id for r in late) == ["DV000004", "DV000005"]
    assert sorted((r.device_id, r.lateness_days) for r in accepted) == [
        ("DV000000", 0),
        ("DV000002", 2),
        ("DV000003", 3),
    ]


def test_unparseable_dates_become_null(spark):
    """With ANSI mode on, a malformed timestamp or date must become null, not fail the update."""
    from ridescore.pipeline.transforms import parse_date, parse_timestamp

    spark.conf.set("spark.sql.ansi.enabled", "true")
    df = spark.createDataFrame(
        [("2026-01-05T08:00:00Z", "2026-01-05"), ("N/A", "31/02/2026")], "ts string, d string"
    )
    got = df.select(parse_timestamp("ts").alias("ts"), parse_date("d").alias("d")).collect()
    assert [r.d for r in got] == [__import__("datetime").date(2026, 1, 5), None]
    assert got[0].ts is not None and got[1].ts is None


def test_cpf_valid_matches_generator(spark):
    """The SQL check-digit rule used by the expectation agrees with the generator's."""
    rng = np.random.default_rng(3)
    cpfs = [make_cpf(rng) for _ in range(30)]
    cpfs += [c[:-1] + str((int(c[-1]) + 1) % 10) for c in cpfs[:10]]  # wrong check digit
    cpfs += ["111.111.111-11", "123", None]
    df = spark.createDataFrame([(c,) for c in cpfs], "cpf string")
    got = {r.cpf: r.ok for r in df.select("cpf", cpf_valid("cpf").alias("ok")).collect()}
    assert got == {c: (cpf_is_valid(c) if c else False) for c in cpfs}


def test_dedup_watermark_follows_ingestion_time(spark):
    """The dedup watermark must never drop an accepted point: it tracks ingestion time (always
    increasing), not event time, so files processed out of arrival order are safe."""
    stream = (
        spark.readStream.format("rate")
        .load()
        .select(
            F.lit("DV000001").alias("device_id"),
            F.col("timestamp").alias("event_ts"),
            F.current_timestamp().alias("_ingested_at"),
        )
    )
    plan = dedup_points(stream)._plan.print()
    watermarked = [line for line in plan.splitlines() if "Watermark" in line]
    assert watermarked and all("_ingested_at" in line for line in watermarked), plan
