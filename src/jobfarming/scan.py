"""Discovery scan: read the job boards of the companies the user tracks, and list the new postings in the pipeline.

Each board is read in one request through its job system's public API (Greenhouse, Ashby, Lever), the way career-ops'
scanner does (MIT, see THIRD_PARTY_NOTICES.md). Nothing becomes a job until the user picks it from the pipeline.
"""

import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from urllib.parse import urlsplit

from ruamel.yaml import YAML, YAMLError
from ruamel.yaml.comments import CommentedMap, CommentedSeq

from jobfarming import fetch
from jobfarming.fetch import BoardFailure, Opener, one_line, read_board, resolve_board
from jobfarming.filters import passes_filters
from jobfarming.jobs import posting_key, saved_links, write_yaml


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
    seen |= {posting_key(link) for link in saved_links(root)}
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
    resolved = resolve_board(link)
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
    other = resolve_board(saved) if isinstance(saved, str) else None
    return other is not None and (other[0], other[1].rsplit("/", 1)[1].lower()) == (resolved[0], resolved[1].rsplit("/", 1)[1].lower())
