"""Trips and raw telemetry, driven by each rider's latent riding style.

Motion is simulated at 1 Hz and then sampled at the app's rate, so low-rate app versions
miss short events (as real apps do). ``trip_id`` is internal: it is not part of the landing
contract, the pipeline segments trips on its own.
"""

from __future__ import annotations

from datetime import date

import numpy as np
import pandas as pd

from ridescore.datagen.config import Bbox, DatagenConfig
from ridescore.datagen.rng import day_rng

TELEMETRY_COLUMNS = (
    "device_id",
    "event_ts",
    "lat",
    "lon",
    "gps_accuracy_m",
    "speed_kmh",
    "accel_x",
    "accel_y",
    "accel_z",
    "sampling_rate_hz",
    "app_version",
)
M_PER_DEG = 111_320.0
# Room left after every trip for the noise catalogue's idle tail (engine off, app still on):
# the next trip and midnight never fall inside it.
IDLE_TAIL_MAX_S = 600
GRAVITY = 9.81


# Speed-change shapes (fraction of the event magnitude) for a harsh brake or acceleration:
# a fast change over ~2 s followed by a gradual return to cruise speed.
EVENT_SHAPE = np.array([0.6, 1.0, 1.0, 0.85, 0.7, 0.55, 0.4, 0.25, 0.1])


def _reflect(x: np.ndarray, lo: float, hi: float) -> np.ndarray:
    """Fold coordinates back into [lo, hi] (the rider bounces off the area border)."""
    span = hi - lo
    y = np.mod(x - lo, 2 * span)
    return lo + np.where(y > span, 2 * span - y, y)


def _smooth_noise(rng: np.random.Generator, n: int, scale: float, window: int) -> np.ndarray:
    kernel = np.ones(window) / np.sqrt(window)
    return np.convolve(rng.normal(0, scale, size=n + window), kernel, mode="same")[:n]


def _motion(rng: np.random.Generator, n: int, style: float):
    """Speed (m/s) and turn rate (rad/s) at 1 Hz, vectorized.

    Cruise speed rises with the riding style; harsh brakes, accelerations and corners happen
    at a per-second rate that grows with the style squared.
    """
    target = (30 + 35 * style + rng.normal(0, 5)) / 3.6
    v = target + _smooth_noise(rng, n, 0.6, 30)
    harsh = rng.random(n) < 0.002 + 0.02 * style**2
    kind = rng.integers(0, 3, size=n)  # 0 brake, 1 acceleration, 2 corner
    for sign, k in ((-1.0, 0), (1.0, 1)):
        impulses = np.where(harsh & (kind == k), rng.uniform(7.5, 11.0, size=n), 0.0)
        v += sign * np.convolve(impulses, EVENT_SHAPE)[:n]
    ramp = np.minimum(1.0, np.minimum(np.arange(n), np.arange(n)[::-1]) / 10)
    v = np.clip(v, 0, 200 / 3.6) * ramp

    turn = rng.normal(0, 0.03, size=n)
    corners = harsh & (kind == 2)
    turn[corners] = rng.choice([-1, 1], size=corners.sum()) * rng.uniform(0.25, 0.4, corners.sum())
    return v, turn


def simulate_trip(
    rng: np.random.Generator,
    device_id: str,
    start_ts: pd.Timestamp,
    duration_s: int,
    app_version: str,
    sampling_hz: float,
    riding_style: float,
    start_lat: float,
    start_lon: float,
    bbox: Bbox,
) -> pd.DataFrame:
    return pd.DataFrame(
        _trip_arrays(
            rng,
            device_id,
            start_ts,
            duration_s,
            app_version,
            sampling_hz,
            riding_style,
            start_lat,
            start_lon,
            bbox,
        )
    )


def _trip_arrays(
    rng,
    device_id,
    start_ts,
    duration_s,
    app_version,
    sampling_hz,
    riding_style,
    start_lat,
    start_lon,
    bbox,
) -> dict[str, np.ndarray]:
    n = max(int(duration_s), 30)
    v, turn = _motion(rng, n, riding_style)
    heading = rng.uniform(0, 2 * np.pi) + np.cumsum(turn)
    lat = _reflect(
        start_lat + np.cumsum(v * np.cos(heading)) / M_PER_DEG, bbox.lat_min, bbox.lat_max
    )
    m_per_deg_lon = M_PER_DEG * np.cos(np.radians(start_lat))
    lon = _reflect(
        start_lon + np.cumsum(v * np.sin(heading)) / m_per_deg_lon, bbox.lon_min, bbox.lon_max
    )

    accel_x = np.diff(v, prepend=0.0) + rng.normal(0, 0.3, size=n)
    accel_y = v * turn + rng.normal(0, 0.3, size=n)
    step = max(1, int(round(1 / sampling_hz)))
    idx = np.arange(0, n, step)
    k = len(idx)
    return {
        "device_id": np.full(k, device_id, dtype=object),
        "event_ts": start_ts.to_datetime64() + idx.astype("timedelta64[s]"),
        "lat": np.round(lat[idx], 6),
        "lon": np.round(lon[idx], 6),
        "gps_accuracy_m": np.round(rng.gamma(2.0, 3.0, size=k), 1),
        "speed_kmh": np.round(v[idx] * 3.6, 1),
        "accel_x": np.round(accel_x[idx], 2),
        "accel_y": np.round(accel_y[idx], 2),
        "accel_z": np.round(GRAVITY + rng.normal(0, 0.3, size=k), 2),
        "sampling_rate_hz": np.full(k, sampling_hz),
        "app_version": np.full(k, app_version, dtype=object),
    }


def _start_seconds(rng: np.random.Generator, usage: str, k: int, weekend: bool) -> np.ndarray:
    if usage == "commute" and not weekend:
        peak = rng.choice([8 * 3600, 18 * 3600, 13 * 3600], size=k, p=[0.4, 0.4, 0.2])
        return np.sort(np.clip(peak + rng.normal(0, 2400, size=k), 5 * 3600, 23 * 3600))
    lo, hi = (10, 23) if usage == "delivery" else (8, 22)
    return np.sort(rng.uniform(lo * 3600, hi * 3600, size=k))


def simulate_day_telemetry(world, cfg: DatagenConfig, day: date):
    """Telemetry of every active policy's device on ``day`` plus a per-device trip summary.

    Returns ``(telemetry, trip_summary)``; telemetry carries an extra internal ``trip_id``.
    """
    rng = day_rng(cfg.seed, day, "telemetry")
    iso = day.isoformat()
    po = world.policies
    active = po[(po.status == "active") & (po.start_date <= iso) & (po.end_date > iso)]
    riders = (
        active[["policy_id", "policyholder_id"]]
        .merge(world.devices[["device_id", "policy_id", "app_version"]], on="policy_id")
        .merge(world.policyholders[["policyholder_id", "usage_type"]], on="policyholder_id")
        .merge(world.latent, on="policyholder_id")
    )
    weekend = day.weekday() >= 5
    midnight = pd.Timestamp(iso, tz="UTC")
    frames, summary = [], []
    for r in riders.itertuples(index=False):
        profile = cfg.usage[r.usage_type]
        rate = profile.trips_per_day * (0.4 if weekend and r.usage_type == "commute" else 1.0)
        k = int(rng.poisson(rate))
        lat, lon, km = r.home_lat, r.home_lon, 0.0
        next_free, n_trips = 0.0, 0
        for i, start in enumerate(_start_seconds(rng, r.usage_type, k, weekend)):
            start = max(start, next_free)
            duration = max(120, int(rng.gamma(2.0, profile.mean_trip_min * 30)))
            if start + duration + IDLE_TAIL_MAX_S >= 86400:
                break
            hz = cfg.app_versions[r.app_version].sampling_hz
            trip = _trip_arrays(
                rng,
                r.device_id,
                midnight + pd.Timedelta(seconds=int(start)),
                duration,
                r.app_version,
                hz,
                r.riding_style,
                lat,
                lon,
                cfg.bbox,
            )
            trip["trip_id"] = np.full(
                len(trip["lat"]), f"{r.device_id}-{day:%Y%m%d}-{i:02d}", dtype=object
            )
            frames.append(trip)
            km += float(trip["speed_kmh"].mean()) * duration / 3600
            lat, lon = float(trip["lat"][-1]), float(trip["lon"][-1])
            next_free = start + duration + IDLE_TAIL_MAX_S + 60
            n_trips += 1
        summary.append((r.device_id, r.policy_id, n_trips, km))
    columns = [*TELEMETRY_COLUMNS, "trip_id"]
    telemetry = pd.DataFrame(
        {c: np.concatenate([f[c] for f in frames]) for c in columns} if frames else None,
        columns=columns,
    )
    telemetry["event_ts"] = pd.to_datetime(telemetry["event_ts"], utc=True)
    trip_summary = pd.DataFrame(summary, columns=["device_id", "policy_id", "trips", "km"])
    return telemetry, trip_summary
