from ridescore.platform_check import EXPECTED_SCHEMAS, missing_schemas


def test_no_missing_when_all_present():
    assert missing_schemas(list(EXPECTED_SCHEMAS) + ["default"]) == []


def test_reports_missing_in_expected_order():
    assert missing_schemas(["bronze", "ops"]) == ["landing", "silver", "gold", "ml", "governed"]


def test_case_insensitive():
    assert missing_schemas([s.upper() for s in EXPECTED_SCHEMAS]) == []
