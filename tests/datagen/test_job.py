from datetime import date

import pytest

from ridescore.datagen.config import load_config
from ridescore.datagen.job import check_state, parse_args
from ridescore.datagen.runner import ConfigMismatchError

CFG = load_config()


def test_parse_args_defaults():
    args = parse_args(["--catalog", "ridescore_dev"])
    assert (args.catalog, args.days, args.max_days) == ("ridescore_dev", 1, 0)


@pytest.mark.parametrize(
    ("row", "expected"),
    [
        (None, None),
        (
            {
                "seed": CFG.seed,
                "start_date": CFG.start_date,
                "last_simulated_day": date(2026, 1, 9),
            },
            date(2026, 1, 9),
        ),
        (
            {"seed": 1, "start_date": CFG.start_date, "last_simulated_day": date(2026, 1, 9)},
            ConfigMismatchError,
        ),
    ],
    ids=["no-state", "same-seed", "seed-mismatch"],
)
def test_check_state(row, expected):
    if expected is ConfigMismatchError:
        with pytest.raises(ConfigMismatchError):
            check_state(row, CFG)
    else:
        assert check_state(row, CFG) == expected
