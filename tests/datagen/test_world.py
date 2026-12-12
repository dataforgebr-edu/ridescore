from datetime import timedelta

from ridescore.datagen.config import load_config
from ridescore.datagen.world import advance_day, initial_world


def test_endorsements_produce_cdc_updates():
    rates = {"zip_change": 1.0, "motorcycle_swap": 1.0, "cancellation": 1.0}
    cfg = load_config(n_policyholders=20, endorsement_rates=rates)
    day1, day2 = cfg.start_date, cfg.start_date + timedelta(days=1)

    world, first = advance_day(initial_world(cfg), cfg, day1)
    assert {k: len(v) for k, v in first.items()} == {
        "policyholder": 20,
        "motorcycle": 20,
        "policy": 20,
        "device": 20,
    }

    _, changes = advance_day(world, cfg, day2)
    before = first["policyholder"].set_index("policyholder_id").zip_code
    after = changes["policyholder"].set_index("policyholder_id").zip_code
    assert set(after.index) == set(before.index)
    assert (after != before.loc[after.index]).any()

    policies = changes["policy"]
    assert (policies.status == "cancelled").all()
    assert set(policies.motorcycle_id) <= set(changes["motorcycle"].motorcycle_id)
    assert not set(policies.motorcycle_id) & set(first["motorcycle"].motorcycle_id)

    for df in changes.values():
        assert df.updated_at.str.startswith(day2.isoformat()).all()
