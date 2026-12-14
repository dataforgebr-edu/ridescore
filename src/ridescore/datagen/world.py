"""Current state of the synthetic world and its daily endorsements (the CDC feed).

``advance_day`` applies one simulated day of changes and returns only the rows that changed,
each stamped with ``updated_at``: the shape AUTO CDC consumes to build SCD2 history.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date, timedelta

import numpy as np
import pandas as pd

from ridescore.datagen.config import DatagenConfig
from ridescore.datagen.population import (
    CATALOG,
    SURNAMES,
    generate_population,
    sales_region_of,
    zone_of,
)
from ridescore.datagen.rng import day_rng

ENTITY_TABLES = {
    "policyholder": "policyholders",
    "motorcycle": "motorcycles",
    "policy": "policies",
    "device": "devices",
}


@dataclass
class World:
    policyholders: pd.DataFrame
    motorcycles: pd.DataFrame
    policies: pd.DataFrame
    devices: pd.DataFrame
    latent: pd.DataFrame
    day: date | None = None


def initial_world(cfg: DatagenConfig) -> World:
    pop = generate_population(cfg)
    return World(pop.policyholders, pop.motorcycles, pop.policies, pop.devices, pop.latent)


def _stamp(df: pd.DataFrame, rng: np.random.Generator, day: date) -> pd.DataFrame:
    seconds = rng.integers(0, 86400, size=len(df))
    stamps = [
        f"{day.isoformat()}T{s // 3600:02d}:{s // 60 % 60:02d}:{s % 60:02d}Z" for s in seconds
    ]
    return df.assign(updated_at=pd.Series(stamps, index=df.index, dtype=object)).reset_index(
        drop=True
    )


def _new_motorcycles(rng: np.random.Generator, first_id: int, n: int, year: int) -> pd.DataFrame:
    idx = rng.integers(0, len(CATALOG), size=n)
    age = rng.integers(0, 6, size=n)
    value = np.round(np.array([CATALOG[i][3] for i in idx]) * 0.9**age, -2)
    return pd.DataFrame(
        {
            "motorcycle_id": [f"MC{first_id + k:06d}" for k in range(n)],
            "make": [CATALOG[i][0] for i in idx],
            "model": [CATALOG[i][1] for i in idx],
            "engine_cc": [CATALOG[i][2] for i in idx],
            "year": year - age,
            "insured_value": value,
            "has_tracker": rng.random(n) < np.where(value > 30000, 0.6, 0.25),
        }
    )


def advance_day(
    world: World, cfg: DatagenConfig, day: date
) -> tuple[World, dict[str, pd.DataFrame]]:
    """Apply the endorsements of ``day``; the first simulated day emits the full snapshot."""
    rng = day_rng(cfg.seed, day, "endorsements")
    if world.day is None:
        changes = {e: _stamp(getattr(world, t), rng, day) for e, t in ENTITY_TABLES.items()}
        return replace(world, day=day), changes

    rates = cfg.endorsement_rates
    iso = day.isoformat()
    ph = world.policyholders.copy()
    mc = world.motorcycles
    po = world.policies.copy()
    latent = world.latent.copy()
    n = len(po)

    active = (po.status == "active").to_numpy()
    zip_change = active & (rng.random(n) < rates["zip_change"])
    swap = active & (rng.random(n) < rates["motorcycle_swap"])
    cancel = active & (rng.random(n) < rates["cancellation"])
    due = active & ~cancel & (po.end_date <= iso).to_numpy()
    renew = due & (rng.random(n) < rates["renewal"])

    # Policies, policyholders and latent rows share the same positional order.
    if zip_change.any():
        k = int(zip_change.sum())
        lat = rng.uniform(cfg.bbox.lat_min, cfg.bbox.lat_max, size=k)
        lon = rng.uniform(cfg.bbox.lon_min, cfg.bbox.lon_max, size=k)
        zone = zone_of(lat, lon, cfg.bbox)
        latent.loc[zip_change, "home_lat"] = lat
        latent.loc[zip_change, "home_lon"] = lon
        latent.loc[zip_change, "zone"] = zone
        ph.loc[zip_change, "zip_code"] = [
            f"0{z[1]}{rng.integers(0, 1000):03d}-{rng.integers(0, 1000):03d}" for z in zone
        ]
        ph.loc[zip_change, "address_line"] = [
            f"Rua {s} {rng.integers(1, 3000)}" for s in rng.choice(SURNAMES, size=k)
        ]
        po.loc[zip_change, "sales_region"] = sales_region_of(zone)

    new_mc = _new_motorcycles(rng, len(mc) + 1, int(swap.sum()), day.year)
    po.loc[swap, "motorcycle_id"] = new_mc.motorcycle_id.to_numpy()
    po.loc[cancel, ["status", "end_date"]] = ["cancelled", iso]
    po.loc[renew, "end_date"] = [
        (date.fromisoformat(e) + timedelta(days=365)).isoformat() for e in po.end_date[renew]
    ]
    po.loc[due & ~renew, "status"] = "expired"

    policy_changed = zip_change | swap | cancel | due
    changes = {
        "policyholder": _stamp(ph[zip_change], rng, day),
        "motorcycle": _stamp(new_mc, rng, day),
        "policy": _stamp(po[policy_changed], rng, day),
        "device": _stamp(world.devices.iloc[0:0], rng, day),
    }
    new_world = World(
        policyholders=ph,
        motorcycles=pd.concat([mc, new_mc], ignore_index=True),
        policies=po,
        devices=world.devices,
        latent=latent,
        day=day,
    )
    return new_world, changes
