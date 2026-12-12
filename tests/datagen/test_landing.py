from datetime import date

import pandas as pd

from ridescore.datagen.landing import arrival_path, release_pending, stage_pending, write_jsonl_gz

DF = pd.DataFrame({"device_id": ["DV1", "DV2"], "speed_kmh": [10.5, 0.0]})


def test_write_is_idempotent_roundtrip(tmp_path):
    path = arrival_path(tmp_path, "telemetry", date(2026, 1, 5), date(2026, 1, 3), 2)
    assert path == tmp_path / "telemetry" / "date=2026-01-05" / "part-20260103-002.json.gz"

    assert write_jsonl_gz(DF, path) == 2
    first = path.read_bytes()
    write_jsonl_gz(DF, path)
    assert list(path.parent.iterdir()) == [path]
    assert path.read_bytes() == first
    pd.testing.assert_frame_equal(pd.read_json(path, lines=True), DF)


def test_pending_released_only_when_due(tmp_path):
    stage_pending(
        tmp_path, "telemetry", DF, event_day=date(2026, 1, 1), release=date(2026, 1, 5), shard=0
    )

    assert release_pending(tmp_path, up_to=date(2026, 1, 4)) == []
    released = release_pending(tmp_path, up_to=date(2026, 1, 5))
    assert released == [arrival_path(tmp_path, "telemetry", date(2026, 1, 5), date(2026, 1, 1), 0)]
    assert released[0].exists()
    assert release_pending(tmp_path, up_to=date(2026, 1, 6)) == []
