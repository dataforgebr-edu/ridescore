from datetime import date

import pytest

from ridescore.datagen.config import config_fingerprint, load_config
from ridescore.datagen.job import check_state, parse_args
from ridescore.datagen.runner import ConfigMismatchError

CFG = load_config()
FP = config_fingerprint(CFG)
LAST = date(2026, 1, 9)


def test_parse_args_defaults():
    args = parse_args(["--catalog", "ridescore_dev"])
    assert (args.catalog, args.days, args.max_days) == ("ridescore_dev", 1, 0)


@pytest.mark.parametrize(
    ("row", "expected"),
    [
        (None, None),
        ({"config_hash": FP, "last_simulated_day": LAST}, LAST),
        (
            {
                "config_hash": config_fingerprint(load_config(n_policyholders=7)),
                "last_simulated_day": LAST,
            },
            ConfigMismatchError,
        ),
    ],
    ids=["no-state", "same-config", "config-changed"],
)
def test_check_state(row, expected):
    if expected is ConfigMismatchError:
        with pytest.raises(ConfigMismatchError):
            check_state(row, CFG)
    else:
        assert check_state(row, CFG) == expected
