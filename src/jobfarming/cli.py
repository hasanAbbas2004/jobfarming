"""Command line entry point: `uv run jobfarming <command>`."""

import argparse
import sys
from pathlib import Path

from jobfarming.health import health_check
from jobfarming.setup import SetupError, run_setup


def _repo_root(start: Path) -> Path | None:
    """The jobfarming checkout containing `start`, so data never lands in a subfolder."""
    for folder in (start, *start.parents):
        project = folder / "pyproject.toml"
        if project.is_file() and 'name = "jobfarming"' in project.read_text(encoding="utf-8"):
            return folder
    return None


def _report(root: Path) -> int:
    checks = health_check(root)
    for c in checks:
        line = f"[ok]   {c.name}" if c.ok else f"[FAIL] {c.name}: {c.fix}"
        print(line)
    failed = sum(not c.ok for c in checks)
    print("All checks passed." if not failed else f"{failed} check(s) failed.")
    return 1 if failed else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="jobfarming")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("setup", help="Create the data area, then run the health check.")
    sub.add_parser("doctor", help="Check that everything is ready to use.")
    args = parser.parse_args(argv)

    root = _repo_root(Path.cwd())
    if root is None:
        print("[FAIL] Run this from inside your jobfarming folder (the cloned repo).")
        return 1
    if args.command == "setup":
        try:
            run_setup(root)
        except SetupError as e:
            print(f"[FAIL] setup: {e}")
            return 1
        print(f"Data area ready at {root / 'data'}")
    return _report(root)


if __name__ == "__main__":
    sys.exit(main())
