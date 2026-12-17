from importlib.metadata import version

import ridescore


def test_version_matches_distribution():
    assert ridescore.__version__ == version("ridescore") == "0.1.0"


def test_imports_from_source_without_distribution(monkeypatch):
    """Lakeflow pipelines import the package from source (root_path), with no wheel metadata."""
    import importlib
    import importlib.metadata

    def missing(name):
        raise importlib.metadata.PackageNotFoundError(name)

    monkeypatch.setattr(importlib.metadata, "version", missing)
    try:
        assert importlib.reload(ridescore).__version__ == "0+source"
    finally:
        monkeypatch.undo()
        importlib.reload(ridescore)
