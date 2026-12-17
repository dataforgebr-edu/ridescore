"""Trip segmentation of raw telemetry points (pure pandas; runs per device-day on Spark).

A trip is a run of *moving* points (speed >= MOVING_KMH) with no break longer than TRIP_GAP_S
between consecutive moving points. Stationary points inside that span belong to the trip; the
stationary tail after the last moving point (engine off, app still on) does not. Signal gaps
shorter than TRIP_GAP_S therefore do not split a trip.
"""

import numpy as np
import pandas as pd

MOVING_KMH = 3.0
TRIP_GAP_S = 600
GPS_MAX_ACCURACY_M = 100.0
GPS_MAX_IMPLIED_KMH = 250.0
EARTH_RADIUS_KM = 6371.0
NUMERIC_COLUMNS = ("lat", "lon", "gps_accuracy_m", "speed_kmh", "accel_x", "accel_y", "accel_z")

TRIP_COLUMNS = (
    "trip_id",
    "device_id",
    "event_date",
    "start_ts",
    "end_ts",
    "duration_s",
    "distance_km",
    "n_points",
    "gps_outliers",
    "avg_speed_kmh",
    "max_speed_kmh",
    "app_version",
    "sampling_rate_hz",
)


def haversine_km(lat1, lon1, lat2, lon2) -> np.ndarray:
    lat1, lon1, lat2, lon2 = (
        np.radians(np.asarray(x, dtype=float)) for x in (lat1, lon1, lat2, lon2)
    )
    a = (
        np.sin((lat2 - lat1) / 2) ** 2
        + np.cos(lat1) * np.cos(lat2) * np.sin((lon2 - lon1) / 2) ** 2
    )
    return 2 * EARTH_RADIUS_KM * np.arcsin(np.sqrt(a))


def _implied_kmh(lat, lon, ts) -> np.ndarray:
    """Speed implied by the move from the previous point (NaN for the first one)."""
    km = haversine_km(lat.shift(), lon.shift(), lat, lon)
    hours = ts.diff().dt.total_seconds().to_numpy() / 3600
    with np.errstate(divide="ignore", invalid="ignore"):
        return km / hours


def prepare_points(df: pd.DataFrame) -> pd.DataFrame:
    """Deduplicate by (device_id, event_ts), sort, and flag usable GPS positions.

    A position is unusable when it is missing, its reported accuracy is >= GPS_MAX_ACCURACY_M,
    or it is an isolated spike: the implied speed both into and out of it is above
    GPS_MAX_IMPLIED_KMH.
    """
    out = df.assign(event_ts=pd.to_datetime(df["event_ts"], utc=True))
    for col in NUMERIC_COLUMNS:  # a value Spark could not parse arrives as null
        out[col] = pd.to_numeric(out[col], errors="coerce")
    out = out.drop_duplicates(["device_id", "event_ts"]).sort_values(["device_id", "event_ts"])
    out = out.reset_index(drop=True)

    valid = out["lat"].notna() & out["lon"].notna() & (out["gps_accuracy_m"] < GPS_MAX_ACCURACY_M)
    candidates = out[valid]
    by_device = candidates.groupby("device_id", sort=False)
    into = pd.Series(np.nan, index=candidates.index)
    for _, g in by_device:
        into[g.index] = _implied_kmh(g["lat"], g["lon"], g["event_ts"])
    out_of = into.groupby(candidates["device_id"]).shift(-1)
    spike = (into > GPS_MAX_IMPLIED_KMH) & (out_of > GPS_MAX_IMPLIED_KMH)
    valid[spike[spike].index] = False

    out["gps_valid"] = valid
    out["event_date"] = out["event_ts"].dt.date
    return out


def segment_trips(points: pd.DataFrame) -> pd.DataFrame:
    """Points that belong to a trip, with a deterministic ``trip_id`` column."""
    moving = points[points["speed_kmh"] >= MOVING_KMH]
    if moving.empty:
        return points.iloc[0:0].assign(trip_id=pd.Series(dtype=object))
    gap = moving["event_ts"].diff().dt.total_seconds()
    new_trip = (gap > TRIP_GAP_S) | (moving["device_id"] != moving["device_id"].shift())
    spans = (
        moving.assign(n=new_trip.cumsum())
        .groupby("n")
        .agg(device_id=("device_id", "first"), start=("event_ts", "min"), end=("event_ts", "max"))
        .sort_values("start")
    )
    spans["trip_id"] = spans["device_id"] + "-" + spans["start"].dt.strftime("%Y%m%dT%H%M%S")

    joined = pd.merge_asof(
        points.sort_values("event_ts"),
        spans[["device_id", "start", "end", "trip_id"]],
        left_on="event_ts",
        right_on="start",
        by="device_id",
        direction="backward",
    )
    inside = joined["trip_id"].notna() & (joined["event_ts"] <= joined["end"])
    out = joined[inside].drop(columns=["start", "end"])
    return out.sort_values(["device_id", "event_ts"]).reset_index(drop=True)


def _distance_km(trip: pd.DataFrame) -> float:
    pos = trip[trip["gps_valid"]]
    return float(
        np.nansum(haversine_km(pos["lat"].shift(), pos["lon"].shift(), pos["lat"], pos["lon"]))
    )


def summarize_trips(points: pd.DataFrame) -> pd.DataFrame:
    """One row per trip (TRIP_COLUMNS) from the output of segment_trips."""
    if points.empty:
        return pd.DataFrame(columns=list(TRIP_COLUMNS))
    g = points.groupby("trip_id", sort=True)
    trips = g.agg(
        device_id=("device_id", "first"),
        start_ts=("event_ts", "min"),
        end_ts=("event_ts", "max"),
        n_points=("event_ts", "size"),
        gps_valid=("gps_valid", "sum"),
        avg_speed_kmh=("speed_kmh", "mean"),
        max_speed_kmh=("speed_kmh", "max"),
        app_version=("app_version", "first"),
        sampling_rate_hz=("sampling_rate_hz", "median"),
    )
    trips["distance_km"] = g[["lat", "lon", "gps_valid"]].apply(_distance_km)
    trips["gps_outliers"] = trips["n_points"] - trips.pop("gps_valid")
    trips["event_date"] = trips["start_ts"].dt.date
    trips["duration_s"] = (trips["end_ts"] - trips["start_ts"]).dt.total_seconds()
    return trips.reset_index()[list(TRIP_COLUMNS)]
