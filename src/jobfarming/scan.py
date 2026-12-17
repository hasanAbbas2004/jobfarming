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
    _resolve,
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
        return BoardFailure(f"Couldn't reach {name} ({e or type(e).__name__}). Check the internet connection, then run this again.")
    if status == 404:
        public = " public" if system == "ashby" else ""
        return BoardFailure(f"{name} has no{public} board called `{board_name}` (HTTP 404). Open the company's careers page, follow it "
                            "to its list of jobs, and use that link.")
    if status != 200:
        return BoardFailure(f"{name} answered HTTP {status} instead of the board. Run this again later.")
    try:
        return Board(board_link, _postings(system, json.loads(body.decode("utf-8")), now or datetime.now(UTC)))
    except (UnicodeDecodeError, ValueError, KeyError, TypeError, AttributeError):
        return BoardFailure(f"{name}'s answer isn't a job board jobfarming can read. Open the link in a browser: if it lists jobs, "
                            "the board's format has changed.")


def _postings(system: str, data, now: datetime) -> list[Posting]:
    items, url_key, reader = {"greenhouse": (lambda d: d["jobs"], "absolute_url", _greenhouse),
                              "lever": (lambda d: d, "hostedUrl", _lever),
                              "ashby": (lambda d: d["jobs"], "jobUrl", lambda item, i, n: _ashby({"jobs": [item]}, i, n))}[system]
    postings = []
    for item in items(data):
        found = reader(item, str(item["id"]), now)
        if isinstance(found, (Closed, Unreadable)):  # past its deadline
            continue
        title, company, text, meta, *listed = found
        url = item.get(url_key)
        # Only a posting link jobfarming can read later, so `add-job --url` works on it and a link can't point elsewhere.
        if listed == [False] or not isinstance(title, str) or not title.strip() or not isinstance(url, str) or _resolve(url) is None:
            continue
        postings.append(Posting(url, title.strip(), company, meta.get("Location"), _with_meta(text, meta)))
    return postings


def _resolve_board(link: str) -> tuple[str, str, str] | None:
    """The job system of a board link, the board's link written one way, and the fixed-host API URL that lists it."""
    parts = urlsplit(posting_link(link))
    host = (parts.hostname or "").lower()
    name = re.match(r"/([^/]+)", parts.path)
    if host in GREENHOUSE_HOSTS and name and _safe(name[1]):
        return ("greenhouse", f"https://{host}/{name[1]}",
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
            label = company if isinstance(company, str) else company.get("name") or company.get("board") if isinstance(company, dict) else None
            report.failed.append((str(label or company), ENTRY_FIX))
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
# Each is a name and a Greenhouse, Ashby or Lever board link; edit or remove them by hand as you like.
"""


@dataclass(frozen=True)
class Tracked:
    name: str
    link: str
    postings: int | None  # how many the board lists now; None when it was already tracked (not read again)
    added: bool


def add_company(root: Path, link: str, name: str | None = None, opener: Opener | None = None) -> Tracked | BoardFailure:
    """Track a company's board: read it first, and save it to data/companies.yaml only if its jobs can be read."""
    path = companies_file(root)
    companies = load_companies(root) if path.exists() and path.read_text(encoding="utf-8").strip() else CommentedSeq()
    resolved = _resolve_board(link)
    if resolved is not None:
        for company in companies:
            if isinstance(company, dict) and _same_board(company.get("board"), resolved[1]):
                return Tracked(str(company.get("name")), resolved[1], None, added=False)
    board = read_board(link, opener)
    if isinstance(board, BoardFailure):
        return board
    if not name or not name.strip():
        named = next((p.company for p in board.postings if p.company), None)
        slug = board.link.rsplit("/", 1)[1]
        name = named or (slug[:1].upper() + slug[1:] if slug.islower() else slug)
    companies.append(CommentedMap([("name", name.strip()), ("board", board.link)]))
    if not path.exists() or not path.read_text(encoding="utf-8").strip():
        companies.yaml_set_start_comment(COMPANIES_HEADER.rstrip("\n"))
    write_yaml(path, companies)
    return Tracked(name.strip(), board.link, len(board.postings), added=True)


def _same_board(saved, link: str) -> bool:
    resolved = _resolve_board(saved) if isinstance(saved, str) else None
    return resolved is not None and resolved[1].lower() == link.lower()
