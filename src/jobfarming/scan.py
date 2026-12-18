"""Discovery scan: read the job boards of the companies the user tracks, and list the new postings in the pipeline.

Each board is read through its job system's public API, the way career-ops'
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
from jobfarming.fetch import BoardFailure, Opener, one_line, read_board
from jobfarming.filters import passes_filters
from jobfarming.job_systems import find_board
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
    read: int = 0  # boards read
    partial: list[tuple[str, str]] = field(default_factory=list)  # (company, how much of its board was read, and why not all)


SECONDS_BETWEEN_REQUESTS = 1.0  # to the same job system, so a scan of many boards never hammers one
SECONDS_WHEN_BUSY = (10.0, 30.0)  # before asking again, when a job system says it is asked too often (HTTP 429)


def _throttled(opener: Opener, wait: Callable[[float], None]) -> Opener:
    asked: set[str] = set()

    def throttled(url: str, *data: bytes) -> tuple[int, bytes]:
        system = ".".join((urlsplit(url).hostname or "").split(".")[-2:])  # some give each company a host of its own
        if system in asked:
            wait(SECONDS_BETWEEN_REQUESTS)
        asked.add(system)
        answer = opener(url, *data)
        for seconds in SECONDS_WHEN_BUSY:
            if answer[0] != 429:
                break
            wait(seconds)
            answer = opener(url, *data)
        return answer

    return throttled


def companies_file(root: Path) -> Path:
    return Path(root) / "data" / "companies.yaml"


def pipeline_file(root: Path) -> Path:
    return Path(root) / "data" / "pipeline.yaml"


def load_companies(root: Path) -> list:
    """The tracked companies, as written in data/companies.yaml. Raises ScanError when there are none or the file can't be read."""
    companies, _ = _read_companies(companies_file(root))
    if not companies:
        raise ScanError("No company is tracked yet. Add one with `jobfarming add-company <board link>`.")
    return companies


def _read_companies(path: Path) -> tuple[list | None, str]:
    """The companies file's list (None when it is missing or holds none) and its text. Raises ScanError when it can't be read."""
    text = _read_text(path)
    try:
        companies = YAML().load(text) if text.strip() else None
    except YAMLError as e:
        raise ScanError(_yaml_problem("data/companies.yaml", e, ENTRY_FIX)) from e
    if companies is not None and not isinstance(companies, list):
        raise ScanError(f"data/companies.yaml should be a list of companies. {ENTRY_FIX}")
    return companies, text


def _read_text(path: Path) -> str:
    """A data file's text, '' when it doesn't exist."""
    try:
        return path.read_text(encoding="utf-8") if path.exists() else ""
    except UnicodeDecodeError as e:
        raise ScanError(f"data/{path.name} isn't saved as UTF-8. Open it in your editor and save it with UTF-8 encoding.") from e


def _company(entry) -> tuple[str, str, str | None]:
    """A tracked company's name and board link, and what is wrong with the entry, if anything."""
    if not isinstance(entry, dict):
        return one_line(str(entry)) if entry is not None else "", "", ENTRY_FIX
    name, link = (one_line(str(entry[k])) if isinstance(entry.get(k), (str, int, float)) else "" for k in ("name", "board"))
    unknown = [str(key) for key in entry if key not in ("name", "board")]
    if unknown:
        return name, link, f"`{unknown[0]}` isn't part of a company: check its spelling. {ENTRY_FIX}"
    if not name or not link:
        return name, link, ENTRY_FIX
    return name, link, None


def _yaml_problem(file: str, error: YAMLError, fix: str) -> str:
    """What is wrong in a YAML file the user edits by hand, and where to look."""
    mark = getattr(error, "problem_mark", None)
    where = f" at line {mark.line + 1}" if mark else ""
    problem = str(getattr(error, "problem", ""))
    if "\t" in problem or "\\t" in problem:  # the parser writes the tab as `\t`
        return f"{file} has a tab{where}. YAML indents with spaces only: replace the tab with spaces."
    return (f"{file} isn't valid YAML{where}. A quote or bracket left open earlier in the file shows up here: look above that line "
            f"too. {fix}")


def _load_pipeline(path: Path) -> CommentedSeq:
    start_over = "or move the file away to start a new pipeline."
    try:
        text = _read_text(path)
        entries = YAML().load(text) if text.strip() else None
    except YAMLError as e:
        raise ScanError(_yaml_problem("data/pipeline.yaml", e, f"Fix it, {start_over}")) from e
    if entries is None:
        return CommentedSeq()
    if not isinstance(entries, list):
        raise ScanError(f"data/pipeline.yaml should be a list of postings. Fix it, {start_over}")
    return entries


def scan(root: Path, opener: Opener | None = None, wait: Callable[[float], None] | None = None,
         today: date | None = None, reading: Callable[[str], None] | None = None) -> ScanReport:
    """Read every tracked company's board and add the postings not seen before to the pipeline. `reading` is told each
    company's name as its board is read, since a scan of large boards can take minutes."""
    from jobfarming.profile import load_profile

    report = ScanReport()
    preferences = load_profile(root).preferences
    opener = _throttled(opener or fetch.open_board, wait or time.sleep)
    companies = load_companies(root)
    path = pipeline_file(root)
    entries = _load_pipeline(path)
    found_on = (today or date.today()).isoformat()
    seen = {posting_key(e.get("url")) for e in entries if isinstance(e, dict)}
    seen |= {posting_key(link) for link in saved_links(root)}
    for company in companies:
        name, link, problem = _company(company)
        if problem:
            report.failed.append((name or link or "an entry", problem))
            continue
        if reading:
            reading(name)
        board = read_board(link, opener)
        if isinstance(board, BoardFailure):
            report.failed.append((name, board.message))
            continue
        report.read += 1
        if board.partial:
            report.partial.append((name, board.partial))
        before = len(report.added)
        for posting in board.postings:
            key = posting_key(posting.url)
            if key in seen:
                continue
            seen.add(key)
            job = {"company": name, "role": posting.role, "description": posting.description}
            hits = passes_filters(job, preferences)[1]  # in a scan, a title without the keywords is skipped too
            reason = " ".join(h.reason for h in hits) or None
            entry = Found(posting.url, name, posting.role, posting.location, found_on,
                          "skipped" if hits else "passed", reason)
            report.added.append(entry)
            entries.append(CommentedMap((k, v) for k, v in vars(entry).items() if v is not None))
        if len(report.added) > before:  # after each board, so a scan stopped partway keeps what it found; nothing new: untouched
            write_yaml(path, entries)
    return report


COMPANIES_HEADER = """\
# Companies whose job boards `jobfarming scan` reads. Add one with `jobfarming add-company <board link>`.
# Each is a name and its job board's link, one company per line; to stop tracking one, delete its line."""


@dataclass(frozen=True)
class Tracked:
    name: str
    link: str
    postings: int | None  # how many the board lists now; None when it was already tracked (not read again)


def add_company(root: Path, link: str, name: str | None = None, opener: Opener | None = None,
                wait: Callable[[float], None] | None = None) -> Tracked | BoardFailure:
    """Track a company's board: read it first, and save it to data/companies.yaml only if its jobs can be read."""
    path = companies_file(root)
    companies, text = _read_companies(path)
    found = find_board(link)
    for company in companies or []:
        if found is not None and isinstance(company, dict) and _same_board(company.get("board"), found[1].link):
            return Tracked(str(company.get("name")), str(company.get("board")), None)
    board = read_board(link, _throttled(opener or fetch.open_board, wait or time.sleep), whole=False)
    if isinstance(board, BoardFailure):
        return board
    if not board.count and found[0].empty_is_unknown:
        system = found[0].name
        return BoardFailure(f"{system} lists no jobs for `{board.name}`, and answers the same for a company it doesn't have. Check the "
                            "name in the link; if it is right, track the company once it has a job open.")
    name = one_line(name)
    if not name:
        named = next((p.company for p in board.postings if p.company), None)
        slug = board.name
        name = named or (slug[:1].upper() + slug[1:] if slug.islower() else slug)
    if not companies:  # no file, an empty one, or one whose last company was deleted: start the list again
        companies = CommentedSeq()
        kept = [line.strip()[1:].strip() for line in text.splitlines() if line.strip().startswith("#")]
        companies.yaml_set_start_comment("\n".join(kept) if kept else COMPANIES_HEADER.replace("# ", ""))
    entry = CommentedMap([("name", name), ("board", board.link)])
    entry.fa.set_flow_style()  # one line per company, so deleting a line stops tracking it
    companies.append(entry)
    write_yaml(path, companies)
    return Tracked(name, board.link, board.count)


def _same_board(saved, board_link: str) -> bool:
    """Whether a saved board link names the same board: find_board writes a board's link one way, so only case can differ."""
    other = find_board(saved) if isinstance(saved, str) else None
    return other is not None and other[1].link.lower() == board_link.lower()
