"""Setup: create the user's data area from the bundled templates."""

import os
import shutil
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
