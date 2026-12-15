"""Bronze: every landing entity ingested as delivered, with file metadata (Auto Loader)."""

from pyspark import pipelines as dp

from ridescore.pipeline.schemas import SCHEMAS
from ridescore.pipeline.transforms import with_file_metadata

LANDING_ROOT = spark.conf.get("landing_root")  # noqa: F821 - `spark` is provided by the pipeline


def _bronze_table(entity: str) -> None:
    @dp.table(
        name=f"bronze.raw_{entity}",
        comment=f"Raw {entity} records as delivered to the landing volume, plus file metadata.",
    )
    def raw():
        return with_file_metadata(
            spark.readStream.format("cloudFiles")  # noqa: F821
            .option("cloudFiles.format", "json")
            .option("cloudFiles.partitionColumns", "")  # arrival date comes from _arrival_date
            .option("rescuedDataColumn", "_rescued_data")
            .schema(SCHEMAS[entity])
            .load(f"{LANDING_ROOT}/{entity}/")
        )


for _entity in SCHEMAS:
    _bronze_table(_entity)
