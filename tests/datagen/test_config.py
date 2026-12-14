from datetime import date

import pytest

from ridescore.datagen.config import load_config


def test_loads_defaults_and_overrides():
    cfg = load_config()
    assert cfg.seed == 20261201
    assert cfg.start_date == date(2025, 12, 1)
    assert cfg.backfill_days == 365
    assert load_config(n_policyholders=50).n_policyholders == 50
    assert load_config(noise={"duplicate": 0.5}).noise.duplicate == 0.5
    assert load_config(noise={"duplicate": 0.5}).noise.gps_jump == cfg.noise.gps_jump


@pytest.mark.parametrize(
    "override",
    [
        {"noise": {"gps_jump": 1.5}},
        {"delay_probs": {0: 0.5, 1: 0.2}},
    ],
)
def test_rejects_invalid_config(override):
    with pytest.raises(ValueError):
        load_config(**override)
