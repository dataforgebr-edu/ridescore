import uuid
from datetime import date, timedelta

import pandas as pd
import pytest

from ridescore.silver.trips_job import (
    compute_trips,
    recompute_window,
    replace_window,
    trips_and_events,
)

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
        # trips beyond the clean telemetry (e.g. after a full refresh): those days are emptied
        (D + timedelta(days=10), D - timedelta(days=100), D, (D, D + timedelta(days=10))),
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
    monkeypatch.setattr(trips_job, "segment_records", lambda points: MagicMock())
    monkeypatch.setattr(trips_job, "split_records", lambda combined: ("trips_df", "events_df"))
    monkeypatch.setattr(
        trips_job, "replace_window", lambda df, table, start, end: written.append(table)
    )
    trips_job.build_trips(MagicMock(), "cat", D, D)
    assert written == ["cat.silver.riding_events", "cat.silver.trips"]


def test_trips_and_events_segments_once(monkeypatch):
    """One pandas pass per device-day yields both trips and riding events, tagged by record."""
    from ridescore.datagen.trips import TELEMETRY_COLUMNS
    from ridescore.silver import trips_job
    from ridescore.telemetry.events import detect_events
    from ridescore.telemetry.segment import prepare_points, segment_trips, summarize_trips

    n = 120  # 10 min at 40 km/h, one point every 5 s, with one harsh brake
    points = pd.DataFrame(
        {
            "device_id": "DV000001",
            "event_ts": pd.date_range("2026-01-05T08:00:00Z", periods=n, freq="5s"),
            "lat": -23.55 + 5.0e-4 * pd.RangeIndex(n),
            "lon": -46.60,
            "gps_accuracy_m": 8.0,
            "speed_kmh": 40.0,
            "accel_x": [-5.0 if i == 50 else 0.0 for i in range(n)],
            "accel_y": 0.0,
            "accel_z": 9.81,
            "sampling_rate_hz": 0.2,
            "app_version": "4.1.0",
        }
    )[list(TELEMETRY_COLUMNS)]
    calls = []
    real = trips_job.segment_trips
    monkeypatch.setattr(trips_job, "segment_trips", lambda p: calls.append(1) or real(p))

    out = trips_and_events(points)
    segmented = segment_trips(prepare_points(points))
    assert len(calls) == 1
    assert (out.record == "trip").sum() == len(summarize_trips(segmented)) == 1
    assert (out.record == "event").sum() == len(detect_events(segmented)) == 1
