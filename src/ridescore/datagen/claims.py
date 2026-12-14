"""Claims drawn from latent risk: the hidden truth the ML phase tries to recover.

Collision and third-party risk follow behaviour (riding style, km ridden), age, experience and
usage. Theft follows zone, garage, tracker and the motorcycle's value, and never riding style:
telemetry is expected to help predict collisions but not thefts.
"""

from __future__ import annotations

from datetime import date

import numpy as np
import pandas as pd

from ridescore.datagen.config import DatagenConfig
from ridescore.datagen.rng import day_rng

CLAIM_COLUMNS = ("claim_id", "policy_id", "occurrence_date", "claim_type", "amount", "status")
REFERENCE_KM_PER_DAY = 20.0
ZONE_THEFT = {
    "Z1": 1.6,
    "Z2": 1.2,
    "Z3": 0.8,
    "Z4": 1.4,
    "Z5": 1.0,
    "Z6": 0.7,
    "Z7": 1.3,
    "Z8": 0.9,
    "Z9": 0.6,
}


def _years_between(start: pd.Series, day: date) -> np.ndarray:
    return ((pd.Timestamp(day) - pd.to_datetime(start)).dt.days / 365.25).to_numpy()


def daily_hazards(world, trip_summary: pd.DataFrame, cfg: DatagenConfig, day: date) -> pd.DataFrame:
    """Daily claim probability per type for the policies in ``trip_summary`` (the active ones)."""
    df = (
        trip_summary[["policy_id", "km"]]
        .merge(world.policies[["policy_id", "policyholder_id", "motorcycle_id"]], on="policy_id")
        .merge(world.policyholders, on="policyholder_id")
        .merge(world.latent[["policyholder_id", "riding_style", "zone"]], on="policyholder_id")
        .merge(
            world.motorcycles[["motorcycle_id", "has_tracker", "insured_value"]], on="motorcycle_id"
        )
    )
    age = _years_between(df.birth_date, day)
    experience = _years_between(df.license_date, day)
    style = df.riding_style.to_numpy()
    km_factor = df.km.to_numpy() / REFERENCE_KM_PER_DAY
    profile = (
        np.where(age < 25, 1.5, np.where(age >= 60, 1.2, 1.0))
        * np.where(experience < 2, 1.4, 1.0)
        * np.where(df.usage_type == "delivery", 1.3, 1.0)
    )
    theft = (
        df.zone.map(ZONE_THEFT).to_numpy()
        * np.where(df.has_garage, 0.5, 1.0)
        * np.where(df.has_tracker, 0.4, 1.0)
        * np.sqrt(df.insured_value.to_numpy() / 25000)
    )
    rates = {k: v / 365 for k, v in cfg.claim_rates.items()}
    return pd.DataFrame(
        {
            "policy_id": df.policy_id,
            "collision": rates["collision"] * np.exp(2.0 * (style - 0.3)) * km_factor * profile,
            "third_party": rates["third_party"] * np.exp(1.0 * (style - 0.3)) * km_factor * profile,
            "theft": rates["theft"] * theft,
        }
    )


def simulate_claims(
    world, trip_summary: pd.DataFrame, cfg: DatagenConfig, day: date
) -> pd.DataFrame:
    rng = day_rng(cfg.seed, day, "claims")
    hazards = daily_hazards(world, trip_summary, cfg, day)
    values = hazards.merge(world.policies[["policy_id", "motorcycle_id"]], on="policy_id").merge(
        world.motorcycles[["motorcycle_id", "insured_value"]], on="motorcycle_id"
    )
    rows = []
    for claim_type in ("collision", "theft", "third_party"):
        hit = rng.random(len(hazards)) < np.clip(hazards[claim_type].to_numpy(), 0, 1)
        insured = values.insured_value.to_numpy()[hit]
        if claim_type == "theft":
            amount = insured * rng.uniform(0.9, 1.0, size=hit.sum())
        elif claim_type == "collision":
            amount = np.minimum(rng.lognormal(np.log(5000), 0.8, size=hit.sum()), insured)
        else:
            amount = rng.lognormal(np.log(8000), 0.9, size=hit.sum())
        for policy_id, value in zip(hazards.policy_id[hit], amount, strict=True):
            rows.append((policy_id, claim_type, round(float(value), 2)))
    claims = pd.DataFrame(rows, columns=["policy_id", "claim_type", "amount"])
    claims.insert(0, "claim_id", [f"CL{day:%Y%m%d}{i:04d}" for i in range(1, len(claims) + 1)])
    claims["occurrence_date"] = day.isoformat()
    claims["status"] = "open"
    return claims[list(CLAIM_COLUMNS)]
