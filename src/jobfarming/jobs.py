import difflib
import io
import json
import os
import re
import unicodedata
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit

from ruamel.yaml import YAML
from ruamel.yaml.comments import CommentedMap
from ruamel.yaml.error import CommentMark, YAMLError
from ruamel.yaml.scalarstring import LiteralScalarString
from ruamel.yaml.tokens import CommentToken

from jobfarming.basics import NO_JOBS, at_line, file_trouble, is_number, write_atomic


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
    """A folder name from company and role: lowercase ASCII words joined by hyphens, short enough for any disk."""
    text = unicodedata.normalize("NFKD", f"{company} {role}").encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:100].rstrip("-")


def add_job(root: Path, company: str, role: str, description: str, today: date | None = None, url: str | None = None,
            links: dict | None = None, link_guessed: bool = False, location: str | None = None) -> Job:
    """Save a new job, with the link to its posting if it came from one. A job already there is reused as it is, never
    overwritten, except that one saved without a link gains the link given. It is already there if a saved job's link
    names the same posting, or if one has the same company and role, unless both have links naming different postings
    (one company can post one title twice, in two cities). `links`, from link_index, saves reading every job's state to
    find one by its link, and is kept up to date. A `link_guessed` (found for the company and role elsewhere, not given
    with the posting) can't tell two postings apart, so it never makes a second job: a saved job with the same company
    and role is the one, and gains the link only if it has none.

    Two different jobs whose names make the same folder name (C++ and C# Developer) get `-2`, `-3` and so on."""
    for what, name in (("company", company), ("role", role)):
        if not name.strip():
            raise JobError(f"Give the {what}: it names the job's folder and heads its documents.")
        if not slug_for(name, ""):
            raise JobError(f"Can't name a folder from the {what} `{name}`. Give it in Latin letters, as it would appear in an English listing.")
    key = posting_key(url)
    if links is None:
        saved_job = find_by_link(root, url)
    else:
        saved_job = Job(links[key].name, links[key], created=False) if key in links else None
    if saved_job:
        return saved_job
    slug = slug_for(company, role)
    base, n = slug, 1
    while True:
        folder = jobs_folder(root) / slug
        if (folder / "state.yaml").exists():
            state = load_job(folder)
            saved = posting_key(state.get("url"))
            if _same_name(state["company"], company) and _same_name(state["role"], role) and not (key and saved and not link_guessed):
                if key and not (isinstance(state.get("url"), str) and state["url"].strip()):
                    state["url"] = url
                    _write_state(folder, state)
                    if links is not None:
                        links[key] = folder
                    return Job(slug, folder, created=False, link_added=True)
                return Job(slug, folder, created=False)
        elif _free_or_interrupted_save(folder, description):
            break
        n += 1
        slug = f"{base}-{n}"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "description.txt").write_text(description, encoding="utf-8", newline="")
    state = {"company": company, "role": role, "added": (today or date.today()).isoformat(), "outputs": []}
    if location and location.strip():  # for a text that doesn't say it itself, as a pasted one
        state["location"] = " ".join(location.split())
    if url:
        state["url"] = url
    _write_state(folder, state)
    if links is not None and key:
        links[key] = folder
    return Job(slug, folder, created=True)


def find_by_link(root: Path, url) -> Job | None:
    """The saved job whose link names the same posting as `url`, if there is one."""
    key = posting_key(url)
    if key:
        for state in _state_files(root):
            if posting_key(_saved_url(state.parent)) == key:
                return Job(state.parent.name, state.parent, created=False)
    return None


def saved_links(root: Path) -> list:
    """The link of every saved job that has one, as saved."""
    return [state["url"] for state in saved_states(root) if state.get("url")]


def saved_states(root: Path) -> list[dict]:
    """The state of every saved job whose state file can be read, by folder name."""
    states = []
    for path in _state_files(root):
        try:
            states.append(load_job(path.parent))
        except JobError:
            continue
    return states


def saved_jobs(root: Path) -> list[tuple[Path, dict]]:
    """The folder and state of every saved job whose state file can be read, by folder name (`jobs` lists the others)."""
    found = []
    for path in _state_files(root):
        try:
            found.append((path.parent, load_job(path.parent)))
        except JobError:
            continue
    return found


def link_index(root: Path) -> dict:
    """Each posting the saved jobs' links name (see posting_key), with the folder of the first job that names it: what
    find_by_link would find, for `add_job` to keep up to date while it saves many jobs."""
    index = {}
    for path in _state_files(root):
        if key := posting_key(_saved_url(path.parent)):
            index.setdefault(key, path.parent)
    return index


def find_job(root: Path, job: str) -> Path:
    """A saved job's folder from its name (`globex-backend-engineer`), the start of its name or its words when only one
    job has them (`globex`, `globex backend`), or its folder (`data/jobs/globex-backend-engineer`). Anything else, such as
    `.`, `data/jobs` or a folder outside it, raises JobError naming the closest saved jobs, or every job that matched."""
    name = job.strip().rstrip("/\\")
    if name and not re.search(r"[/\\]", name) and name not in (".", ".."):
        folder = jobs_folder(root) / name
        if not (folder / "state.yaml").is_file() and (matches := _jobs_named(root, name)):
            if len(matches) > 1:
                raise JobError(f"`{name}` could be {len(matches)} saved jobs. Give the whole name of the one you mean:\n"
                               + "\n".join(f"  {m}" for m in matches))
            folder = jobs_folder(root) / matches[0]
    else:
        folder = Path(job.strip() or ".")
        if not folder.is_absolute() and not folder.exists() and (Path(root) / folder).exists():
            folder = Path(root) / folder
    if folder.resolve().parent != jobs_folder(root).resolve() or not (folder / "state.yaml").is_file():
        raise _no_job(job, root)
    return folder


def _state_files(root: Path) -> list[Path]:
    """The state file of every saved job, in order."""
    return sorted(jobs_folder(root).glob("*/state.yaml"))


def _saved_names(root: Path) -> list[str]:
    return sorted(p.parent.name for p in _state_files(root))


def _words_of(name: str) -> list[str]:
    return [w for w in re.split(r"[^a-z0-9]+", name.lower()) if w]


def _jobs_named(root: Path, given: str) -> list[str]:
    """The saved jobs whose name starts with the given words (`globex backend`), or holds every one of them as a word."""
    words = _words_of(given)
    if not words:
        return []
    return [saved for saved in _saved_names(root)
            if _words_of(saved)[:len(words)] == words or set(words) <= set(_words_of(saved))]


CLOSEST = 3  # how many saved jobs a name that matches none is shown next to


def _closest(given: str, saved: list[str]) -> list[str]:
    """The few saved jobs whose name, or the start of it, is spelled most like `given`."""
    key = "-".join(_words_of(given))
    if not key:
        return []

    def likeness(name: str) -> float:
        return max(difflib.SequenceMatcher(None, key, part).ratio() for part in (name, name[:len(key)], *_words_of(name)))

    scored = sorted(((likeness(name), name) for name in saved), key=lambda pair: -pair[0])
    return [name for score, name in scored[:CLOSEST] if score >= 0.6]


def _no_job(given, root: Path) -> JobError:
    saved = _saved_names(root)
    where = f"There's no saved job in `{given}`." if str(given).strip() else "No job was named."
    if not saved:
        listing = f" {NO_JOBS}"
    elif closest := _closest(Path(str(given)).name, saved):
        listing = " The closest are:\n" + "\n".join(f"  {name}" for name in closest)
    elif len(saved) <= CLOSEST:
        listing = " The saved jobs are:\n" + "\n".join(f"  {name}" for name in saved)
    else:
        listing = f" None is close: `jobfarming jobs` lists all {len(saved)}."
    return JobError(f"{where} Give the job's name or folder, like data/jobs/<company-role>.{listing}")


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


_TRACKING = re.compile(r"utm_.*|gh_src|lever-(source|origin)|trk|trackingid", re.IGNORECASE)
_MAYBE_TRACKING = re.compile(r"ref|source|src", re.IGNORECASE)  # `ref=linkedin` is tracking, `ref=101` names the job


def tells_jobs_apart(key: str, value: str) -> bool:
    """Whether a link's query parameter names the job, rather than where the link was found (`utm_source`)."""
    return not _TRACKING.fullmatch(key) and not (_MAYBE_TRACKING.fullmatch(key) and not re.search(r"\d", value))


_CASE_MATTERS = {"jobs.jobvite.com"}  # sites where two postings' ids can differ by case alone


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
    from jobfarming.search import find_posting, greenhouse_key  # here: the search package uses the job store

    path = parts.path.rstrip("/")
    if found := find_posting(f"https://{host}{path}"):
        return found[1].key
    gh_jid = dict(query).get("gh_jid", "")
    if re.fullmatch(r"[0-9]+", gh_jid):
        return greenhouse_key(gh_jid)
    kept = sorted((k, v) for k, v in query if tells_jobs_apart(k, v))
    route = f"#{parts.fragment}" if parts.fragment.startswith(("/", "!")) else ""  # a one-page site's address for the job
    return f"https://{host}{path if host in _CASE_MATTERS else path.lower()}" + (f"?{urlencode(kept)}" if kept else "") + route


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
    if not path.is_file():
        raise _no_job(folder, _repo_of(Path(folder)))
    try:
        state = YAML().load(path.read_text(encoding="utf-8"))
    except OSError as e:
        raise JobError(file_trouble("read", path, e)) from e
    except YAMLError as e:
        raise JobError(f"{path} isn't valid YAML{at_line(e)}. Undo your last change to it: look there and at the lines above for a quote or bracket "
                       "left open, or text with a colon that needs quotes around it. Your documents in the folder are fine.") from e
    except ValueError as e:  # ruamel reads `2026-13-45` as a date that can't be built
        raise JobError(bad_date(path, e)) from e
    if not isinstance(state, dict):
        raise JobError(f"{path} isn't a job's state file: it should hold lines such as `company: ...` and `role: ...`. Write those two back. "
                       "Your documents in the folder are fine.")
    for key in ("company", "role"):
        if not isinstance(state.get(key), str) or not state[key].strip():
            raise JobError(f"{path} has no `{key}`. Add a line `{key}: ...` to it.")
    if state.get("outputs") is None:
        state["outputs"] = []
    elif not isinstance(state["outputs"], list):
        raise JobError(f"In {path}, `outputs` should be a list, such as `outputs: [fit-report]`.")
    _check_tracking(path, state)
    return state


def _status_name(status) -> str | None:
    """The status as it is written in a state file, whatever its case, or None if it isn't one."""
    text = str(status).strip().lower()
    return next((s for s in STATUSES if s.lower() == text), None)


def _check_tracking(path: Path, state: dict) -> None:
    """A hand-edited `status` in any case is read as the status; anything else that can't be used raises its fix."""
    statuses = f"Use one of: {', '.join(STATUSES)}. Fix it, or delete the line, then run this again."
    if state.get("status") is not None:
        name = _status_name(state["status"])
        if name is None:
            raise JobError(f"In {path}, `status: {state['status']}` isn't a status. {statuses}")
        state["status"] = name
    history = state.get("history")
    if history is None:
        return
    if not isinstance(history, list):
        raise JobError(f"In {path}, `history` should be a list of dated entries, such as "
                       "`history: [{date: 2026-12-15, status: Applied}]`. Fix it or delete the line, then run this again.")
    for entry in history:
        if not isinstance(entry, dict) or "date" not in entry or "status" not in entry:
            raise JobError(f"In {path}, each entry in `history` should have a date and a status, such as "
                           f"`- {{date: 2026-12-15, status: Applied}}`, not `{entry}`. Fix it, then run this again.")
        if _iso_date(entry["date"]) is None:
            raise JobError(f"In {path}, the history date `{entry['date']}` isn't a date. Write dates as 2026-12-15, then run this again.")
        if _status_name(entry["status"]) is None:
            raise JobError(f"In {path}, `status: {entry['status']}` isn't a status. {statuses}")


def _iso_date(value) -> str | None:
    if isinstance(value, date):
        return value.isoformat()
    try:
        return date.fromisoformat(str(value).strip()).isoformat() if re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(value).strip()) else None
    except ValueError:
        return None


def bad_date(file, error: ValueError) -> str:
    """ruamel reads `2026-13-45` as a date that can't be built."""
    return f"{file} has a date that doesn't exist ({error}). Write dates as 2026-12-15, then run this again."


def _write_state(folder: Path, state: dict) -> None:
    write_yaml(Path(folder) / "state.yaml", state)


def write_yaml(path: Path, data) -> None:
    """Write a YAML file whole or not at all: a crash or a full disk mid-write leaves the old file as it was. A file
    already there keeps its own line endings; a new one gets the system's."""
    out, yaml = io.StringIO(), YAML()
    yaml.width = 1 << 30  # never fold a long value, such as a link, onto the next line
    yaml.dump(data, out)
    write_atomic(path, out.getvalue().replace("\n", line_ending(path)).encode("utf-8"))


def line_ending(path: Path) -> str:
    """The line ending a file already uses (its first line's), or the system's for a new or one-line file."""
    try:
        with open(path, "rb") as file:
            first = file.readline()
    except OSError:
        return os.linesep
    return "\r\n" if first.endswith(b"\r\n") else "\n" if first.endswith(b"\n") else os.linesep


def record_output(folder: Path, name: str, done: bool = True, verdict: str | None = None) -> None:
    """Note in the job's state file that an output (such as `fit-report`) is done, or with done=False, that it no longer is.
    A fit report that passed its check records its verdict with it, and loses it when it no longer passes."""
    state = load_job(folder)
    outputs, had = state["outputs"], state.get("verdict")
    if done:
        now_outputs = outputs if name in outputs else [*outputs, name]
        now_verdict = had if verdict is None else verdict
    else:
        now_outputs = [o for o in outputs if o != name]
        now_verdict = None if name == FIT_REPORT else had
    if now_outputs == outputs and now_verdict == had:
        return
    if now_outputs != outputs:
        state["outputs"] = now_outputs
    if now_verdict is None:
        state.pop("verdict", None)
    else:
        state["verdict"] = now_verdict
    _write_state(Path(folder), state)


def record_check(folder: Path, is_open: bool, today: date | None = None) -> None:
    """Note in the job's state file whether its posting was still open, and on which day it was checked. Every other
    line, comments included, stays as it was."""
    state = load_job(folder)
    state["open"] = is_open
    state["checked"] = (today or date.today()).isoformat()
    _write_state(Path(folder), state)


def fill_description(folder: Path, text: str) -> bool:
    """Give a job saved with no posting text (an empty or blank description.txt) the text given. Text already there is
    never replaced. Returns whether it was written."""
    path = Path(folder) / "description.txt"
    try:
        if not text.strip() or path.read_bytes().decode("utf-8").strip():
            return False
    except FileNotFoundError:
        pass
    except UnicodeDecodeError:  # text, in another encoding
        return False
    write_atomic(path, text.encode("utf-8"))
    return True


def fill_state(folder: Path, key: str, value) -> None:
    """Add a line the job's state file doesn't have yet (such as `career_ops_score`); one already there stays as it is.
    Every other line, comments included, stays as it was."""
    state = load_job(folder)
    if state.get(key) is None:
        state[key] = value
        _write_state(Path(folder), state)


FIT_REPORT = "fit-report"
CAREER_OPS_SCORE = "career_ops_score"  # the score out of 5 career-ops gave a job imported from there


def fit_status(folder: Path) -> str:
    """`done` once a fit report has passed its check, `unchecked` while its fit.json hasn't, or `none`."""
    if FIT_REPORT in load_job(folder)["outputs"]:
        return "done"
    return "unchecked" if (Path(folder) / "fit.json").exists() else "none"


def unreported(root: Path) -> list[tuple[Path, dict, str]]:
    """The saved jobs still to be judged, the last added first, each with its state and description: no fit report that passed
    its check, no score from career-ops, not applied to or set aside, and not known to be closed."""
    waiting = []
    for folder, state in saved_jobs(root):
        if (state.get("status") in (None, "Evaluated") and FIT_REPORT not in state["outputs"] and state.get("open") is not False
                and not is_number(state.get(CAREER_OPS_SCORE))):
            try:
                description = (folder / "description.txt").read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError):
                description = ""  # listed all the same: `fit` says what is wrong with it
            waiting.append((folder, state, description))
    return sorted(waiting, key=lambda job: str(job[1].get("added")), reverse=True)


STATUSES = ("Evaluated", "Applied", "Responded", "Assessment", "Interview", "Offer", "Hired", "Rejected", "Discarded")


def set_status(folder: Path, status: str, note: str | None = None, today: date | None = None) -> tuple[str, bool]:
    """Set where the application stands, and add a dated entry, with the note if one is given, to the job's history.
    Every other line, comments included, stays as it was. The status the job already has, with no note, adds nothing.
    Returns the status as it is written, and whether anything was."""
    name = _status_name(status)
    if name is None:
        raise JobError(f"`{status}` isn't a status. Use one of: {', '.join(STATUSES)}.")
    state = load_job(folder)
    history = state.get("history") or []
    if state.get("status") == name and not (note and note.strip()):
        return name, False
    entry = {"date": (today or date.today()).isoformat(), "status": name}
    if note and note.strip():
        note = note.strip()
        entry["note"] = LiteralScalarString(note) if "\n" in note else note  # several lines stay readable by hand
    state["status"] = name
    entry = CommentedMap(entry)
    if history:
        _move_trailing_comment(history[-1], entry)
        history.append(entry)
    else:
        state["history"] = [entry]
    _write_state(Path(folder), state)
    return name, True


@dataclass(frozen=True)
class JobSummary:
    slug: str
    company: str | None
    role: str | None
    verdict: str | None  # the fit report's, once it has passed the check
    status: str | None  # where the application stands; Evaluated for a job saved before statuses with a fit report
    changed: str | None  # the day the status last changed, or the job was added
    problem: str | None = None  # why the job's state file can't be read, with the fix
    score: float | None = None  # the score out of 5 career-ops gave it, for a job imported from there
    url: str | None = None  # the link to its posting, as saved


def _move_trailing_comment(old, new: CommentedMap) -> None:
    """YAML keeps the comment lines written under a list with its last entry. Before an entry is appended, they move to
    the new one, so they stay under the list (above the lines they were written for), and an inline comment stays put."""
    if not isinstance(old, CommentedMap) or not old:
        return
    last = list(old)[-1]
    token = (old.ca.items.get(last) or [None, None, None])[2]
    if token is None or "\n" not in token.value.rstrip("\n"):
        return
    inline, _, below = token.value.partition("\n")
    old.ca.items[last][2] = CommentToken(inline + "\n", token.start_mark) if inline.strip() else None
    key = list(new)[-1]
    gap = "" if isinstance(new[key], LiteralScalarString) else "\n"  # a block of lines already ends its line
    new.ca.items[key] = [None, None, CommentToken(gap + below, CommentMark(0)), None]


def shown_status(state: dict) -> str | None:
    """Where an application stands, as a job's state says: its status, or Evaluated for a job saved before statuses
    that has a fit report."""
    status = state.get("status")
    return "Evaluated" if status is None and FIT_REPORT in (state.get("outputs") or []) else status


def list_jobs(root: Path) -> list[JobSummary]:
    """Every saved job, by folder name. Reads only: a status worked out for an old job is shown, never written."""
    rows = []
    for path in _state_files(root):
        folder = path.parent
        try:
            state = load_job(folder)
        except JobError as e:
            rows.append(JobSummary(folder.name, None, None, None, None, None, problem=str(e)))
            continue
        verdict = None
        if FIT_REPORT in state["outputs"]:  # as checked by `fit`; a job checked before verdicts were recorded: fit.json
            verdict = state["verdict"] if isinstance(state.get("verdict"), str) else _verdict(folder)
        status = shown_status(state)
        set_on = [e["date"] for e in state.get("history") or [] if _status_name(e["status"]) == status]
        changed = _iso_date(set_on[-1]) if set_on else _iso_date(state.get("added"))
        score = state.get(CAREER_OPS_SCORE)
        score = float(score) if is_number(score) else None
        url = state["url"] if isinstance(state.get("url"), str) and state["url"].strip() else None
        rows.append(JobSummary(folder.name, state["company"], state["role"], verdict, status, changed, score=score, url=url))
    return rows


def _verdict(folder: Path) -> str | None:
    try:
        report = json.loads((folder / "fit.json").read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None
    verdict = report.get("verdict") if isinstance(report, dict) else None
    return verdict if isinstance(verdict, str) else None
