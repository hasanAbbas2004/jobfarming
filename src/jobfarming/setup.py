"""Setup: create the user's data area from the bundled templates."""

import shutil
from pathlib import Path

TEMPLATE = Path(__file__).parent / "templates" / "data"


def _copy_if_missing(src: str, dst: str) -> str:
    if Path(dst).exists():
        return dst
    return shutil.copy2(src, dst)


def run_setup(root: Path) -> None:
    shutil.copytree(
        TEMPLATE, Path(root) / "data", dirs_exist_ok=True, copy_function=_copy_if_missing
    )
