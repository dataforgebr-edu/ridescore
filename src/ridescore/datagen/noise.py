"""Catalogued telemetry noise, injected on purpose so the pipeline has real work to do.

Every function is pure: ``(df, rng, rate) -> df``, and ``rate == 0`` returns the input unchanged.
Input is telemetry with the internal ``trip_id`` column (see ``trips.py``).
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from ridescore.datagen.config import NoiseRates
from ridescore.datagen.trips import IDLE_TAIL_MAX_S

CORRUPTIBLE = ("lat", "lon", "gps_accuracy_m", "speed_kmh", "accel_x")


def inject_gps_jumps(df: pd.DataFrame, rng: np.random.Generator, rate: float) -> pd.DataFrame:
    """Per point: the fix jumps 1-5 km away and reports poor accuracy."""
    hit = rng.random(len(df)) < rate
    if not hit.any():
        return df
    df = df.copy()
    k = int(hit.sum())
    df.loc[hit, "lat"] += rng.choice([-1, 1], size=k) * rng.uniform(0.01, 0.05, size=k)
    df.loc[hit, "lon"] += rng.choice([-1, 1], size=k) * rng.uniform(0.01, 0.05, size=k)
    df.loc[hit, "gps_accuracy_m"] = np.round(rng.uniform(100, 500, size=k), 1)
    return df


def _picked_trips(df: pd.DataFrame, rng: np.random.Generator, rate: float) -> list[np.ndarray]:
    """Row positions of each trip picked with probability ``rate`` (one pass over the frame)."""
    positions = df.groupby("trip_id", sort=False).indices
    picked = rng.random(len(positions)) < rate
    return [pos for pos, hit in zip(positions.values(), picked, strict=True) if hit]


def inject_signal_gaps(df: pd.DataFrame, rng: np.random.Generator, rate: float) -> pd.DataFrame:
    """Per trip: a contiguous 30-300 s block of points is lost."""
    ts = df.event_ts.to_numpy()
    drop = np.zeros(len(df), dtype=bool)
    for pos in _picked_trips(df, rng, rate):
        start = ts[pos[rng.integers(0, len(pos))]]
        end = start + np.timedelta64(int(rng.integers(30, 301)), "s")
        drop[pos[(ts[pos] > start) & (ts[pos] <= end)]] = True
    return df[~drop] if drop.any() else df


def inject_idle_tail(df: pd.DataFrame, rng: np.random.Generator, rate: float) -> pd.DataFrame:
    """Per trip: the engine is off but the app keeps sending 2-10 min of stationary points."""
    tails = []
    for pos in _picked_trips(df, rng, rate):
        last = df.iloc[pos[-1]]
        step = max(1, int(round(1 / last.sampling_rate_hz)))
        offsets = np.arange(step, int(rng.integers(120, IDLE_TAIL_MAX_S + 1)) + 1, step)
        k = len(offsets)
        tail = pd.DataFrame({c: [last[c]] * k for c in df.columns})
        tail["event_ts"] = last.event_ts + pd.to_timedelta(offsets, unit="s")
        tail["speed_kmh"] = 0.0
        tail["lat"] = np.round(last.lat + rng.normal(0, 2e-5, size=k), 6)
        tail["lon"] = np.round(last.lon + rng.normal(0, 2e-5, size=k), 6)
        tail["accel_x"] = np.round(rng.normal(0, 0.05, size=k), 2)
        tail["accel_y"] = np.round(rng.normal(0, 0.05, size=k), 2)
        tails.append(tail)
    if not tails:
        return df
    return pd.concat([df, *tails], ignore_index=True)


def inject_duplicates(df: pd.DataFrame, rng: np.random.Generator, rate: float) -> pd.DataFrame:
    """Per row: the app re-sends the same point."""
    hit = rng.random(len(df)) < rate
    if not hit.any():
        return df
    return pd.concat([df, df[hit]], ignore_index=True)


def inject_out_of_order(df: pd.DataFrame, rng: np.random.Generator, rate: float) -> pd.DataFrame:
    """Per row: rows swap positions in the file (values untouched, only their order)."""
    hit = np.flatnonzero(rng.random(len(df)) < rate)
    if len(hit) < 2:
        return df
    order = np.arange(len(df))
    order[hit] = rng.permutation(hit)
    return df.iloc[order].reset_index(drop=True)


def inject_corrupt_fields(df: pd.DataFrame, rng: np.random.Generator, rate: float) -> pd.DataFrame:
    """Per row: one numeric field becomes null or the string "N/A" (lands in _rescued_data)."""
    hit = np.flatnonzero(rng.random(len(df)) < rate)
    if len(hit) == 0:
        return df
    df = df.copy()
    column = rng.choice(CORRUPTIBLE, size=len(hit))
    value = np.where(rng.random(len(hit)) < 0.5, None, "N/A")
    for c in CORRUPTIBLE:
        rows = hit[column == c]
        if len(rows):
            df[c] = df[c].astype(object)
            df.iloc[rows, df.columns.get_loc(c)] = value[column == c]
    return df


def apply_noise(df: pd.DataFrame, rates: NoiseRates, rng: np.random.Generator) -> pd.DataFrame:
    df = inject_idle_tail(df, rng, rates.idle_tail)
    df = inject_signal_gaps(df, rng, rates.signal_gap)
    df = inject_gps_jumps(df, rng, rates.gps_jump)
    df = inject_corrupt_fields(df, rng, rates.corrupt_field)
    df = inject_duplicates(df, rng, rates.duplicate)
    return inject_out_of_order(df, rng, rates.out_of_order)
