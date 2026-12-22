"""Setup and the health check: create the user's data area from the bundled templates, and say whether this install is
ready to use. Nothing here needs the dependencies, which the health check is the one to check: `doctor` must run without them."""

import importlib.util
import os
import shutil
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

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


REQUIRED_MODULES = ("pydantic", "ruamel.yaml", "playwright")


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
    from jobfarming.pdf import chromium_problem  # needs the dependencies, which are checked first

    problem = chromium_problem()
    return Check("Chromium (prints PDFs)", problem is None, problem or "")


def _profile(root: Path) -> Check:
    from jobfarming.profile import profile_folder, validate  # needs the dependencies, which are checked first

    if not any(profile_folder(root).glob("*.yaml")):
        return Check("profile", True, note="No profile yet. In Claude Code, type `/jobfarming import` and give Claude your CV.")
    problems = validate(root)
    if not problems:
        return Check("profile", True)
    return Check("profile", False, f"{len(problems)} problem(s). Run `uv run jobfarming validate` to see them.")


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
    return Check("data area", False, "Run `uv run jobfarming setup` to create it.")
