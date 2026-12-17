"""Observability views over the pipeline event log (published to ops.pipeline_event_log)."""

import argparse

EXPECTATIONS_TYPE = (
    "array<struct<name:string,dataset:string,passed_records:bigint,failed_records:bigint>>"
)


def ensure_ops_views(spark, catalog: str) -> None:
    """`ops.expectation_metrics`: passed/failed records per expectation and pipeline update."""
    log = f"{catalog}.ops.pipeline_event_log"
    if not spark.catalog.tableExists(log):
        return
    spark.sql(
        f"""
        CREATE OR REPLACE VIEW {catalog}.ops.expectation_metrics
        COMMENT 'Data quality: passed and failed records per expectation, per pipeline update.'
        AS SELECT
            origin.update_id,
            timestamp,
            e.dataset,
            e.name AS expectation,
            e.passed_records,
            e.failed_records
        FROM {log}
        LATERAL VIEW explode(
            from_json(details:flow_progress.data_quality.expectations, '{EXPECTATIONS_TYPE}')
        ) AS e
        WHERE event_type = 'flow_progress'
          AND details:flow_progress.data_quality.expectations IS NOT NULL
        """
    )


def main(argv: list[str] | None = None) -> None:
    from pyspark.sql import SparkSession

    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--catalog", required=True)
    args = parser.parse_args(argv)
    ensure_ops_views(SparkSession.builder.getOrCreate(), args.catalog)


if __name__ == "__main__":
    main()
