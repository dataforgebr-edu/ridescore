"""Fail if private notes or local credentials are tracked by git."""

import subprocess
import sys
from collections.abc import Iterable
from pathlib import PurePosixPath

FORBIDDEN_PREFIXES = ("_private/",)
FORBIDDEN_NAMES = frozenset({"context.md", ".databrickscfg", ".env"})


def find_forbidden(paths: Iterable[str]) -> list[str]:
    """Return the paths that must never be committed, preserving input order."""
    return [
        path
        for path in paths
        if path.startswith(FORBIDDEN_PREFIXES) or PurePosixPath(path).name in FORBIDDEN_NAMES
    ]


def main() -> int:
    tracked = subprocess.run(
        ["git", "ls-files"], check=True, capture_output=True, text=True
    ).stdout.splitlines()
    forbidden = find_forbidden(tracked)
    for path in forbidden:
        print(f"forbidden path tracked by git: {path}", file=sys.stderr)
    return 1 if forbidden else 0


if __name__ == "__main__":
    sys.exit(main())
