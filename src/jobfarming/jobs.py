import io
import json
import re
import unicodedata
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit

from ruamel.yaml import YAML
from ruamel.yaml.error import YAMLError


class JobError(Exception):
    """A job that can't be saved. The message says how to fix it."""


@dataclass(frozen=True)
class Job:
    slug: str
    folder: Path
    created: bool
    link_added: bool = False  # an already saved job had no link, and now has the one given


def jobs_folder(root: Path) -> Path:
    return Path(root) / "data" / "jobs"


def slug_for(company: str, role: str) -> str:
    """A folder name from company and role: lowercase ASCII words joined by hyphens."""
    text = unicodedata.normalize("NFKD", f"{company} {role}").encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def add_job(root: Path, company: str, role: str, description: str, today: date | None = None, url: str | None = None) -> Job:
    """Save a new job, with the link to its posting if it came from one. A job already there is reused as it is, never
    overwritten, except that one saved without a link gains the link given. It is already there if a saved job's link names the same posting, or if one has the same company and
    role, unless both have links naming different postings (one company can post one title twice, in two cities).

    Two different jobs whose names make the same folder name (C++ and C# Developer) get `-2`, `-3` and so on."""
    for what, name in (("company", company), ("role", role)):
        if not name.strip():
            raise JobError(f"Give the {what}: it names the job's folder and heads its documents.")
        if not slug_for(name, ""):
            raise JobError(f"Can't name a folder from the {what} `{name}`. Give it in Latin letters, as it would appear in an English listing.")
    key = posting_key(url)
    saved_job = find_by_link(root, url)
    if saved_job:
        return saved_job
    slug = slug_for(company, role)
    base, n = slug, 1
    while True:
        folder = jobs_folder(root) / slug
        if (folder / "state.yaml").exists():
            state = load_job(folder)
            saved = posting_key(state.get("url"))
            if _same_name(state["company"], company) and _same_name(state["role"], role) and not (key and saved):
                if key and not (isinstance(state.get("url"), str) and state["url"].strip()):
                    state["url"] = url
                    _write_state(folder, state)
                    return Job(slug, folder, created=False, link_added=True)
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


def find_by_link(root: Path, url) -> Job | None:
    """The saved job whose link names the same posting as `url`, if there is one."""
    key = posting_key(url)
    if key:
        for state in sorted(jobs_folder(root).glob("*/state.yaml")):
            if posting_key(_saved_url(state.parent)) == key:
                return Job(state.parent.name, state.parent, created=False)
    return None


def _repo_of(folder: Path) -> Path:
    """The repo a job folder belongs to (the folder above `data/`), or the working folder for a path that names none."""
    for parent in folder.resolve().parents:
        if parent.name == "data":
            return parent.parent
    return Path.cwd()


def _saved_url(folder: Path):
    try:
        return load_job(folder).get("url")
    except JobError:
        return None


_GREENHOUSE_HOSTS = {"boards.greenhouse.io", "job-boards.greenhouse.io", "boards.eu.greenhouse.io", "job-boards.eu.greenhouse.io"}
_TRACKING = re.compile(r"utm_.*|gh_src|ref|source|src|lever-(source|origin)|trk|trackingid", re.IGNORECASE)


def posting_key(url) -> str:
    """What a posting's link names, written one way however the link is written: scheme, case, `www.`, a trailing slash,
    tracking parameters and an apply page don't count. Greenhouse ids are global, so a company page's `?gh_jid=` names
    the same posting as its board link. '' when the link names nothing (missing, not a web link): unknown, never a match."""
    if not isinstance(url, str) or not url.strip():
        return ""
    text = url.strip()
    try:
        parts = urlsplit(text if "://" in text else f"https://{text}")
        query = parse_qsl(parts.query)
    except ValueError:
        return ""
    host = (parts.hostname or "").lower().removeprefix("www.")
    if parts.scheme.lower() not in ("http", "https") or not host:
        return ""
    path = parts.path.rstrip("/")
    if host in _GREENHOUSE_HOSTS and (m := re.fullmatch(r"/[^/]+/jobs/([0-9]+)", path)):
        return f"greenhouse:{m[1]}"
    gh_jid = dict(query).get("gh_jid", "")
    if re.fullmatch(r"[0-9]+", gh_jid):
        return f"greenhouse:{gh_jid}"
    if host in ("jobs.lever.co", "jobs.eu.lever.co") and (m := re.fullmatch(r"/([^/]+)/([^/]+?)(?:/apply)?", path)):
        return f"lever:{m[1]}/{m[2]}".lower()
    if host == "jobs.ashbyhq.com" and (m := re.fullmatch(r"/([^/]+)/([^/]+?)(?:/application)?", path)):
        return f"ashby:{m[1]}/{m[2]}".lower()
    kept = sorted((k, v) for k, v in query if not _TRACKING.fullmatch(k))
    return f"https://{host}{path.lower()}" + (f"?{urlencode(kept)}" if kept else "")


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
    if not Path(folder).is_dir():
        saved = sorted(p.parent.name for p in jobs_folder(_repo_of(Path(folder))).glob("*/state.yaml"))
        listing = f"The saved jobs are: {', '.join(saved)}." if saved else "No job is saved yet: add one with add-job."
        raise JobError(f"There's no saved job in {folder}. Give the job's folder, like data/jobs/<company-role>. {listing}")
    try:
        state = YAML().load(path.read_text(encoding="utf-8"))
    except (OSError, YAMLError) as e:
        raise JobError(f"Can't read {path}: {e}. Fix the file, or delete the job's folder and add the job again.") from e
    except ValueError as e:  # ruamel reads `2026-13-45` as a date that can't be built
        raise JobError(f"{path} has a date that doesn't exist ({e}). Write dates as 2026-12-15, then run this again.") from e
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


def record_check(folder: Path, is_open: bool, today: date | None = None) -> None:
    """Note in the job's state file whether its posting was still open, and on which day it was checked. Every other
    line, comments included, stays as it was."""
    state = load_job(folder)
    state["open"] = is_open
    state["checked"] = (today or date.today()).isoformat()
    _write_state(Path(folder), state)


FIT_REPORT = "fit-report"


def fit_status(folder: Path) -> str:
    """`done` once a fit report has passed its check, `unchecked` while its fit.json hasn't, or `none`."""
    if FIT_REPORT in load_job(folder)["outputs"]:
        return "done"
    return "unchecked" if (Path(folder) / "fit.json").exists() else "none"


STATUSES = ("Evaluated", "Applied", "Interview", "Offer", "Rejected", "Discarded")


def set_status(folder: Path, status: str, note: str | None = None, today: date | None = None) -> str:
    """Set where the application stands, and add a dated entry, with the note if one is given, to the job's history.
    Every other line, comments included, stays as it was. Returns the status as it is written."""
    name = next((s for s in STATUSES if s.lower() == status.strip().lower()), None)
    if name is None:
        raise JobError(f"`{status}` isn't a status. Use one of: {', '.join(STATUSES)}.")
    state = load_job(folder)
    history = state.get("history") or []
    if not isinstance(history, list):
        raise JobError(f"In {Path(folder) / 'state.yaml'}, `history` should be a list of dated entries, such as "
                       "`history: [{date: 2026-12-15, status: Applied}]`. Fix it or delete the line, then run this again.")
    entry = {"date": (today or date.today()).isoformat(), "status": name}
    if note and note.strip():
        entry["note"] = note.strip()
    state["status"] = name
    state["history"] = [*history, entry]
    _write_state(Path(folder), state)
    return name


@dataclass(frozen=True)
class JobSummary:
    slug: str
    company: str | None
    role: str | None
    verdict: str | None  # the fit report's, once it has passed the check
    status: str | None  # where the application stands; Evaluated for a job saved before statuses with a fit report
    changed: str | None  # the day the status last changed, or the job was added
    problem: str | None = None  # why the job's state file can't be read, with the fix


def list_jobs(root: Path) -> list[JobSummary]:
    """Every saved job, by folder name. Reads only: a status worked out for an old job is shown, never written."""
    rows = []
    for path in sorted(jobs_folder(root).glob("*/state.yaml")):
        folder = path.parent
        try:
            state = load_job(folder)
        except JobError as e:
            rows.append(JobSummary(folder.name, None, None, None, None, None, problem=str(e)))
            continue
        verdict = _verdict(folder) if FIT_REPORT in state["outputs"] else None
        status = state.get("status") if state.get("status") in STATUSES else None
        if status is None and FIT_REPORT in state["outputs"]:
            status = "Evaluated"
        history = state.get("history")
        last = history[-1] if isinstance(history, list) and history and isinstance(history[-1], dict) else {}
        changed = last.get("date") or state.get("added")
        rows.append(JobSummary(folder.name, state["company"], state["role"], verdict, status,
                               str(changed) if changed else None))
    return rows


def _verdict(folder: Path) -> str | None:
    try:
        report = json.loads((folder / "fit.json").read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None
    verdict = report.get("verdict") if isinstance(report, dict) else None
    return verdict if isinstance(verdict, str) else None
