"""Job store: one folder per job in `data/jobs/<slug>/`, holding the job description as given and a small state file."""

import io
import re
import unicodedata
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from ruamel.yaml import YAML


class JobError(Exception):
    """A job that can't be saved. The message says how to fix it."""


@dataclass(frozen=True)
class Job:
    slug: str
    folder: Path
    created: bool  # False when the job was already there and its folder was reused


def jobs_folder(root: Path) -> Path:
    return Path(root) / "data" / "jobs"


def slug_for(company: str, role: str) -> str:
    """A folder name from company and role: lowercase ASCII words joined by hyphens."""
    text = unicodedata.normalize("NFKD", f"{company} {role}").encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def add_job(root: Path, company: str, role: str, description: str, today: date | None = None) -> Job:
    """Save a new job. A job already there (same company and role) is reused as it is: never overwritten."""
    slug = slug_for(company, role)
    if not slug:
        raise JobError(f"Can't name a folder from `{company}` and `{role}`. Give the company and role in Latin letters, as they'd appear in an English listing.")
    folder = jobs_folder(root) / slug
    if (folder / "state.yaml").exists():
        return Job(slug, folder, created=False)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "description.txt").write_text(description, encoding="utf-8", newline="")
    state = {"company": company, "role": role, "added": (today or date.today()).isoformat(), "outputs": []}
    _write_state(folder, state)
    return Job(slug, folder, created=True)


def _write_state(folder: Path, state: dict) -> None:
    out = io.StringIO()
    YAML().dump(state, out)
    (folder / "state.yaml").write_text(out.getvalue(), encoding="utf-8")


def record_output(folder: Path, name: str) -> None:
    """Note in the job's state file that an output (such as `fit-report`) exists."""
    path = Path(folder) / "state.yaml"
    yaml = YAML()
    state = yaml.load(path.read_text(encoding="utf-8"))
    if name not in state["outputs"]:
        state["outputs"].append(name)
        _write_state(Path(folder), state)
