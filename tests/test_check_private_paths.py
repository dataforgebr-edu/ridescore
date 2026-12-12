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


def test_flags_private_dirs_at_any_depth():
    assert find_forbidden(["docs/_private/x.md", ".superpowers/sdd/progress.md"]) == [
        "docs/_private/x.md",
        ".superpowers/sdd/progress.md",
    ]


def test_case_insensitive_names():
    assert find_forbidden(["Context.md", "_PRIVATE/a.md"]) == ["Context.md", "_PRIVATE/a.md"]


def test_flags_env_variants():
    assert find_forbidden([".env.local", "config/.env.prod", "docs/environment.md"]) == [
        ".env.local",
        "config/.env.prod",
    ]
