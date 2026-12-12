import json

import numpy as np
import pandas as pd
import pytest

from ridescore.datagen import noise
from ridescore.datagen.config import load_config
from ridescore.datagen.trips import simulate_trip

CFG = load_config()
NUMERIC = ["lat", "lon", "gps_accuracy_m", "speed_kmh", "accel_x"]


@pytest.fixture
def telemetry():
    rng = np.random.default_rng(3)
    trips = []
    for i in range(5):
        trip = simulate_trip(
            rng,
            f"DV00000{i}",
            pd.Timestamp("2026-01-05T08:00:00Z"),
            600,
            "4.1.0",
            1.0,
            0.5,
            -23.55,
            -46.6,
            CFG.bbox,
        )
        trips.append(trip.assign(trip_id=f"T{i}"))
    return pd.concat(trips, ignore_index=True)


def _jumped(before, after):
    moved = (after.lat - before.lat).abs() >= 0.01
    return (moved & (after.gps_accuracy_m >= 100)).any()


def _gap(before, after):
    steps = after.groupby("trip_id").event_ts.diff().dt.total_seconds()
    return len(after) < len(before) and steps.max() > 30


def _idle_tail(before, after):
    tails = after.groupby("trip_id").tail(30)
    return len(after) > len(before) and (tails.speed_kmh == 0).mean() > 0.9


def _duplicated(before, after):
    return after.duplicated().any()


def _out_of_order(before, after):
    same_values = sorted(after.event_ts) == sorted(before.event_ts)
    return same_values and not after.event_ts.is_monotonic_increasing


def _corrupted(before, after):
    values = pd.concat([after[c].astype(object) for c in NUMERIC])
    return (values == "N/A").any() and values.isna().any()


CASES = [
    (noise.inject_gps_jumps, 0.5, _jumped),
    (noise.inject_signal_gaps, 1.0, _gap),
    (noise.inject_idle_tail, 1.0, _idle_tail),
    (noise.inject_duplicates, 0.5, _duplicated),
    (noise.inject_out_of_order, 0.5, _out_of_order),
    (noise.inject_corrupt_fields, 0.5, _corrupted),
]


@pytest.mark.parametrize(
    ("inject", "rate", "has_effect"), CASES, ids=lambda c: getattr(c, "__name__", "")
)
def test_noise_effect(telemetry, inject, rate, has_effect):
    after = inject(telemetry.copy(), np.random.default_rng(0), rate)
    assert has_effect(telemetry, after)
    unchanged = inject(telemetry.copy(), np.random.default_rng(0), 0.0)
    pd.testing.assert_frame_equal(unchanged, telemetry)


def test_corrupt_rows_serialize_as_valid_json(telemetry):
    df = noise.inject_corrupt_fields(telemetry, np.random.default_rng(0), 0.5)
    text = df.to_json(orient="records", lines=True, date_format="iso", date_unit="s")
    rows = [json.loads(line) for line in text.splitlines()]
    assert len(rows) == len(df)


def test_idle_tail_never_overlaps_next_trip():
    from ridescore.datagen.trips import simulate_day_telemetry
    from ridescore.datagen.world import advance_day, initial_world

    only_delivery = {
        "leisure": {"share": 0.0},
        "commute": {"share": 0.0},
        "delivery": {"share": 1.0},
    }
    cfg = load_config(n_policyholders=40, usage=only_delivery)
    world, _ = advance_day(initial_world(cfg), cfg, cfg.start_date)
    telemetry, _ = simulate_day_telemetry(world, cfg, cfg.start_date)
    noisy = noise.inject_idle_tail(telemetry, np.random.default_rng(0), 1.0)

    ordered = noisy.sort_values(["device_id", "event_ts"], kind="stable")
    switches = ordered.groupby("device_id").trip_id.apply(lambda s: (s != s.shift()).sum())
    trips = ordered.groupby("device_id").trip_id.nunique()
    assert (switches == trips).all()  # every trip is one contiguous block in time
    assert (noisy.event_ts.dt.date == cfg.start_date).all()
