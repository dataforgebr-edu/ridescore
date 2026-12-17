import os

import pytest


@pytest.fixture(scope="session")
def spark():
    """Serverless Spark session through Databricks Connect (integration tests only)."""
    from databricks.connect import DatabricksSession

    profile = os.environ.get("DATABRICKS_CONFIG_PROFILE", "dev-1edebcfe")
    return DatabricksSession.builder.serverless().profile(profile).getOrCreate()
