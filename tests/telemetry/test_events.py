import numpy as np
import pandas as pd
import pytest

from ridescore.datagen.config import load_config
from ridescore.datagen.trips import TELEMETRY_COLUMNS, simulate_trip
from ridescore.telemetry.events import EVENT_COLUMNS, detect_events
from ridescore.telemetry.segment import prepare_points, segment_trips

START = pd.Timestamp("2026-01-05T08:00:00Z")


def _cruise(n: int = 40) -> pd.DataFrame:
    """A calm 40 km/h ride, one point every 5 s."""
    return pd.DataFrame(
        {
            "device_id": "DV000001",
            "event_ts": START + pd.to_timedelta(5 * np.arange(n), unit="s"),
            "lat": -23.55 + 5.0e-4 * np.arange(n),
            "lon": -46.60,
            "gps_accuracy_m": 8.0,
            "speed_kmh": 40.0,
            "accel_x": 0.1,
            "accel_y": -0.2,
            "accel_z": 9.81,
            "sampling_rate_hz": 0.2,
            "app_version": "4.1.0",
        }
    )[list(TELEMETRY_COLUMNS)]


@pytest.mark.parametrize(
    "column, values, event_type, n_events, peak",
    [
        ("accel_x", [-5.0], "harsh_brake", 1, -5.0),
        ("accel_x", [4.2], "harsh_accel", 1, 4.2),
        ("accel_y", [-3.6], "sharp_turn", 1, -3.6),
        # consecutive points of the same kind are one event
        ("speed_kmh", [85.0, 92.0, 88.0], "speeding", 1, 92.0),
        # an unreadable value is not an event
        ("accel_x", [np.nan], None, 0, None),
    ],
)
def test_detect_events(column, values, event_type, n_events, peak):
    df = _cruise()
    df.loc[20 : 20 + len(values) - 1, column] = values
    events = detect_events(segment_trips(prepare_points(df)))
    assert list(events.columns) == list(EVENT_COLUMNS)
    assert len(events) == n_events
    if n_events:
        (event,) = events.itertuples()
        assert event.event_type == event_type
        assert event.peak_value == peak
        assert event.n_points == len(values)


def _events_per_km(style: float) -> float:
    cfg = load_config()
    rng = np.random.default_rng(7)
    events, km = 0, 0.0
    for i in range(200):
        trip = simulate_trip(
            rng,
            "DV000001",
            START + pd.Timedelta(hours=i),
            600,
            "4.1.0",
            0.2,
            style,
            -23.55,
            -46.60,
            cfg.bbox,
        )
        events += len(
            detect_events(
                segment_trips(prepare_points(trip.drop(columns="trip_id", errors="ignore")))
            )
        )
        km += trip.speed_kmh.mean() * 600 / 3600
    return events / km


def test_aggressive_riders_have_more_events():
    """Premise of the behaviour score: an aggressive style shows up as more events per km."""
    assert _events_per_km(0.9) >= 2 * _events_per_km(0.1)
