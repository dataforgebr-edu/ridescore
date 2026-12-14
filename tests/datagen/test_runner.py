from datetime import date, timedelta

import pandas as pd

from ridescore.datagen.config import load_config
from ridescore.datagen.runner import plan_run, run_days


def _tree(root):
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*.json.gz")}


def test_incremental_equals_batch(tmp_path):
    cfg = load_config(n_policyholders=30, backfill_days=6, delay_probs={0: 0.6, 1: 0.2, 5: 0.2})
    days = [cfg.start_date + timedelta(days=i) for i in range(6)]
    assert plan_run(None, cfg, days=1) == days  # backfill
    assert plan_run(days[2], cfg, days=1) == days[3:]  # a sliced backfill resumes
    assert plan_run(days[5], cfg, days=2) == [days[5] + timedelta(days=i) for i in (1, 2)]

    run_days(cfg, tmp_path / "batch", days)
    run_days(cfg, tmp_path / "incr", days[:3])
    run_days(cfg, tmp_path / "incr", days[3:])

    batch, incr = _tree(tmp_path / "batch"), _tree(tmp_path / "incr")
    assert any(k.startswith("_pending/") for k in batch)
    assert batch.keys() == incr.keys()
    assert batch == incr


def test_every_noise_type_present(tmp_path):
    cfg = load_config(
        n_policyholders=30,
        noise={"gps_jump": 0.05, "duplicate": 0.05, "out_of_order": 0.05, "corrupt_field": 0.05},
        delay_probs={0: 0.5, 1: 0.2, 5: 0.3},
        endorsement_rates={"zip_change": 0.2},
    )
    run_days(cfg, tmp_path, [cfg.start_date + timedelta(days=i) for i in range(8)])

    files = sorted((tmp_path / "telemetry").rglob("*.json.gz"))
    tel = pd.concat([pd.read_json(f, lines=True, dtype=False) for f in files], ignore_index=True)
    assert tel.duplicated(["device_id", "event_ts"]).any()
    assert (pd.to_numeric(tel.gps_accuracy_m, errors="coerce") >= 100).any()
    assert tel.astype(str).isin(["N/A"]).any().any()
    assert any(not pd.read_json(f, lines=True).event_ts.is_monotonic_increasing for f in files)

    def lateness(f):
        arrival = date.fromisoformat(f.parent.name.removeprefix("date="))
        event = date.fromisoformat(f"{f.name[5:9]}-{f.name[9:11]}-{f.name[11:13]}")
        return (arrival - event).days

    assert max(lateness(f) for f in files) > 3

    holders = pd.concat(
        pd.read_json(f, lines=True).assign(arrival=f.parent.name)
        for f in (tmp_path / "policyholder").rglob("*.json.gz")
    )
    assert holders.groupby("policyholder_id").arrival.nunique().max() >= 2
