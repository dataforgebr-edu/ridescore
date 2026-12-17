"""Riding events (harsh braking/acceleration, sharp turns, speeding) from trip points.

Thresholds sit well above the sensor noise of the generator (sd 0.3 m/s^2) and below the peak of
its harsh manoeuvres; with 5-10 s sampling some manoeuvres are missed, as in a real app.
Consecutive points of the same kind in a trip form a single event.
"""

import pandas as pd

HARSH_BRAKE_MS2 = -3.5
HARSH_ACCEL_MS2 = 3.5
SHARP_TURN_MS2 = 3.0
SPEEDING_KMH = 70.0

EVENT_COLUMNS = (
    "event_id",
    "trip_id",
    "device_id",
    "event_date",
    "event_type",
    "start_ts",
    "end_ts",
    "peak_value",
    "n_points",
)

# event_type -> (signal column, predicate on the signal)
RULES = {
    "harsh_brake": ("accel_x", lambda s: s <= HARSH_BRAKE_MS2),
    "harsh_accel": ("accel_x", lambda s: s >= HARSH_ACCEL_MS2),
    "sharp_turn": ("accel_y", lambda s: s.abs() >= SHARP_TURN_MS2),
    "speeding": ("speed_kmh", lambda s: s > SPEEDING_KMH),
}


def detect_events(points: pd.DataFrame) -> pd.DataFrame:
    """One row per event (EVENT_COLUMNS) from the output of segment_trips."""
    points = points.sort_values(["trip_id", "event_ts"]).reset_index(drop=True)
    frames = []
    for event_type, (column, rule) in RULES.items():
        signal = points[column]
        hit = rule(signal).fillna(False).astype(bool)
        if not hit.any():
            continue
        starts = hit & ~(
            hit.shift(fill_value=False) & (points["trip_id"] == points["trip_id"].shift())
        )
        run = starts.cumsum()[hit]
        flagged = points[hit].assign(run=run, magnitude=signal[hit].abs())
        peak_idx = flagged.groupby("run")["magnitude"].idxmax()
        events = flagged.groupby("run").agg(
            trip_id=("trip_id", "first"),
            device_id=("device_id", "first"),
            event_date=("event_date", "first"),
            start_ts=("event_ts", "min"),
            end_ts=("event_ts", "max"),
            n_points=("event_ts", "size"),
        )
        events["peak_value"] = signal.loc[peak_idx.to_numpy()].to_numpy()
        events["event_type"] = event_type
        frames.append(events)
    if not frames:
        return pd.DataFrame(columns=list(EVENT_COLUMNS))
    out = pd.concat(frames, ignore_index=True)
    out["event_id"] = (
        out["trip_id"] + "-" + out["event_type"] + "-" + out["start_ts"].dt.strftime("%H%M%S")
    )
    return out.sort_values(["trip_id", "start_ts", "event_type"]).reset_index(drop=True)[
        list(EVENT_COLUMNS)
    ]
