"""Generator parameters: versioned YAML defaults, optional overrides, validation."""

from __future__ import annotations

import copy
import hashlib
from dataclasses import dataclass
from datetime import date
from importlib import resources
from pathlib import Path
from typing import Any

import yaml


@dataclass(frozen=True)
class Bbox:
    lat_min: float
    lat_max: float
    lon_min: float
    lon_max: float


@dataclass(frozen=True)
class UsageProfile:
    share: float
    trips_per_day: float
    mean_trip_min: float


@dataclass(frozen=True)
class AppVersion:
    share: float
    sampling_hz: float


@dataclass(frozen=True)
class NoiseRates:
    gps_jump: float
    signal_gap: float
    duplicate: float
    out_of_order: float
    corrupt_field: float
    idle_tail: float
    invalid_cpf: float
    null_email: float


@dataclass(frozen=True)
class DatagenConfig:
    seed: int
    start_date: date
    backfill_days: int
    n_policyholders: int
    telemetry_shards: int
    bbox: Bbox
    usage: dict[str, UsageProfile]
    app_versions: dict[str, AppVersion]
    noise: NoiseRates
    delay_probs: dict[int, float]
    claim_rates: dict[str, float]
    endorsement_rates: dict[str, float]


def _merge(base: dict, overrides: dict) -> dict:
    out = copy.deepcopy(base)
    for key, value in overrides.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict) and key != "delay_probs":
            out[key] = _merge(out[key], value)
        else:
            out[key] = value
    return out


def _check_probability(name: str, value: float) -> None:
    if not 0.0 <= value <= 1.0:
        raise ValueError(f"{name} must be within [0, 1], got {value}")


def _check_sums_to_one(name: str, values: list[float]) -> None:
    if abs(sum(values) - 1.0) > 1e-9:
        raise ValueError(f"{name} must sum to 1, got {sum(values)}")


def load_config(path: Path | None = None, **overrides: Any) -> DatagenConfig:
    """Load the YAML (packaged defaults when path is None), apply overrides and validate."""
    if path is None:
        text = resources.files("ridescore.datagen").joinpath("default_config.yml").read_text()
    else:
        text = Path(path).read_text(encoding="utf-8")
    raw = _merge(yaml.safe_load(text), overrides)

    cfg = DatagenConfig(
        seed=int(raw["seed"]),
        start_date=raw["start_date"],
        backfill_days=int(raw["backfill_days"]),
        n_policyholders=int(raw["n_policyholders"]),
        telemetry_shards=int(raw["telemetry_shards"]),
        bbox=Bbox(**raw["bbox"]),
        usage={k: UsageProfile(**v) for k, v in raw["usage"].items()},
        app_versions={str(k): AppVersion(**v) for k, v in raw["app_versions"].items()},
        noise=NoiseRates(**raw["noise"]),
        delay_probs={int(k): float(v) for k, v in raw["delay_probs"].items()},
        claim_rates={k: float(v) for k, v in raw["claim_rates"].items()},
        endorsement_rates={k: float(v) for k, v in raw["endorsement_rates"].items()},
    )

    if cfg.n_policyholders < 1 or cfg.backfill_days < 1 or cfg.telemetry_shards < 1:
        raise ValueError("n_policyholders, backfill_days and telemetry_shards must be >= 1")
    for name, value in vars(cfg.noise).items():
        _check_probability(f"noise.{name}", value)
    for name, value in cfg.endorsement_rates.items():
        _check_probability(f"endorsement_rates.{name}", value)
    _check_sums_to_one("delay_probs", list(cfg.delay_probs.values()))
    _check_sums_to_one("usage shares", [u.share for u in cfg.usage.values()])
    _check_sums_to_one("app_versions shares", [a.share for a in cfg.app_versions.values()])
    return cfg


def config_fingerprint(cfg: DatagenConfig) -> str:
    """Short hash of every parameter: any change means a different synthetic world."""
    return hashlib.sha256(repr(cfg).encode()).hexdigest()[:16]
