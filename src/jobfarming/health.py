"""Health check: is this install ready to use?"""

import importlib.util
import os
import shutil
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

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


def _find_claude() -> str | None:
    """Where the `claude` program is, if it's installed (the system boundary tests replace)."""
    return shutil.which("claude")


def claude_code() -> Check:
    """For the app only: the chat runs inside Claude Code, so `doctor` never needs it."""
    if _find_claude():
        return Check("Claude Code (AI)", True)
    return Check(
        "Claude Code (AI)", False,
        "Not found. Install Claude Code (https://claude.com/claude-code), sign in once by running `claude`, "
        "then press Run again. Everything that needs no AI works without it.",
    )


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
