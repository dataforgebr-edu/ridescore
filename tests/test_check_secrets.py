from scripts.check_secrets import find_secrets

# Fake tokens are assembled at runtime so this file never contains a matchable literal.
PAT = "da" + "pi" + "0123456789abcdef" * 2
OAUTH = "do" + "se" + "0123456789abcdef" * 2
GH = "gh" + "p_" + "A1b2C3d4E5" * 3 + "F6g7H8"


def test_detects_databricks_pat():
    assert find_secrets(f"token: {PAT}\n") == ["databricks-pat"]


def test_detects_databricks_oauth_secret():
    assert find_secrets(f'DATABRICKS_CLIENT_SECRET="{OAUTH}"') == ["databricks-oauth-secret"]


def test_detects_github_token():
    assert find_secrets(f"export GITHUB_TOKEN={GH}") == ["github-token"]


def test_reports_each_kind_once_in_pattern_order():
    assert find_secrets(f"{GH} {PAT} {PAT}") == ["databricks-pat", "github-token"]


def test_clean_text():
    assert find_secrets("DATABRICKS_CLIENT_SECRET: ${{ secrets.DATABRICKS_CLIENT_SECRET }}") == []
