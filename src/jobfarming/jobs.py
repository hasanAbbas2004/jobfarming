"""Job store: one folder per job in `data/jobs/<slug>/`, holding the job description as given and a small state file."""

import io
import re
import unicodedata
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from ruamel.yaml import YAML
from ruamel.yaml.error import YAMLError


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
    """Save a new job. A job already there (same company and role) is reused as it is: never overwritten.

    Two different jobs whose names make the same folder name (C++ and C# Developer) get `-2`, `-3` and so on."""
    for what, name in (("company", company), ("role", role)):
        if not name.strip():
            raise JobError(f"Give the {what}: it names the job's folder and heads its documents.")
        if not slug_for(name, ""):
            raise JobError(f"Can't name a folder from the {what} `{name}`. Give it in Latin letters, as it would appear in an English listing.")
    slug = slug_for(company, role)
    base, n = slug, 1
    while (jobs_folder(root) / slug / "state.yaml").exists():
        state = load_job(jobs_folder(root) / slug)
        if _same_name(state.get("company"), company) and _same_name(state.get("role"), role):
            return Job(slug, jobs_folder(root) / slug, created=False)
        n += 1
        slug = f"{base}-{n}"
    folder = jobs_folder(root) / slug
    folder.mkdir(parents=True, exist_ok=True)
    if not (folder / "description.txt").exists():  # a save cut short keeps the description it already wrote
        (folder / "description.txt").write_text(description, encoding="utf-8", newline="")
    state = {"company": company, "role": role, "added": (today or date.today()).isoformat(), "outputs": []}
    _write_state(folder, state)
    return Job(slug, folder, created=True)


def _same_name(saved, given: str) -> bool:
    """Whether two names are the same, ignoring case, spacing and punctuation but not `+` or `#` (C++, C#)."""
    def key(name) -> str:
        return " ".join(re.sub(r"[^\w+#]+", " ", str(name).lower()).split())
    return key(saved) == key(given)


def load_job(folder: Path) -> dict:
    """A job's state file. Raises JobError, with the fix, if it is missing or broken."""
    path = Path(folder) / "state.yaml"
    try:
        state = YAML().load(path.read_text(encoding="utf-8"))
    except (OSError, YAMLError) as e:
        raise JobError(f"Can't read {path}: {e}. Fix the file, or delete the job's folder and add the job again.") from e
    if not isinstance(state, dict):
        raise JobError(f"{path} isn't a job's state file. Delete the job's folder and add the job again.")
    return state


def _write_state(folder: Path, state: dict) -> None:
    out = io.StringIO()
    YAML().dump(state, out)
    (folder / "state.yaml").write_text(out.getvalue(), encoding="utf-8")


def record_output(folder: Path, name: str) -> None:
    """Note in the job's state file that an output (such as `fit-report`) exists."""
    state = load_job(folder)
    outputs = state.setdefault("outputs", [])
    if name not in outputs:
        outputs.append(name)
        _write_state(Path(folder), state)
