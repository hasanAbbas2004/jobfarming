"""Health check: is this install ready to use?"""

import importlib.util
import os
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

REQUIRED_MODULES = ("pydantic", "yaml")


@dataclass(frozen=True)
class Check:
    name: str
    ok: bool
    fix: str = ""


def health_check(root: Path, required_modules: Iterable[str] = REQUIRED_MODULES) -> list[Check]:
    checks = [_dependency(m) for m in required_modules]
    checks.append(_data_area(Path(root)))
    return checks


def _dependency(module: str) -> Check:
    name = f"dependency: {module}"
    if importlib.util.find_spec(module) is not None:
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
