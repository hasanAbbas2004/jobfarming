"""Setup and the health check: create the user's data area from the bundled templates, and say whether this install is
ready to use. Nothing here needs the dependencies, which the health check is the one to check: `doctor` must run without them."""

import importlib.util
import os
import shutil
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from jobfarming import pdf

TEMPLATE = Path(__file__).parent / "templates" / "data"


class SetupError(Exception):
    """Setup could not finish. The message says what to do about it."""


def run_setup(root: Path) -> None:
    """Create any missing folders and files in `root/data`. Never touches existing ones."""
    data = Path(root) / "data"
    for src_dir, _, files in os.walk(TEMPLATE):
        dst_dir = data / Path(src_dir).relative_to(TEMPLATE)
        _make_folder(dst_dir)
        for name in files:
            dst = dst_dir / name
            if not os.path.lexists(dst):
                _copy(Path(src_dir) / name, dst)


def _make_folder(path: Path) -> None:
    if os.path.lexists(path) and not path.is_dir():
        raise SetupError(f"`{path}` exists but is not a folder. Move or rename it, then run setup again.")
    try:
        path.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        raise SetupError(f"Could not create `{path}` ({e.strerror}). Check that you can write to this folder.") from e


def _copy(src: Path, dst: Path) -> None:
    try:
        shutil.copyfile(src, dst)
    except OSError as e:
        raise SetupError(f"Could not write `{dst}` ({e.strerror}). Check that you can write to this folder.") from e


REQUIRED_MODULES = ("pydantic", "ruamel.yaml", "playwright", "duckdb")


@dataclass(frozen=True)
class Check:
    name: str
    ok: bool
    fix: str = ""
    note: str = ""  # for a check that passes but has something to say


def health_check(root: Path, required_modules: Iterable[str] = REQUIRED_MODULES) -> list[Check]:
    checks = [_dependency(m) for m in required_modules]
    dependencies_ok = all(c.ok for c in checks)
    if dependencies_ok:
        checks.append(_chromium())
    data_area = _data_area(Path(root))
    checks.append(data_area)
    if data_area.ok and dependencies_ok:
        checks.append(_profile(Path(root)))
    return checks


def _chromium() -> Check:
    problem = pdf.chromium_problem()  # needs the dependencies, which are checked first
    return Check("Chromium (prints PDFs)", problem is None, problem or "")


def _profile(root: Path) -> Check:
    from jobfarming.profile import NO_PROFILE, has_profile, problems_found, validate  # needs the dependencies, checked first

    if not has_profile(root):
        return Check("profile", True, note=NO_PROFILE)
    problems = validate(root)
    if not problems:
        return Check("profile", True)
    return Check("profile", False, problems_found(len(problems)))


def _dependency(module: str) -> Check:
    name = f"dependency: {module}"
    try:
        found = importlib.util.find_spec(module) is not None
    except ModuleNotFoundError:  # a dotted name whose parent package is missing
        found = False
    if found:
        return Check(name, True)
    return Check(name, False, "Run `uv sync` to install dependencies.")


def _data_area(root: Path) -> Check:
    data = root / "data"
    if data.is_dir():
        return Check("data area", True)
    if os.path.lexists(data):
        return Check(
            "data area", False, f"`{data}` exists but is not a folder. Move or rename it, then run setup."
        )
    return Check("data area", False, "Run setup (`jobfarming setup`) to create it.")


def _report(root: Path) -> int:
    print(f"Your files: {root}")  # the skill writes its scratch files here, so it must learn the folder first
    checks = health_check(root)
    for c in checks:
        line = f"[ok]   {c.name}" if c.ok else f"[FAIL] {c.name}: {c.fix}"
        print(line)
        if c.ok and c.note:
            print(f"       {c.note}")
    failed = sum(not c.ok for c in checks)
    print("All checks passed." if not failed else f"{failed} check(s) failed.")
    return 1 if failed else 0


def _setup(root: Path) -> int:
    try:
        run_setup(root)
    except SetupError as e:
        print(f"[FAIL] setup: {e}")
        return 1
    print(f"Data area ready at {root / 'data'}", flush=True)  # before the download's own output
    if not pdf.install_chromium():
        print("[NOTE] Chromium could not be downloaded. Check your internet connection, then run `jobfarming setup` again.")
    return _report(root)


COMMANDS = {"setup": lambda root, args: _setup(root), "doctor": lambda root, args: _report(root)}
