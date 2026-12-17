import gzip
import json
from datetime import timedelta

from ridescore.datagen.config import load_config
from ridescore.datagen.landing import ENTITIES
from ridescore.datagen.runner import run_days
from ridescore.pipeline.schemas import SCHEMAS


def test_schemas_match_generator_output(tmp_path):
    """The pipeline's explicit schemas are the landing contract: a renamed field breaks here."""
    cfg = load_config(
        n_policyholders=20, claim_rates={"collision": 40.0, "theft": 40.0, "third_party": 40.0}
    )
    run_days(cfg, tmp_path, [cfg.start_date + timedelta(days=i) for i in range(3)])

    assert set(SCHEMAS) == set(ENTITIES)
    for entity in ENTITIES:
        first_file = next((tmp_path / entity).rglob("*.json.gz"))
        with gzip.open(first_file, "rt") as fh:
            keys = set(json.loads(fh.readline()))
        assert set(SCHEMAS[entity].fieldNames()) == keys, entity
