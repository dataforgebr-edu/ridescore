from importlib.metadata import version

import ridescore


def test_version_matches_distribution():
    assert ridescore.__version__ == version("ridescore") == "0.1.0"
