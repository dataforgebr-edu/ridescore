from datetime import date

import numpy as np

from ridescore.datagen.config import load_config
from ridescore.datagen.population import cpf_is_valid, generate_population, make_cpf


def test_cpf_validation():
    assert cpf_is_valid("529.982.247-25")
    assert not cpf_is_valid("529.982.247-24")
    assert not cpf_is_valid("111.111.111-11")
    rng = np.random.default_rng(1)
    assert all(cpf_is_valid(make_cpf(rng)) for _ in range(100))


def test_population_is_consistent():
    cfg = load_config(n_policyholders=200)
    pop = generate_population(cfg)
    for table in (pop.policyholders, pop.motorcycles, pop.policies, pop.devices, pop.latent):
        assert len(table) == 200
    assert set(pop.policies.policyholder_id) == set(pop.policyholders.policyholder_id)
    assert set(pop.policies.motorcycle_id) == set(pop.motorcycles.motorcycle_id)
    assert set(pop.devices.policy_id) == set(pop.policies.policy_id)

    start = cfg.start_date
    for birth, lic in zip(
        pop.policyholders.birth_date, pop.policyholders.license_date, strict=True
    ):
        b, lic_date = date.fromisoformat(birth), date.fromisoformat(lic)
        eighteenth = date(b.year + 18, b.month, min(b.day, 28))
        assert eighteenth <= date(start.year - 0, start.month, start.day)
        assert lic_date >= eighteenth


def test_style_independent_of_gender():
    pop = generate_population(load_config(n_policyholders=5000))
    style = pop.latent.set_index("policyholder_id").riding_style
    gender = pop.policyholders.set_index("policyholder_id").gender
    means = style.groupby(gender).mean()
    assert abs(means["M"] - means["F"]) < 0.03
