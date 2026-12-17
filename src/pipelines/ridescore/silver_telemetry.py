"""Silver telemetry: typed, deduplicated points within the 3-day tolerance; late ones aside."""

from pyspark import pipelines as dp

from ridescore.pipeline.transforms import dedup_points, is_late, typed_telemetry


@dp.temporary_view(name="telemetry_typed")
def telemetry_typed():
    return typed_telemetry(spark.readStream.table("bronze.raw_telemetry"))  # noqa: F821


@dp.table(
    name="telemetry_clean",
    comment="Telemetry points that arrived within 3 days of the event, deduplicated.",
    cluster_by=["event_date"],
)
@dp.expect_or_drop("valid_key", "device_id IS NOT NULL AND event_ts IS NOT NULL")
@dp.expect("gps_accurate", "gps_accuracy_m < 100")
@dp.expect("parsed_cleanly", "_rescued_data IS NULL")
@dp.expect("plausible_speed", "speed_kmh BETWEEN 0 AND 250")
def telemetry_clean():
    return dedup_points(spark.readStream.table("telemetry_typed").where(~is_late()))  # noqa: F821


@dp.table(
    name="telemetry_late_quarantine",
    comment="Telemetry points that arrived more than 3 days after the event (not scored).",
)
def telemetry_late_quarantine():
    return spark.readStream.table("telemetry_typed").where(is_late())  # noqa: F821
