from scripts.check_private_paths import find_forbidden


def test_flags_private_and_secrets():
    paths = [
        "src/ridescore/__init__.py",
        "_private/specs/x.md",
        "context.md",
        "docs/context.md",
        ".databrickscfg",
        ".env",
        "docs/arquitetura.md",
    ]
    assert find_forbidden(paths) == [
        "_private/specs/x.md",
        "context.md",
        "docs/context.md",
        ".databrickscfg",
        ".env",
    ]


def test_clean_tree():
    assert find_forbidden(["README.md", "src/ridescore/platform_check.py"]) == []
