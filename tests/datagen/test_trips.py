import numpy as np
import pandas as pd

from ridescore.datagen.config import load_config
from ridescore.datagen.trips import TELEMETRY_COLUMNS, simulate_trip

CFG = load_config()
START = pd.Timestamp("2026-01-05T08:00:00Z")
CENTER = ((CFG.bbox.lat_min + CFG.bbox.lat_max) / 2, (CFG.bbox.lon_min + CFG.bbox.lon_max) / 2)


def _trip(rng, style, hz=1.0, duration_s=900):
    return simulate_trip(rng, "DV000001", START, duration_s, "4.1.0", hz, style, *CENTER, CFG.bbox)


def test_trip_shape():
    df = _trip(np.random.default_rng(1), 0.3, hz=0.2)
    assert list(df.columns[: len(TELEMETRY_COLUMNS)]) == list(TELEMETRY_COLUMNS)
    steps = pd.to_datetime(df.event_ts).diff().dropna().dt.total_seconds()
    assert (steps == 5).all()
    assert df.lat.between(CFG.bbox.lat_min, CFG.bbox.lat_max).all()
    assert df.lon.between(CFG.bbox.lon_min, CFG.bbox.lon_max).all()
    assert df.speed_kmh.between(0, 200).all()


def _harsh_events_per_km(style):
    rng = np.random.default_rng(7)
    events, km = 0, 0.0
    for _ in range(200):
        df = _trip(rng, style, duration_s=600)
        events += int(((df.accel_x < -4) | (df.accel_x > 3.5) | (df.accel_y.abs() > 4)).sum())
        km += df.speed_kmh.sum() / 3600
    return events / km


def test_aggressive_style_has_more_harsh_events():
    assert _harsh_events_per_km(0.9) >= 2 * _harsh_events_per_km(0.1)
