"""Day-by-day orchestration of the synthetic world (pure Python, no Spark).

A simulated day depends only on (seed, day): running N days at once writes exactly the same
files as N runs of one day, so a failed job can simply be rerun.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path

import pandas as pd

from ridescore.datagen.claims import simulate_claims
from ridescore.datagen.config import DatagenConfig
from ridescore.datagen.landing import (
    PENDING,
    arrival_path,
    assign_delays,
    release_pending,
    stage_pending,
    write_jsonl_gz,
)
from ridescore.datagen.noise import apply_noise
from ridescore.datagen.rng import day_rng
from ridescore.datagen.trips import simulate_day_telemetry
from ridescore.datagen.world import World, advance_day, initial_world


class ConfigMismatchError(RuntimeError):
    """The stored generator state was produced by another seed or calendar."""


@dataclass
class RunReport:
    days: list[date] = field(default_factory=list)
    rows: Counter = field(default_factory=Counter)
    files: int = 0
    pending_files: int = 0


def plan_run(last_day: date | None, cfg: DatagenConfig, days: int) -> list[date]:
    """Remaining backfill days if the backfill is incomplete, otherwise the next ``days`` days."""
    backfill = [cfg.start_date + timedelta(days=i) for i in range(cfg.backfill_days)]
    if last_day is None:
        return backfill
    if last_day < backfill[-1]:
        return [d for d in backfill if d > last_day]
    return [last_day + timedelta(days=i) for i in range(1, days + 1)]


def replay_world(cfg: DatagenConfig, up_to: date) -> World:
    """Rebuild the registry state at the end of ``up_to`` (endorsements only: cheap)."""
    world = initial_world(cfg)
    day = cfg.start_date
    while day <= up_to:
        world, _ = advance_day(world, cfg, day)
        day += timedelta(days=1)
    return world


def _deliver(
    root: Path, entity: str, df: pd.DataFrame, day: date, delays: pd.Series, shards: pd.Series
) -> tuple[int, int]:
    """Write on-time rows to today's arrival folder and stage late ones; returns (rows, files)."""
    rows = files = 0
    for (delay, shard), part in df.groupby([delays, shards], sort=True):
        if delay == 0:
            write_jsonl_gz(part, arrival_path(root, entity, day, day, shard))
        else:
            stage_pending(root, entity, part, day, day + timedelta(days=int(delay)), shard)
        rows += len(part)
        files += 1
    return rows, files


def run_days(
    cfg: DatagenConfig, root: Path, days: list[date], world: World | None = None
) -> RunReport:
    root = Path(root)
    if world is None:
        first = days[0]
        world = (
            initial_world(cfg)
            if first == cfg.start_date
            else replay_world(cfg, first - timedelta(days=1))
        )
    report = RunReport()
    for day in days:
        world, changes = advance_day(world, cfg, day)
        for entity, df in changes.items():
            if len(df):
                report.rows[entity] += write_jsonl_gz(df, arrival_path(root, entity, day, day, 0))
                report.files += 1

        telemetry, summary = simulate_day_telemetry(world, cfg, day)
        telemetry = apply_noise(telemetry, cfg.noise, day_rng(cfg.seed, day, "noise"))
        delays = assign_delays(telemetry, cfg.delay_probs, day_rng(cfg.seed, day, "delays"))
        shards = telemetry.device_id.str[2:].astype(int) % cfg.telemetry_shards
        rows, files = _deliver(
            root, "telemetry", telemetry.drop(columns="trip_id"), day, delays, shards
        )
        report.rows["telemetry"] += rows
        report.files += files

        claims = simulate_claims(world, summary, cfg, day)
        if len(claims):
            claim_delays = assign_delays(
                claims, cfg.delay_probs, day_rng(cfg.seed, day, "claim_delays"), key="claim_id"
            )
            rows, files = _deliver(root, "claim", claims, day, claim_delays, claim_delays * 0)
            report.rows["claim"] += rows
            report.files += files

        release_pending(root, day)
        report.days.append(day)
    report.pending_files = sum(1 for _ in (root / PENDING).rglob("*.json.gz"))
    return report
