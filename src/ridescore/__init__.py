"""ridescore — driver risk scoring from riding telemetry."""

from importlib import metadata

try:
    __version__ = metadata.version("ridescore")
except metadata.PackageNotFoundError:  # imported from source, e.g. by the Lakeflow pipeline
    __version__ = "0+source"
