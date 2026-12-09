"""Fail if files contain credentials used by this project (Databricks, GitHub).

Usage: ``python scripts/check_secrets.py [FILE ...]``; with no arguments, scans every
file tracked by git.
"""

import re
import subprocess
import sys
from collections.abc import Iterable
from pathlib import Path

SECRET_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("databricks-pat", re.compile(r"\bdapi[0-9a-f]{32}\b")),
    ("databricks-oauth-secret", re.compile(r"\bdose[0-9a-f]{32,}\b")),
    ("github-token", re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{36}|github_pat_[A-Za-z0-9_]{60,})\b")),
)


def find_secrets(text: str) -> list[str]:
    """Return the kinds of secret found in ``text``, each once, in pattern order."""
    return [kind for kind, pattern in SECRET_PATTERNS if pattern.search(text)]


def _tracked_files() -> list[str]:
    out = subprocess.run(["git", "ls-files"], check=True, capture_output=True, text=True)
    return out.stdout.splitlines()


def scan(paths: Iterable[str]) -> dict[str, list[str]]:
    findings: dict[str, list[str]] = {}
    for path in paths:
        try:
            text = Path(path).read_text(encoding="utf-8", errors="ignore")
        except (FileNotFoundError, IsADirectoryError):
            continue
        kinds = find_secrets(text)
        if kinds:
            findings[path] = kinds
    return findings


def main(argv: list[str]) -> int:
    findings = scan(argv or _tracked_files())
    for path, kinds in findings.items():
        print(f"possible secret in {path}: {', '.join(kinds)}", file=sys.stderr)
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
