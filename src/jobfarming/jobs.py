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
    created: bool


def jobs_folder(root: Path) -> Path:
    return Path(root) / "data" / "jobs"


def slug_for(company: str, role: str) -> str:
    """A folder name from company and role: lowercase ASCII words joined by hyphens."""
    text = unicodedata.normalize("NFKD", f"{company} {role}").encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def add_job(root: Path, company: str, role: str, description: str, today: date | None = None, url: str | None = None) -> Job:
    """Save a new job, with the link to its posting if it came from one. A job already there (same company and role) is
    reused as it is: never overwritten.

    Two different jobs whose names make the same folder name (C++ and C# Developer) get `-2`, `-3` and so on."""
    for what, name in (("company", company), ("role", role)):
        if not name.strip():
            raise JobError(f"Give the {what}: it names the job's folder and heads its documents.")
        if not slug_for(name, ""):
            raise JobError(f"Can't name a folder from the {what} `{name}`. Give it in Latin letters, as it would appear in an English listing.")
    slug = slug_for(company, role)
    base, n = slug, 1
    while True:
        folder = jobs_folder(root) / slug
        if (folder / "state.yaml").exists():
            state = load_job(folder)
            if _same_name(state["company"], company) and _same_name(state["role"], role):
                return Job(slug, folder, created=False)
        elif _free_or_interrupted_save(folder, description):
            break
        n += 1
        slug = f"{base}-{n}"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "description.txt").write_text(description, encoding="utf-8", newline="")
    state = {"company": company, "role": role, "added": (today or date.today()).isoformat(), "outputs": []}
    if url:
        state["url"] = url
    _write_state(folder, state)
    return Job(slug, folder, created=True)


def _free_or_interrupted_save(folder: Path, description: str) -> bool:
    path = folder / "description.txt"
    if not path.exists():
        return True
    try:
        return path.read_bytes().decode("utf-8") == description
    except (OSError, UnicodeDecodeError):
        return False


def _same_name(saved, given: str) -> bool:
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
    for key in ("company", "role"):
        if not isinstance(state.get(key), str) or not state[key].strip():
            raise JobError(f"{path} has no `{key}`. Add a line `{key}: ...` to it, or delete the job's folder and add the job again.")
    if state.get("outputs") is None:
        state["outputs"] = []
    elif not isinstance(state["outputs"], list):
        raise JobError(f"In {path}, `outputs` should be a list, such as `outputs: [fit-report]`.")
    return state


def _write_state(folder: Path, state: dict) -> None:
    out = io.StringIO()
    YAML().dump(state, out)
    (folder / "state.yaml").write_text(out.getvalue(), encoding="utf-8")


def record_output(folder: Path, name: str, done: bool = True) -> None:
    """Note in the job's state file that an output (such as `fit-report`) is done, or with done=False, that it no longer is."""
    state = load_job(folder)
    if (name in state["outputs"]) == done:
        return
    state["outputs"] = [*state["outputs"], name] if done else [o for o in state["outputs"] if o != name]
    _write_state(Path(folder), state)


FIT_REPORT = "fit-report"


def fit_status(folder: Path) -> str:
    """`done` once a fit report has passed its check, `unchecked` while its fit.json hasn't, or `none`."""
    if FIT_REPORT in load_job(folder)["outputs"]:
        return "done"
    return "unchecked" if (Path(folder) / "fit.json").exists() else "none"
