"""Explicit landing schemas: the contract between the generator and the pipeline.

Declaring types (instead of inferring them) makes Auto Loader put values that do not fit, such
as "N/A" in a numeric field, into `_rescued_data` and leave the column null. Dates and
timestamps stay strings here and are cast in the Silver layer.
"""

from pyspark.sql.types import (
    BooleanType,
    DoubleType,
    IntegerType,
    StringType,
    StructField,
    StructType,
)


def _schema(*fields: tuple[str, object]) -> StructType:
    return StructType([StructField(name, dtype, True) for name, dtype in fields])


S, D, I, B = StringType(), DoubleType(), IntegerType(), BooleanType()  # noqa: E741

SCHEMAS: dict[str, StructType] = {
    "policyholder": _schema(
        ("policyholder_id", S),
        ("cpf", S),
        ("full_name", S),
        ("email", S),
        ("phone", S),
        ("birth_date", S),
        ("gender", S),
        ("marital_status", S),
        ("has_children", B),
        ("address_line", S),
        ("zip_code", S),
        ("license_date", S),
        ("usage_type", S),
        ("has_garage", B),
        ("updated_at", S),
    ),
    "motorcycle": _schema(
        ("motorcycle_id", S),
        ("make", S),
        ("model", S),
        ("engine_cc", I),
        ("year", I),
        ("insured_value", D),
        ("has_tracker", B),
        ("updated_at", S),
    ),
    "policy": _schema(
        ("policy_id", S),
        ("policyholder_id", S),
        ("motorcycle_id", S),
        ("start_date", S),
        ("end_date", S),
        ("status", S),
        ("sales_region", S),
        ("broker_id", S),
        ("premium", D),
        ("updated_at", S),
    ),
    "device": _schema(
        ("device_id", S),
        ("policy_id", S),
        ("valid_from", S),
        ("valid_to", S),
        ("app_version", S),
        ("updated_at", S),
    ),
    "telemetry": _schema(
        ("device_id", S),
        ("event_ts", S),
        ("lat", D),
        ("lon", D),
        ("gps_accuracy_m", D),
        ("speed_kmh", D),
        ("accel_x", D),
        ("accel_y", D),
        ("accel_z", D),
        ("sampling_rate_hz", D),
        ("app_version", S),
    ),
    "claim": _schema(
        ("claim_id", S),
        ("policy_id", S),
        ("occurrence_date", S),
        ("claim_type", S),
        ("amount", D),
        ("status", S),
    ),
}
