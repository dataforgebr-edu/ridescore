"""Landing-zone contract: arrival-dated JSON Lines files and the outbox for late data.

Layout: ``{root}/{entity}/date={arrival}/part-{event_day:%Y%m%d}-{shard:03d}.json.gz``.
Late files wait in ``{root}/_pending/release={arrival}/{entity}/`` until the simulated clock
reaches their arrival date. Spark and Auto Loader skip names starting with ``_`` or ``.``.
"""

from __future__ import annotations

import os
import shutil
import tempfile
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

ENTITIES = ("policyholder", "motorcycle", "policy", "device", "telemetry", "claim")
PENDING = "_pending"
# mtime=0 makes the gzip bytes depend only on the content: reruns produce identical files.
GZIP = {"method": "gzip", "compresslevel": 1, "mtime": 0}


def _file_name(event_day: date, shard: int) -> str:
    return f"part-{event_day:%Y%m%d}-{shard:03d}.json.gz"


def arrival_path(root: Path, entity: str, arrival: date, event_day: date, shard: int) -> Path:
    return Path(root) / entity / f"date={arrival.isoformat()}" / _file_name(event_day, shard)


def assign_delays(
    df: pd.DataFrame, delay_probs: dict[int, float], rng: np.random.Generator, key: str = "trip_id"
) -> pd.Series:
    """Arrival delay in days per row; every row sharing ``key`` (a whole trip) gets the same one."""
    keys = df[key].unique()
    delays = rng.choice(list(delay_probs), size=len(keys), p=list(delay_probs.values()))
    return df[key].map(dict(zip(keys, delays, strict=True))).astype(int)


def write_jsonl_gz(df: pd.DataFrame, path: Path) -> int:
    """Compress on local disk, then copy once into place under a hidden name and rename.

    On a UC volume every write is a network upload, so the file is built locally first;
    the hidden name keeps readers (which skip names starting with ".") off a partial file.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as scratch:
        local = Path(scratch) / path.name
        df.to_json(
            local, orient="records", lines=True, date_format="iso", date_unit="s", compression=GZIP
        )
        hidden = path.parent / f".{path.name}.tmp"
        shutil.copyfile(local, hidden)
        os.replace(hidden, path)
    return len(df)


def stage_pending(
    root: Path, entity: str, df: pd.DataFrame, event_day: date, release: date, shard: int
) -> Path:
    path = (
        Path(root)
        / PENDING
        / f"release={release.isoformat()}"
        / entity
        / _file_name(event_day, shard)
    )
    write_jsonl_gz(df, path)
    return path


def release_pending(root: Path, up_to: date) -> list[Path]:
    """Move every pending file whose release date is <= ``up_to`` into its arrival folder."""
    released = []
    pending = Path(root) / PENDING
    if not pending.exists():
        return released
    for release_dir in sorted(pending.glob("release=*")):
        release = date.fromisoformat(release_dir.name.removeprefix("release="))
        if release > up_to:
            continue
        for file in sorted(release_dir.glob("*/*.json.gz")):
            target = Path(root) / file.parent.name / f"date={release.isoformat()}" / file.name
            target.parent.mkdir(parents=True, exist_ok=True)
            os.replace(file, target)
            released.append(target)
        for entity_dir in release_dir.iterdir():
            entity_dir.rmdir()
        release_dir.rmdir()
    return released
