"""Discovery scan: read the job boards of the companies the user tracks, and list the new postings in the pipeline.

Each board is read in one request through its job system's public API (Greenhouse, Ashby, Lever), the way career-ops'
scanner does (MIT, see THIRD_PARTY_NOTICES.md). Nothing becomes a job until the user picks it from the pipeline.
"""

import http.client
import json
import re
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path
from urllib.parse import urlsplit

from ruamel.yaml import YAML, YAMLError
from ruamel.yaml.comments import CommentedMap, CommentedSeq

from jobfarming import fetch
from jobfarming.fetch import (
    GREENHOUSE_HOSTS,
    LEVER_HOSTS,
    Closed,
    Opener,
    Unreadable,
    _ashby,
    _greenhouse,
    _lever,
    _safe,
    _with_meta,
    posting_link,
)
from jobfarming.filters import passes_filters
from jobfarming.jobs import _saved_url, jobs_folder, posting_key, write_yaml


@dataclass(frozen=True)
class Posting:
    """One posting on a board, as the board lists it."""
    url: str
    role: str
    company: str | None
    location: str | None
    description: str


@dataclass(frozen=True)
class Board:
    """A board that was read: its link as saved, and its postings."""
    link: str
    postings: list[Posting]


@dataclass(frozen=True)
class BoardFailure:
    """A board that couldn't be read: what happened and how to fix it."""
    message: str


def read_board(link: str, opener: Opener | None = None, now: datetime | None = None) -> Board | BoardFailure:
    """Every posting on a company's job board, read in one request, or why it can't be read."""
    resolved = _resolve_board(link)
    if resolved is None:
        return BoardFailure(f"`{link}` isn't a Greenhouse, Ashby or Lever job board. Give the link of the company's list of jobs, like "
                            "https://job-boards.greenhouse.io/acme, https://jobs.ashbyhq.com/acme or https://jobs.lever.co/acme.")
    system, board_link, api_url = resolved
    name, board_name = system.capitalize(), board_link.rsplit("/", 1)[1]
    try:
        status, body = (opener or fetch._urlopen)(api_url)
    except (OSError, http.client.HTTPException) as e:
        if "larger than" in str(e):
            return BoardFailure(f"{name}'s answer for this board is larger than jobfarming reads at once ({e}). Add its jobs one at a "
                                "time with add-job instead.")
        return BoardFailure(f"Couldn't reach {name} ({e or type(e).__name__}). Check the internet connection, then run this again.")
    if status == 404:
        public = " public" if system == "ashby" else ""
        return BoardFailure(f"{name} has no{public} board called `{board_name}` (HTTP 404). Open the company's careers page, follow it "
                            "to its list of jobs, and use that link.")
    if status != 200:
        return BoardFailure(f"{name} answered HTTP {status} instead of the board. Run this again later.")
    try:
        return Board(board_link, _postings(system, board_link, json.loads(body.decode("utf-8")), now or datetime.now(UTC)))
    except (UnicodeDecodeError, ValueError, KeyError, TypeError, AttributeError):
        return BoardFailure(f"{name}'s answer isn't a job board jobfarming can read. Open the link in a browser: if it lists jobs, "
                            "the board's format has changed.")


def _postings(system: str, board_link: str, data, now: datetime) -> list[Posting]:
    items, reader = {"greenhouse": (lambda d: d["jobs"], _greenhouse),
                     "lever": (lambda d: d, _lever),
                     "ashby": (lambda d: d["jobs"], lambda item, i, n: _ashby({"jobs": [item]}, i, n))}[system]
    listed_items = items(data)
    if not isinstance(listed_items, list):
        raise TypeError("not a list of postings")
    postings = []
    for item in listed_items:
        try:
            job_id = str(item["id"])
            found = reader(item, job_id, now)
        except (ValueError, KeyError, TypeError, AttributeError):  # one broken posting doesn't hide the rest of the board
            continue
        if isinstance(found, (Closed, Unreadable)):  # past its deadline
            continue
        title, company, text, meta, *listed = found
        # The link is built on this board from the posting's id, never taken from the board's answer: it can't point at another
        # company's board or carry extra text, and `add-job --url` can read it.
        if not (re.fullmatch(r"[0-9]+", job_id) if system == "greenhouse" else _safe(job_id)):
            continue
        url = f"{board_link}/jobs/{job_id}" if system == "greenhouse" else f"{board_link}/{job_id}"
        role = one_line(title)
        if listed == [False] or not role:
            continue
        location = one_line(meta.get("Location")) or None
        postings.append(Posting(url, role, one_line(company) or None, location, _with_meta(text, meta)))
    return postings


_ESCAPE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]|[\x00-\x1f\x7f-\x9f]")


def one_line(text) -> str:
    """Board text as one plain line: no line breaks, terminal escapes or other control characters, so a title can't pass for
    a line of jobfarming's own output."""
    return " ".join(_ESCAPE.sub(" ", text).split()) if isinstance(text, str) else ""


def _resolve_board(link: str) -> tuple[str, str, str] | None:
    """The job system of a board link, the board's link written one way, and the fixed-host API URL that lists it."""
    try:
        parts = urlsplit(posting_link(link))
        port = parts.port
    except ValueError:
        return None
    if parts.scheme not in ("http", "https") or parts.username is not None or port is not None:
        return None
    host = (parts.hostname or "").lower()
    name = re.match(r"/([^/]+)", parts.path)
    if host in GREENHOUSE_HOSTS and name and _safe(name[1]):
        board_host = "job-boards.eu.greenhouse.io" if ".eu." in host else "job-boards.greenhouse.io"
        return ("greenhouse", f"https://{board_host}/{name[1]}",
                f"https://boards-api.greenhouse.io/v1/boards/{name[1]}/jobs?content=true")
    if host in LEVER_HOSTS and name and _safe(name[1]):
        return "lever", f"https://{host}/{name[1]}", f"https://{LEVER_HOSTS[host]}/v0/postings/{name[1]}?mode=json"
    if host == "jobs.ashbyhq.com" and name and _safe(name[1]):
        return "ashby", f"https://{host}/{name[1]}", f"https://api.ashbyhq.com/posting-api/job-board/{name[1]}"
    return None


class ScanError(Exception):
    """The scan can't start: the message says why and how to fix it."""


ENTRY_FIX = "Write each company with its name and board link, like `- {name: Acme, board: https://jobs.lever.co/acme}`."


@dataclass(frozen=True)
class Found:
    """A posting the scan added to the pipeline, and whether it passed the search filters."""
    url: str
    company: str
    role: str
    location: str | None
    found: str
    filter: str  # passed or skipped
    reason: str | None = None  # why it was skipped


@dataclass
class ScanReport:
    added: list[Found] = field(default_factory=list)
    failed: list[tuple[str, str]] = field(default_factory=list)  # (company, what went wrong and how to fix it)


SECONDS_BETWEEN_REQUESTS = 1.0  # to the same job system, so a scan of many boards never hammers one


def _throttled(opener: Opener, wait: Callable[[float], None]) -> Opener:
    asked: set[str] = set()

    def throttled(url: str) -> tuple[int, bytes]:
        host = urlsplit(url).hostname or ""
        if host in asked:
            wait(SECONDS_BETWEEN_REQUESTS)
        asked.add(host)
        return opener(url)

    return throttled


def companies_file(root: Path) -> Path:
    return Path(root) / "data" / "companies.yaml"


def pipeline_file(root: Path) -> Path:
    return Path(root) / "data" / "pipeline.yaml"


def load_companies(root: Path) -> list:
    """The tracked companies, as written in data/companies.yaml. Raises ScanError when there are none or the file can't be read."""
    path = companies_file(root)
    none_yet = "No company is tracked yet. Add one with `jobfarming add-company <board link>`."
    if not path.exists():
        raise ScanError(none_yet)
    try:
        companies = YAML().load(path.read_text(encoding="utf-8"))
    except YAMLError as e:
        mark = getattr(e, "problem_mark", None)
        where = f" at line {mark.line + 1}" if mark else ""
        raise ScanError(f"data/companies.yaml isn't valid YAML{where}. Check that every opened bracket or quote is closed. {ENTRY_FIX}") from e
    if not companies:
        raise ScanError(none_yet)
    if not isinstance(companies, list):
        raise ScanError(f"data/companies.yaml should be a list of companies. {ENTRY_FIX}")
    return companies


def _load_pipeline(path: Path) -> CommentedSeq:
    start_over = "or move the file away to start a new pipeline."
    try:
        entries = YAML().load(path.read_text(encoding="utf-8")) if path.exists() else None
    except YAMLError as e:
        mark = getattr(e, "problem_mark", None)
        where = f" at line {mark.line + 1}" if mark else ""
        raise ScanError(f"data/pipeline.yaml isn't valid YAML{where}. Fix that line, {start_over}") from e
    if entries is None:
        return CommentedSeq()
    if not isinstance(entries, list):
        raise ScanError(f"data/pipeline.yaml should be a list of postings. Fix it, {start_over}")
    return entries


def scan(root: Path, opener: Opener | None = None, wait: Callable[[float], None] | None = None,
         today: date | None = None) -> ScanReport:
    """Read every tracked company's board and add the postings not seen before to the pipeline."""
    from jobfarming.profile import load_profile

    report = ScanReport()
    preferences = load_profile(root).preferences
    opener = _throttled(opener or fetch._urlopen, wait or time.sleep)
    companies = load_companies(root)
    path = pipeline_file(root)
    entries = _load_pipeline(path)
    found_on = (today or date.today()).isoformat()
    seen = {posting_key(e.get("url")) for e in entries if isinstance(e, dict)}
    seen |= {posting_key(_saved_url(state.parent)) for state in jobs_folder(root).glob("*/state.yaml")}
    for company in companies:
        if not (isinstance(company, dict) and all(isinstance(company.get(k), str) and company[k].strip() for k in ("name", "board"))):
            given = [company] if not isinstance(company, dict) else [company.get("name"), company.get("board")]
            label = next((one_line(str(g)) for g in given if g is not None and one_line(str(g))), "an entry")
            report.failed.append((label, ENTRY_FIX))
            continue
        board = read_board(company["board"], opener)
        if isinstance(board, BoardFailure):
            report.failed.append((company["name"], board.message))
            continue
        for posting in board.postings:
            key = posting_key(posting.url)
            if key in seen:
                continue
            seen.add(key)
            job = {"company": company["name"], "role": posting.role, "description": posting.description}
            hits = passes_filters(job, preferences)[1]  # in a scan, a title without the keywords is skipped too
            reason = " ".join(h.reason for h in hits) or None
            entry = Found(posting.url, company["name"], posting.role, posting.location, found_on,
                          "skipped" if hits else "passed", reason)
            report.added.append(entry)
            entries.append(CommentedMap((k, v) for k, v in vars(entry).items() if v is not None))
    if report.added:  # nothing new: the file stays exactly as it was
        write_yaml(path, entries)
    return report


COMPANIES_HEADER = """\
# Companies whose job boards `jobfarming scan` reads. Add one with `jobfarming add-company <board link>`.
# Each is a name and its Greenhouse, Ashby or Lever board link, one company per line; to stop tracking one, delete its line."""


@dataclass(frozen=True)
class Tracked:
    name: str
    link: str
    postings: int | None  # how many the board lists now; None when it was already tracked (not read again)
    added: bool


def add_company(root: Path, link: str, name: str | None = None, opener: Opener | None = None) -> Tracked | BoardFailure:
    """Track a company's board: read it first, and save it to data/companies.yaml only if its jobs can be read."""
    path = companies_file(root)
    text = path.read_text(encoding="utf-8") if path.exists() else ""
    try:
        companies = YAML().load(text) if text.strip() else None
    except YAMLError:
        companies = load_companies(root)  # raises with the line and the fix
    if companies is not None and not isinstance(companies, list):
        load_companies(root)  # raises: not a list
    resolved = _resolve_board(link)
    for company in companies or []:
        if resolved is not None and isinstance(company, dict) and _same_board(company.get("board"), resolved):
            return Tracked(str(company.get("name")), str(company.get("board")), None, added=False)
    board = read_board(link, opener)
    if isinstance(board, BoardFailure):
        return board
    if not name or not name.strip():
        named = next((p.company for p in board.postings if p.company), None)
        slug = board.link.rsplit("/", 1)[1]
        name = named or (slug[:1].upper() + slug[1:] if slug.islower() else slug)
    if not companies:  # no file, an empty one, or one whose last company was deleted: start the list again
        companies = CommentedSeq()
        kept = [line.strip()[1:].strip() for line in text.splitlines() if line.strip().startswith("#")]
        companies.yaml_set_start_comment("\n".join(kept) if kept else COMPANIES_HEADER.replace("# ", ""))
    entry = CommentedMap([("name", one_line(name)), ("board", board.link)])
    entry.fa.set_flow_style()  # one line per company, so deleting a line stops tracking it
    companies.append(entry)
    write_yaml(path, companies)
    return Tracked(one_line(name), board.link, len(board.postings), added=True)


def _same_board(saved, resolved: tuple[str, str, str]) -> bool:
    """Whether a saved board link names the same board, however its host or case is written."""
    other = _resolve_board(saved) if isinstance(saved, str) else None
    return other is not None and (other[0], other[1].rsplit("/", 1)[1].lower()) == (resolved[0], resolved[1].rsplit("/", 1)[1].lower())
