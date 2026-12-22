"""Silver registry: SCD2 entity histories (AUTO CDC on updated_at) and claims (latest per claim)."""

from pyspark import pipelines as dp
from pyspark.sql import functions as F

from ridescore.pipeline.transforms import METADATA_COLUMNS, cpf_valid, parse_date, parse_timestamp

# entity -> (key, date columns, quality rules that only warn)
HISTORIES = {
    "policyholder": (
        "policyholder_id",
        ["birth_date", "license_date"],
        {"valid_cpf": "cpf_valid", "has_email": "email IS NOT NULL"},
    ),
    "motorcycle": ("motorcycle_id", [], {}),
    "policy": ("policy_id", ["start_date", "end_date"], {"valid_period": "start_date < end_date"}),
    "device": ("device_id", ["valid_from", "valid_to"], {}),
}


def _history(entity: str, key: str, dates: list[str], warn: dict[str, str]) -> None:
    def changes():
        df = spark.readStream.table(f"bronze.raw_{entity}")  # noqa: F821
        df = df.withColumn("updated_at", parse_timestamp("updated_at"))
        for c in dates:
            df = df.withColumn(c, parse_date(c))
        if entity == "policyholder":
            df = df.withColumn("cpf_valid", cpf_valid("cpf"))
        return df

    view = dp.expect_or_fail("key_present", f"{key} IS NOT NULL")(changes)
    if warn:
        view = dp.expect_all(warn)(view)
    dp.temporary_view(name=f"{entity}_changes")(view)

    dp.create_streaming_table(
        name=f"{entity}_history",
        comment=f"{entity} history (SCD2): one row per version, current rows have __END_AT NULL.",
    )
    dp.create_auto_cdc_flow(
        target=f"{entity}_history",
        source=f"{entity}_changes",
        keys=[key],
        sequence_by="updated_at",
        stored_as_scd_type=2,
        except_column_list=list(METADATA_COLUMNS),
    )


for _entity, (_key, _dates, _warn) in HISTORIES.items():
    _history(_entity, _key, _dates, _warn)


@dp.temporary_view(name="claim_changes")
@dp.expect("positive_amount", "amount > 0")
@dp.expect_or_fail("key_present", "claim_id IS NOT NULL")
def claim_changes():
    return spark.readStream.table("bronze.raw_claim").withColumn(  # noqa: F821
        "occurrence_date", parse_date("occurrence_date")
    )


dp.create_streaming_table(name="claims", comment="Claims, latest delivery per claim_id.")
dp.create_auto_cdc_flow(
    target="claims",
    source="claim_changes",
    keys=["claim_id"],
    # the delivery day orders resends; the backfill ingests many days in one batch (same
    # _ingested_at), so ingestion time alone would tie
    sequence_by=F.struct("_arrival_date", "_ingested_at"),
    except_column_list=list(METADATA_COLUMNS),
    stored_as_scd_type=1,
)
