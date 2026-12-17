from datetime import timedelta

import numpy as np
import pandas as pd
import pytest

from ridescore.datagen.config import load_config
from ridescore.datagen.noise import apply_noise
from ridescore.datagen.rng import day_rng
from ridescore.datagen.trips import TELEMETRY_COLUMNS, simulate_day_telemetry
from ridescore.datagen.world import advance_day, initial_world
from ridescore.telemetry.segment import (
    TRIP_COLUMNS,
    prepare_points,
    segment_trips,
    summarize_trips,
)


def _trips(df: pd.DataFrame) -> pd.DataFrame:
    return summarize_trips(segment_trips(prepare_points(df)))


def test_segment_recovers_generator_trips():
    """With all of the generator's noise, segmentation finds exactly the trips it simulated."""
    cfg = load_config(n_policyholders=40)
    world = initial_world(cfg)
    total_km, total_expected_km = 0.0, 0.0
    for i in range(3):
        day = cfg.start_date + timedelta(days=i)
        world, _ = advance_day(world, cfg, day)
        telemetry, summary = simulate_day_telemetry(world, cfg, day)
        noisy = apply_noise(telemetry, cfg.noise, day_rng(cfg.seed, day, "noise"))
        noisy = noisy.drop(columns="trip_id")
        for device_id, expected in summary.set_index("device_id").iterrows():
            trips = _trips(noisy[noisy.device_id == device_id])
            assert list(trips.columns) == list(TRIP_COLUMNS)
            assert len(trips) == expected.trips, (day, device_id)
            # GPS jumps never inflate distance; signal gaps can only remove some of it
            assert trips.distance_km.sum() <= expected.km * 1.02, (day, device_id)
            total_km += trips.distance_km.sum()
            total_expected_km += expected.km
    assert total_km == pytest.approx(total_expected_km, rel=0.05)


START = pd.Timestamp("2026-01-05T08:00:00Z")
STEP_S = 5
SPEED = 40.0
KM_PER_STEP = SPEED * STEP_S / 3600


def _ride(offset_s: int, n: int, speed: float = SPEED, lat0: float = -23.55) -> pd.DataFrame:
    """n points every 5 s heading north at constant speed (stationary if speed == 0)."""
    deg_per_step = speed / 3.6 * STEP_S / 111_195
    return pd.DataFrame(
        {
            "device_id": "DV000001",
            "event_ts": START + pd.to_timedelta(offset_s + STEP_S * np.arange(n), unit="s"),
            "lat": lat0 + deg_per_step * np.arange(n),
            "lon": -46.60,
            "gps_accuracy_m": 8.0,
            "speed_kmh": speed,
            "accel_x": 0.0,
            "accel_y": 0.0,
            "accel_z": 9.81,
            "sampling_rate_hz": 0.2,
            "app_version": "4.1.0",
        }
    )[list(TELEMETRY_COLUMNS)]


def _signal_gap():
    return pd.concat([_ride(0, 60), _ride(295 + 280, 60)])  # 280 s without readings


def _idle_tail_then_new_trip():
    ride = _ride(0, 60)
    tail = _ride(300, 120, speed=0.0, lat0=ride.lat.iloc[-1])  # 10 min stopped, app still on
    again = _ride(300 + 600 + 60, 60, lat0=ride.lat.iloc[-1])  # leaves 60 s after the tail
    return pd.concat([ride, tail, again])


def _gps_jump():
    ride = _ride(0, 60)
    ride.loc[30, ["lat", "gps_accuracy_m"]] = [ride.lat[30] + 0.027, 150.0]  # 3 km off
    return ride


@pytest.mark.parametrize(
    "case, n_trips, n_points, gps_outliers, distance_km",
    [
        # a 280 s signal loss is not the end of a trip
        ("signal_gap", 1, 120, 0, None),
        # the stationary tail is cut and the next departure, 60 s later, is a new trip
        ("idle_tail", 2, 120, 0, 2 * 59 * KM_PER_STEP),
        # a GPS jump does not add kilometres
        ("gps_jump", 1, 60, 1, 59 * KM_PER_STEP),
    ],
)
def test_segment_edge_cases(case, n_trips, n_points, gps_outliers, distance_km):
    df = {"signal_gap": _signal_gap, "idle_tail": _idle_tail_then_new_trip, "gps_jump": _gps_jump}[
        case
    ]()
    trips = _trips(df.sample(frac=1, random_state=1))
    assert len(trips) == n_trips
    assert trips.n_points.sum() == n_points
    assert trips.gps_outliers.sum() == gps_outliers
    if distance_km is not None:
        assert trips.distance_km.sum() == pytest.approx(distance_km, rel=0.01)


def test_segment_keeps_devices_apart():
    """Interleaved points of two devices segment exactly as each device alone."""
    a = _idle_tail_then_new_trip()
    b = _signal_gap().assign(device_id="DV000002", lat=lambda d: d.lat + 0.1)
    both = _trips(pd.concat([a, b]).sort_values("event_ts"))
    alone = pd.concat([_trips(a), _trips(b)])
    assert (
        both.sort_values("trip_id")
        .reset_index(drop=True)
        .equals(alone.sort_values("trip_id").reset_index(drop=True))
    )
