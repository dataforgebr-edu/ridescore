"""Initial synthetic population: policyholders, motorcycles, policies, devices and latent traits.

Dates are ISO strings (``YYYY-MM-DD``): they serialize to JSON as-is and compare correctly as text.
The ``latent`` table is never written to the landing zone; it drives telemetry and claims.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

import numpy as np
import pandas as pd

from ridescore.datagen.config import Bbox, DatagenConfig
from ridescore.datagen.rng import day_rng

FIRST_NAMES = {
    "M": [
        "Joao",
        "Pedro",
        "Lucas",
        "Gabriel",
        "Rafael",
        "Bruno",
        "Diego",
        "Thiago",
        "Andre",
        "Felipe",
    ],
    "F": ["Ana", "Juliana", "Camila", "Fernanda", "Beatriz", "Larissa", "Patricia", "Aline"],
}
SURNAMES = [
    "Silva",
    "Santos",
    "Oliveira",
    "Souza",
    "Lima",
    "Pereira",
    "Costa",
    "Rodrigues",
    "Alves",
]
MARITAL = ["single", "married", "divorced", "widowed"]
# make, model, engine_cc, value of a new unit (BRL)
CATALOG = [
    ("Honda", "CG 160", 160, 16000),
    ("Honda", "Biz 125", 125, 13500),
    ("Yamaha", "Fazer 250", 250, 23000),
    ("Honda", "CB 500F", 500, 45000),
    ("Kawasaki", "Ninja 400", 399, 38000),
    ("Yamaha", "MT-07", 690, 60000),
    ("Triumph", "Street Triple", 765, 75000),
]
SMALL_BIKES = [0, 1, 2]
N_BROKERS = 40


@dataclass
class Population:
    policyholders: pd.DataFrame
    motorcycles: pd.DataFrame
    policies: pd.DataFrame
    devices: pd.DataFrame
    latent: pd.DataFrame


def _check_digit(digits: list[int]) -> int:
    weight = len(digits) + 1
    total = sum(d * (weight - i) for i, d in enumerate(digits))
    rest = total % 11
    return 0 if rest < 2 else 11 - rest


def cpf_is_valid(cpf: str) -> bool:
    digits = [int(c) for c in cpf if c.isdigit()]
    if len(digits) != 11 or len(set(digits)) == 1:
        return False
    return _check_digit(digits[:9]) == digits[9] and _check_digit(digits[:10]) == digits[10]


def _format_cpf(digits: list[int]) -> str:
    s = "".join(map(str, digits))
    return f"{s[:3]}.{s[3:6]}.{s[6:9]}-{s[9:]}"


def make_cpf(rng: np.random.Generator) -> str:
    digits = [int(d) for d in rng.integers(0, 10, size=9)]
    if len(set(digits)) == 1:
        digits[0] = (digits[0] + 1) % 10
    digits.append(_check_digit(digits))
    digits.append(_check_digit(digits))
    return _format_cpf(digits)


def zone_of(lat: np.ndarray, lon: np.ndarray, bbox: Bbox) -> np.ndarray:
    """3x3 grid over the bbox: Z1..Z3 is the southern row, Z7..Z9 the northern one."""
    row = np.clip(((np.asarray(lat) - bbox.lat_min) / (bbox.lat_max - bbox.lat_min) * 3), 0, 2.999)
    col = np.clip(((np.asarray(lon) - bbox.lon_min) / (bbox.lon_max - bbox.lon_min) * 3), 0, 2.999)
    return np.char.add("Z", (row.astype(int) * 3 + col.astype(int) + 1).astype(str))


def sales_region_of(zone: np.ndarray) -> np.ndarray:
    row = (np.char.lstrip(zone.astype(str), "Z").astype(int) - 1) // 3
    return np.array(["south", "center", "north"])[row]


def _iso(d: date) -> str:
    return d.isoformat()


def generate_population(cfg: DatagenConfig) -> Population:
    rng = day_rng(cfg.seed, cfg.start_date, "population")
    n = cfg.n_policyholders
    start = cfg.start_date
    ids = np.arange(1, n + 1)
    ph_id = [f"PH{i:06d}" for i in ids]

    usage_names = list(cfg.usage)
    usage = rng.choice(usage_names, size=n, p=[cfg.usage[u].share for u in usage_names])
    gender = rng.choice(["M", "F"], size=n, p=[0.85, 0.15])
    age_years = np.clip(18 + rng.gamma(2.5, 7.0, size=n), 18.1, 75)
    birth = [start - timedelta(days=int(a * 365.25)) for a in age_years]
    eighteenth = [date(b.year + 18, b.month, min(b.day, 28)) for b in birth]
    license_ = [e + timedelta(days=int(rng.uniform(0, (start - e).days))) for e in eighteenth]
    license_years = np.array([(start - lic).days / 365.25 for lic in license_])

    # Latent riding style: younger and less experienced riders are more aggressive.
    # Gender, marital status and children never enter it (governance decision).
    style = rng.beta(2, 5, size=n) + 0.15 * (age_years < 25) + 0.08 * (license_years < 2)
    style = np.clip(style, 0, 1)

    lat = rng.uniform(cfg.bbox.lat_min, cfg.bbox.lat_max, size=n)
    lon = rng.uniform(cfg.bbox.lon_min, cfg.bbox.lon_max, size=n)
    zone = zone_of(lat, lon, cfg.bbox)

    first = [rng.choice(FIRST_NAMES[g]) for g in gender]
    last = rng.choice(SURNAMES, size=n)
    cpf = [make_cpf(rng) for _ in range(n)]
    bad_cpf = rng.random(n) < cfg.noise.invalid_cpf
    cpf = [
        c[:-1] + str((int(c[-1]) + 1) % 10) if bad else c
        for c, bad in zip(cpf, bad_cpf, strict=True)
    ]
    email = [
        f"{f.lower()}.{s.lower()}{i}@example.com" for f, s, i in zip(first, last, ids, strict=True)
    ]
    email = [
        None if drop else e
        for e, drop in zip(email, rng.random(n) < cfg.noise.null_email, strict=True)
    ]
    zip_code = [f"0{z[1]}{rng.integers(0, 1000):03d}-{rng.integers(0, 1000):03d}" for z in zone]

    policyholders = pd.DataFrame(
        {
            "policyholder_id": ph_id,
            "cpf": cpf,
            "full_name": [f"{f} {s}" for f, s in zip(first, last, strict=True)],
            "email": email,
            "phone": [f"+55 11 9{rng.integers(0, 10**8):08d}" for _ in range(n)],
            "birth_date": [_iso(b) for b in birth],
            "gender": gender,
            "marital_status": rng.choice(MARITAL, size=n, p=[0.45, 0.40, 0.12, 0.03]),
            "has_children": rng.random(n) < 0.45,
            "address_line": [
                f"Rua {s} {rng.integers(1, 3000)}" for s in rng.choice(SURNAMES, size=n)
            ],
            "zip_code": zip_code,
            "license_date": [_iso(lic) for lic in license_],
            "usage_type": usage,
            "has_garage": rng.random(n) < np.where(usage == "delivery", 0.4, 0.65),
        }
    )

    model_idx = np.where(
        usage == "delivery",
        rng.choice(SMALL_BIKES, size=n),
        rng.choice(len(CATALOG), size=n, p=[0.25, 0.15, 0.2, 0.15, 0.1, 0.1, 0.05]),
    )
    bike_age = rng.integers(0, 13, size=n)
    new_value = np.array([CATALOG[i][3] for i in model_idx])
    insured_value = np.round(new_value * 0.9**bike_age, -2)
    mc_id = [f"MC{i:06d}" for i in ids]
    motorcycles = pd.DataFrame(
        {
            "motorcycle_id": mc_id,
            "make": [CATALOG[i][0] for i in model_idx],
            "model": [CATALOG[i][1] for i in model_idx],
            "engine_cc": [CATALOG[i][2] for i in model_idx],
            "year": start.year - bike_age,
            "insured_value": insured_value,
            "has_tracker": rng.random(n) < np.where(insured_value > 30000, 0.6, 0.25),
        }
    )

    policy_start = [start - timedelta(days=int(d)) for d in rng.integers(0, 365, size=n)]
    po_id = [f"PO{i:06d}" for i in ids]
    policies = pd.DataFrame(
        {
            "policy_id": po_id,
            "policyholder_id": ph_id,
            "motorcycle_id": mc_id,
            "start_date": [_iso(s) for s in policy_start],
            "end_date": [_iso(s + timedelta(days=365)) for s in policy_start],
            "status": "active",
            "sales_region": sales_region_of(zone),
            "broker_id": [f"BR{b:03d}" for b in rng.integers(1, N_BROKERS + 1, size=n)],
            "premium": np.round(insured_value * rng.uniform(0.035, 0.06, size=n), 2),
        }
    )

    versions = list(cfg.app_versions)
    devices = pd.DataFrame(
        {
            "device_id": [f"DV{i:06d}" for i in ids],
            "policy_id": po_id,
            "valid_from": policies.start_date,
            "valid_to": None,
            "app_version": rng.choice(
                versions, size=n, p=[cfg.app_versions[v].share for v in versions]
            ),
        }
    )

    latent = pd.DataFrame(
        {
            "policyholder_id": ph_id,
            "riding_style": style,
            "home_lat": lat,
            "home_lon": lon,
            "zone": zone,
        }
    )
    return Population(policyholders, motorcycles, policies, devices, latent)
