import pandas as pd
import pytest

from ridescore.datagen.claims import daily_hazards
from ridescore.datagen.config import load_config
from ridescore.datagen.world import advance_day, initial_world

CFG = load_config(n_policyholders=2)
DAY = CFG.start_date


@pytest.fixture
def world():
    w, _ = advance_day(initial_world(CFG), CFG, DAY)
    return w


def _hazard(world, **changes):
    w = world
    for table, column, value in changes.values():
        df = getattr(w, table).copy()
        df[column] = value
        setattr(w, table, df)
    summary = pd.DataFrame(
        {
            "device_id": w.devices.device_id,
            "policy_id": w.policies.policy_id,
            "trips": 2,
            "km": 20.0,
        }
    )
    return daily_hazards(w, summary, CFG, DAY).iloc[0]


def test_behavior_drives_collision_not_theft(world):
    calm = _hazard(world, s=("latent", "riding_style", 0.1))
    aggressive = _hazard(world, s=("latent", "riding_style", 0.9))
    assert aggressive.collision > 1.5 * calm.collision
    assert aggressive.theft == calm.theft


def test_garage_and_tracker_reduce_theft(world):
    exposed = _hazard(
        world, g=("policyholders", "has_garage", False), t=("motorcycles", "has_tracker", False)
    )
    protected = _hazard(
        world, g=("policyholders", "has_garage", True), t=("motorcycles", "has_tracker", True)
    )
    assert protected.theft < 0.5 * exposed.theft
