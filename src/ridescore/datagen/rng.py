"""Deterministic random streams: one independent generator per (seed, simulated day, stream)."""

import zlib
from datetime import date

import numpy as np


def day_rng(seed: int, day: date, stream: str) -> np.random.Generator:
    """Same (seed, day, stream) always yields the same sequence; any change yields another."""
    return np.random.default_rng([seed, day.toordinal(), zlib.crc32(stream.encode())])
