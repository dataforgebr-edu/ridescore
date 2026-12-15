import uuid
from datetime import date, timedelta

import pandas as pd
import pytest

from ridescore.silver.trips_job import compute_trips, recompute_window, replace_window

D = date(2026, 3, 10)


@pytest.mark.parametrize(
    "trips_max, clean_min, clean_max, expected",
    [
        # first run: everything there is
        (None, D - timedelta(days=100), D, (D - timedelta(days=100), D)),
        # new data up to the 12th: days that may still receive late points are redone
        (
            D,
            D - timedelta(days=100),
            D + timedelta(days=2),
            (D - timedelta(days=3), D + timedelta(days=2)),
        ),
        # rerun without new data: the same 4-day window (idempotent)
        (D, D - timedelta(days=100), D, (D - timedelta(days=3), D)),
        # never before the first telemetry day
        (D, D - timedelta(days=1), D, (D - timedelta(days=1), D)),
        # no telemetry yet
        (None, None, None, None),
    ],
)
def test_recompute_window(trips_max, clean_min, clean_max, expected):
    assert recompute_window(trips_max, clean_min, clean_max) == expected


@pytest.mark.integration
def test_build_trips_matches_pandas(spark):
    """The Spark shell gives the pandas result, and rewriting the window never duplicates."""
    from pyspark import cloudpickle

    import ridescore
    from ridescore.datagen.config import load_config
    from ridescore.datagen.noise import apply_noise
    from ridescore.datagen.rng import day_rng
    from ridescore.datagen.trips import TELEMETRY_COLUMNS, simulate_day_telemetry
    from ridescore.datagen.world import advance_day, initial_world
    from ridescore.telemetry.events import detect_events
    from ridescore.telemetry.segment import (
        NUMERIC_COLUMNS,
        prepare_points,
        segment_trips,
        summarize_trips,
    )

    cloudpickle.register_pickle_by_value(ridescore)  # the server has no ridescore wheel
    cfg = load_config(n_policyholders=15)
    world, _ = advance_day(initial_world(cfg), cfg, cfg.start_date)
    telemetry, _ = simulate_day_telemetry(world, cfg, cfg.start_date)
    noisy = apply_noise(telemetry, cfg.noise, day_rng(cfg.seed, cfg.start_date, "noise"))
    points = noisy[list(TELEMETRY_COLUMNS)].copy()
    for col in NUMERIC_COLUMNS:  # what the explicit schema does to "N/A"
        points[col] = pd.to_numeric(points[col], errors="coerce")
    points["event_date"] = points.event_ts.dt.date

    segmented = segment_trips(prepare_points(points))
    expected_trips, expected_events = summarize_trips(segmented), detect_events(segmented)

    trips, events = compute_trips(spark.createDataFrame(points))
    assert trips.count() == len(expected_trips)
    assert events.count() == len(expected_events)

    table = f"ridescore_dev.ops.tmp_trips_{uuid.uuid4().hex[:8]}"
    try:
        for _ in range(2):
            replace_window(trips, table, cfg.start_date, cfg.start_date)
        stored = spark.read.table(table)
        assert stored.count() == len(expected_trips)
        assert stored.select("trip_id").distinct().count() == len(expected_trips)
    finally:
        spark.sql(f"DROP TABLE IF EXISTS {table}")


def test_events_are_written_before_trips(monkeypatch):
    """silver.trips marks how far the job got: if it stops between the two writes, the next run's
    window (anchored on trips) must still redo the missing riding_events."""
    from unittest.mock import MagicMock

    from ridescore.silver import trips_job

    written = []
    monkeypatch.setattr(trips_job, "compute_trips", lambda points: ("trips_df", "events_df"))
    monkeypatch.setattr(
        trips_job, "replace_window", lambda df, table, start, end: written.append(table)
    )
    trips_job.build_trips(MagicMock(), "cat", D, D)
    assert written == ["cat.silver.riding_events", "cat.silver.trips"]
