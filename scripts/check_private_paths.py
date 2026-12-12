"""Fail if private notes or local credentials are tracked by git."""

import subprocess
import sys
from collections.abc import Iterable
from pathlib import PurePosixPath

FORBIDDEN_DIRS = frozenset({"_private", ".superpowers"})
FORBIDDEN_NAMES = frozenset({"context.md", ".databrickscfg", ".env"})


def _is_forbidden(path: str) -> bool:
    parts = [part.lower() for part in PurePosixPath(path).parts]
    name = parts[-1]
    return (
        any(part in FORBIDDEN_DIRS for part in parts[:-1])
        or name in FORBIDDEN_NAMES
        or name.startswith(".env.")
    )


def find_forbidden(paths: Iterable[str]) -> list[str]:
    """Return the paths that must never be committed, preserving input order.

    Matching is case-insensitive; forbidden directories match at any depth.
    """
    return [path for path in paths if _is_forbidden(path)]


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
