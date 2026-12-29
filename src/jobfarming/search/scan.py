"""Discovery scan: read the job boards of the companies the user tracks, and list the new postings in the pipeline.

Each board is read through its job system's public API (credits in THIRD_PARTY_NOTICES.md). Nothing becomes a job until the user picks it from the pipeline.
"""

import difflib
import errno
import os
import re
import threading
import time
from collections.abc import Callable
from concurrent.futures import Future
from concurrent.futures import wait as wait_for
from dataclasses import dataclass, field, fields, replace
from datetime import date
from functools import lru_cache
from pathlib import Path
from urllib.parse import unquote_plus, urlsplit

from ruamel.yaml import YAML, YAMLError
from ruamel.yaml.comments import CommentedMap, CommentedSeq
from ruamel.yaml.events import AliasEvent

from jobfarming.basics import at_line, not_utf8, one_line, write_atomic
from jobfarming.jobs import bad_date, posting_key, saved_links, saved_states, tells_jobs_apart, write_yaml
from jobfarming.search import fetch
from jobfarming.search.feeds import FEEDS, FeedError, feed_id, feed_names, load_feeds, read_feed
from jobfarming.search.fetch import Board, BoardFailure, Opener, patient, read_board
from jobfarming.search.filters import (
    OWN_REASON,
    SAVED_ROLE,
    SCAN_REASONS,
    TITLE_CHARACTERS,
    company_key,
    filter_result,
    hits_when_asked,
    only_meta_lines,
    reasons_in,
    short_reason,
)
from jobfarming.search.job_systems import SYSTEMS, JobSystem, board_key, closed_to_tools, find_board, web_address
from jobfarming.search.pipeline import SCAN_KEYS, NotPlain, Pipeline, split_entries, unalias
from jobfarming.search.public_list import SYSTEMS as LISTED_SYSTEMS
from jobfarming.search.public_list import ListedCompany, PublicList, PublicListError


def _key(url) -> str:
    """posting_key, once a link: a scan asks for each pipeline entry's several times. Only a string is a link."""
    return _string_key(url) if isinstance(url, str) else posting_key(None)


@lru_cache(maxsize=1 << 16)
def _string_key(url: str) -> str:
    return posting_key(url)


class ScanError(Exception):
    """The scan can't start: the message says why and how to fix it."""


ENTRY_FIX = "Write each company with its name and board link, like `- {name: Acme, board: https://jobs.lever.co/acme}`."


PUBLIC_LIST = "Stapply"  # `via` of a posting `find` added: its link is its company's own board's, and its title was asked for


@dataclass(frozen=True)
class Found:
    """A posting in the pipeline, and whether it passed the search filters."""
    url: str
    company: str
    role: str
    location: str | None
    found: str
    filter: str  # passed or skipped
    reason: str | None = None  # why it was skipped
    via: str | None = None  # the job feed it was found on: its location is the feed's, often broader than the employer's; or PUBLIC_LIST
    careers_page: str | None = None  # that of the tracked company whose jobs the public list gave: its link alone can't tell
    asked_in: str | None = None  # the countries the user asked `find` for, when it isn't in their remote_regions: that filter lets it by


@dataclass
class ScanReport:
    added: list[Found] = field(default_factory=list)
    rechecked: list[Found] = field(default_factory=list)  # found earlier, and passes or fails the search filters only now
    failed: list[tuple[str, str]] = field(default_factory=list)  # (company, what went wrong and how to fix it)
    read: int = 0  # boards read
    partial: list[tuple[str, str]] = field(default_factory=list)  # (company, how much of its board was read, and why not all)
    closed: int = 0  # postings in the pipeline whose board or feed, read in full, no longer lists them
    dropped: int = 0  # postings closed CLOSED_KEPT_DAYS ago or more, removed from the pipeline
    saved_roles: int = 0  # new postings left out because a saved job has their company and role


def _throttled(opener: Opener, wait: Callable[[float], None]) -> Opener:
    """The opener, asking one job system one thing at a time and pausing between two requests to it, even when several
    boards are read at once."""
    asked: set[str] = set()
    turns: dict[str, threading.Lock] = {}
    since: dict[str, float] = {}  # when each job system's request now under way started
    guard = threading.Lock()
    def waiting(seconds: float) -> None:
        _not_given_up()
        wait(seconds)
        _not_given_up()

    opener = patient(opener, waiting)

    def throttled(url: str, *data: bytes) -> tuple[int, bytes]:
        _not_given_up()
        host = urlsplit(url).hostname or ""
        domain = ".".join(host.split(".")[-2:])  # the job system: some give each company a host of its own
        with guard:
            turn = turns.setdefault(domain, threading.Lock())
        # A request still under way after BOARD_DEADLINE_SECONDS was given up on (see _read_by_deadline): it keeps the old
        # lock, and the requests after it take turns on a new one.
        while True:
            if turn.acquire(timeout=0.2):
                with guard:
                    if turns[domain] is turn:
                        break
                    replaced = turns[domain]  # a read given up on still held it, and others moved on to a new turn
                turn.release()
                turn = replaced
                continue
            _not_given_up()
            with guard:
                if turns[domain] is turn and time.monotonic() - since.get(domain, time.monotonic()) >= BOARD_DEADLINE_SECONDS:
                    turns[domain] = threading.Lock()
                turn = turns[domain]
        since[domain] = time.monotonic()
        try:
            if domain in asked:
                wait(next((system.seconds_between for system in SYSTEMS if system.owns(host)), JobSystem.seconds_between))
            asked.add(domain)
            _not_given_up()
            return opener(url, *data)
        finally:
            turn.release()

    return throttled


# A pipeline of thousands of postings takes seconds to write: once a board, it made a long scan longer. A pipeline that
# takes longer to write than this waits four times as long as its last write took.
SECONDS_BETWEEN_WRITES = 20.0


READ_AHEAD = 2  # answers one worker may hold, read or being read, before the scan takes them: a large board is tens of MB


def _read_at_once(reads: list[tuple[object, Callable[[], object]]], stop: threading.Event) -> list[tuple[Future, threading.Semaphore]]:
    """Run each (key, read) on a worker of its key's own, in order, and different keys at the same time: one job system's
    boards one after another, as its pace asks, and several systems at once. Each read's answer, or what it raised, is in its
    future, taken with `_answer`; a worker reads at most READ_AHEAD ahead of what was taken. Once `stop` is set, no read starts."""
    futures = [Future() for _ in reads]
    groups: dict[object, list] = {}
    slots: dict[object, threading.Semaphore] = {}
    for (key, read), future in zip(reads, futures, strict=True):
        groups.setdefault(key, []).append((read, future))
        slots.setdefault(key, threading.Semaphore(READ_AHEAD))
    for key, group in groups.items():  # daemon threads: a scan stopped with Ctrl+C stops at once
        threading.Thread(target=_read_in_turn, args=(group, slots[key], stop), daemon=True, name="jobfarming-scan-worker").start()
    return [(future, slots[key]) for (key, _), future in zip(reads, futures, strict=True)]


PROGRESS_SECONDS = 30  # how often a scan says it is still reading a board slow to answer
PROGRESS_POSTINGS = 1000  # and how often it says how many of a large board's postings it has checked


def _answer(read: tuple[Future, threading.Semaphore], progress: Callable[[str], None] | None = None):
    """A read's answer, once it is in, which lets its worker read one more. Waits in short steps: on Windows Ctrl+C can't
    stop a wait without a time limit. Every PROGRESS_SECONDS it tells `progress` it is still reading."""
    future, slot = read
    started = told = time.monotonic()
    while not wait_for([future], timeout=min(0.2, PROGRESS_SECONDS)).done:
        if progress and time.monotonic() - told >= PROGRESS_SECONDS:
            told = time.monotonic()
            progress(f"still reading, {round(told - started)} s so far")
    slot.release()
    return future.result()


BOARD_DEADLINE_SECONDS = 300  # a board still being read after this, as by a server sending its answer a few bytes at a time, fails


def _read_in_turn(group: list, slot: threading.Semaphore, stop: threading.Event) -> None:
    while group:  # each answer is let go once it is taken, so finished boards don't stay in memory
        read, future = group.pop(0)
        while not slot.acquire(timeout=0.2):  # READ_AHEAD answers are waiting to be taken
            if stop.is_set():
                break
        if stop.is_set():
            future.cancel()
            continue
        _read_by_deadline(read, future, stop)


_reading = threading.local()  # on a read's own thread: when it is given up on, and the scan's stop


class GivenUp(OSError):
    """A read past its deadline, or of a scan that stopped, asks for nothing more."""


def _not_given_up() -> None:
    stop, deadline = getattr(_reading, "stop", None), getattr(_reading, "deadline", None)
    if (stop is not None and stop.is_set()) or (deadline is not None and time.monotonic() >= deadline):
        raise GivenUp("the scan gave up on this board")


def _read_by_deadline(read: Callable[[], object], future: Future, stop: threading.Event) -> None:
    """Give the future the read's answer, or what it raised; a BoardFailure if it takes longer than BOARD_DEADLINE_SECONDS.
    The read runs on its own daemon thread, left behind when it is too slow, so the boards after it are read all the same."""
    inner: Future = Future()
    deadline = time.monotonic() + BOARD_DEADLINE_SECONDS

    def run() -> None:
        _reading.stop, _reading.deadline = stop, deadline  # a request it makes after either raises GivenUp
        try:
            inner.set_result(read())
        except BaseException as e:  # noqa: BLE001 - given to the scan, which raises it
            inner.set_exception(e)

    threading.Thread(target=run, daemon=True).start()
    while not wait_for([inner], timeout=0.2).done:
        if stop.is_set() or time.monotonic() >= deadline:
            minutes = BOARD_DEADLINE_SECONDS / 60
            future.set_result(BoardFailure(f"Its board was still being read after {minutes:g} minutes, so the scan went on without "
                                           "it. The job system may be slow right now: run the scan again later."))
            return
    if inner.exception() is not None:
        future.set_exception(inner.exception())
    else:
        future.set_result(inner.result())


def companies_file(root: Path) -> Path:
    return Path(root) / "data" / "companies.yaml"


def pipeline_file(root: Path) -> Path:
    return Path(root) / "data" / "pipeline.yaml"


def seen_file(root: Path) -> Path:
    """Postings found before by another tool's scans (career-ops'): one link a line, never listed as new. Kept apart from
    the pipeline, since there are tens of thousands."""
    return Path(root) / "data" / "seen.txt"


SEEN_HEADER = ("# Postings found before by career-ops' scans, one link a line: `jobfarming scan` never lists them as new.\n"
               "# Delete a line to see that posting again.\n")


def _seen_links(root: Path) -> list[str]:
    return _links_in(_read_text(seen_file(root)))


def _links_in(text: str) -> list[str]:
    """The links in data/seen.txt's text, one a line: its comment lines aside."""
    return [line.strip() for line in text.splitlines() if line.strip() and not line.lstrip().startswith("#")]


def add_seen(root: Path, links: list[str]) -> int:
    """Add the links not in data/seen.txt yet to it, keeping every line already there. Returns how many were added."""
    path = seen_file(root)
    text = _read_text(path)
    known = {posting_key(link) for link in _links_in(text)}
    new = []
    for link in links:
        key = posting_key(link)
        if key and key not in known:
            known.add(key)
            new.append(one_line(link))
    if new:
        start = text or SEEN_HEADER
        start += "" if start.endswith("\n") else "\n"
        if path.exists() and not os.access(path, os.W_OK):  # as write_yaml: replacing would get round a read-only file
            raise PermissionError(errno.EACCES, "the file is read-only", str(path))
        write_atomic(path, (start + "\n".join(new) + "\n").encode("utf-8"))
    return len(new)


def load_companies(root: Path, feeds: list | None = None) -> list:
    """The tracked companies, as written in data/companies.yaml. Raises ScanError when the file can't be read, or when
    there are none and no job feed (`feeds`) is tracked either."""
    companies, _ = _read_companies(companies_file(root))
    if not companies and not feeds:
        raise ScanError("No company is tracked yet. Add one with `jobfarming add-company <board link>`, or a job feed with `jobfarming add-feed <name>`.")
    return companies or []


def _read_companies(path: Path) -> tuple[list | None, str]:
    """The companies file's list (None when it is missing or holds none) and its text. Raises ScanError when it can't be read."""
    text = _read_text(path)
    return _read_list(text, "data/companies.yaml", "a list of companies", ENTRY_FIX), text


def _read_list(text: str, file: str, what: str, fix: str) -> list | None:
    """The list in the text of a data file the user may edit by hand, None when it holds nothing. Raises ScanError, with
    `fix`, when it isn't `what`, a list."""
    try:
        entries = YAML().load(text) if text.strip() else None
    except YAMLError as e:
        raise ScanError(_yaml_problem(file, e, fix)) from e
    except ValueError as e:
        raise ScanError(bad_date(file, e)) from e
    if entries is not None and not isinstance(entries, list):
        raise ScanError(f"{file} should be {what}. {fix}")
    return entries


def _read_text(path: Path, newline: str | None = None) -> str:
    """A data file's text, '' when it doesn't exist; with newline="", its line endings as they are."""
    try:
        if not path.exists():
            return ""
        with path.open(encoding="utf-8", newline=newline) as file:  # Path.read_text takes newline only from Python 3.13
            return file.read()
    except UnicodeDecodeError as e:
        raise ScanError(not_utf8(f"data/{path.name}")) from e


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
    where = at_line(error)
    problem = str(getattr(error, "problem", ""))
    if "\t" in problem or "\\t" in problem:  # the parser writes the tab as `\t`
        return f"{file} has a tab{where}. YAML indents with spaces only: replace the tab with spaces."
    return (f"{file} isn't valid YAML{where}. A quote or bracket left open earlier in the file shows up here: look above that line "
            f"too. {fix}")


def _on_the_list(public: Callable[[], PublicList], link: str) -> ListedCompany | BoardFailure:
    """The company at a link that is no board jobfarming reads, from the public job list."""
    if not web_address(link):
        return read_board(link)  # says what a board's link looks like
    try:
        company = public().at(link)
    except PublicListError as e:
        return BoardFailure(f"`{link}` isn't a job board jobfarming reads itself, and the public job list couldn't be searched for it. {e}")
    return company or BoardFailure(f"No company's list of jobs that jobfarming knows is at `{link}`. Look for the company by name with "
                                   "`jobfarming companies`, or give the link of its list of jobs, like https://jobs.lever.co/acme.")


def _read_listed(public: Callable[[], PublicList], link: str) -> Board | BoardFailure:
    company = _on_the_list(public, link)
    return company if isinstance(company, BoardFailure) else public().read(company)


def _once(make: Callable[[], PublicList]) -> Callable[[], PublicList]:
    """A function that gets the public list ready the first time it is asked for, once, whichever thread asks; one that can't be
    read is asked for only once too."""
    turn, made, failed = threading.Lock(), [], []

    def get():
        with turn:
            if failed:
                raise failed[0]
            if not made:
                try:
                    made.append(make())
                except PublicListError as e:
                    failed.append(e)
                    raise
            return made[0]

    return get


def _load_pipeline(path: Path) -> Pipeline:
    """The pipeline, read fast when it is written as a scan writes it, else through ruamel's round trip (which says what is wrong)."""
    text = _read_text(path, newline="")  # an entry kept as it was keeps its line endings
    try:
        return Pipeline.read(text)
    except NotPlain:
        pass
    _no_lost_anchor(text)
    text, aliased = unalias(text)  # written out in full: ruamel would write them back as they were
    entries = _read_list(text.replace("\r\n", "\n"), "data/pipeline.yaml", "a list of postings", "Fix it, or move the file away to start a new pipeline.")
    newline = "\r\n" if "\r\n" in text[:text.find("\n") + 1] else "\n" if "\n" in text else ""
    pipe = Pipeline.whole(CommentedSeq() if entries is None else entries, newline)
    pipe.aliased = aliased
    return pipe


_ALIAS_MEANS = {"closed": "the day it was closed", "found": "the day it was found"}


def _no_lost_anchor(text: str) -> None:
    """Raise ScanError, saying what to write, for an alias (`*id001`) whose anchor (`&id001`) is gone: ruamel would call it a
    quote left open. Earlier scans wrote one closing day so, and deleting the entry that held it by hand breaks the rest."""
    anchors = set(re.findall(r"&([A-Za-z0-9_-]+)", text))
    for n, line in enumerate(text.splitlines(), 1):
        if (m := re.fullmatch(r"\s*-?\s*(?:([\w-]+):\s+)?\*([A-Za-z0-9_-]+)\s*", line)) and m[2] not in anchors:
            gone = f"data/pipeline.yaml line {n} uses *{m[2]}, but the entry that defined it is gone: "
            if not m[1]:
                raise ScanError(gone + "write that entry out in full, or delete the line.")
            if m[1] in _ALIAS_MEANS:  # an example day, not today's: today would start a closed entry's 30 days again
                raise ScanError(gone + f"write {_ALIAS_MEANS[m[1]]} in full, like {m[1]}: 2026-12-01.")
            raise ScanError(gone + f"write its {m[1]} in full.")


def _write_pipeline(path: Path, pipeline: Pipeline) -> None:
    """Write the pipeline whole or not at all, as write_yaml does."""
    content = pipeline.text(os.linesep).encode("utf-8")
    for _ in range(REPLACE_TRIES - 1):
        try:
            return write_atomic(path, content)  # refuses a read-only file
        except PermissionError:  # Windows refuses to replace a file another program has open at that moment: try again
            if path.exists() and not os.access(path, os.W_OK):
                raise
            threading.Event().wait(0.1)
    write_atomic(path, content)


REPLACE_TRIES = 20  # two seconds


# What only a posting's text can tell: a pipeline entry checked again from its saved fields keeps such a skip while the filter is on.
_TEXT_ONLY = {"max_years_required": lambda p: p.max_years_required is not None,
              "blocked_location_phrases": lambda p: bool(p.blocked_location_phrases),
              "max_posting_age_days": lambda p: p.max_posting_age_days is not None,  # its age only grows
              "location_text": lambda p: p.only_remote_regions and any(r.strip() for r in p.remote_regions)}
_ORDER = ["long_title", "blocked_companies", "max_years_required", "title_keywords", "remote_regions", "blocked_locations", "location_text",
          "blocked_location_phrases", "max_posting_age_days", "unlisted_age", "blocked_title_words", "saved_role"]  # as passes_filters gives them


def _recheck_the_rest(entries: list, touched: set[int], preferences, saved: set[str], saved_names: set, today: date | None,
                      report: ScanReport, unread: set[str] = frozenset(), read_in_full: set[str] = frozenset()) -> bool:
    """Check again, with the search filters as they are now, each open entry whose result is the scan's own: one no board or
    feed listed this scan from what the pipeline saved of it (company, role, location), keeping the skips only its text could
    tell, and skipping one found longer ago than max_posting_age_days (kept as it was while its board or feed is in `unread`,
    failed or read only in part this scan, and never for one `read_in_full`, which closing takes care of); and any of a role saved as a job, under another link, no longer passes. Whether any changed."""
    changed, now_listed = False, {f.url: f for f in report.rechecked}
    for entry in entries:
        if not isinstance(entry, CommentedMap) or "closed" in entry or not _filtered_by_scan(entry):
            continue
        own = _key(entry.get("url")) in saved  # the entry of a saved job: checked again and marked saved, but not news
        role, company = entry.get("role"), entry.get("company")
        old = reasons_in(entry.get("reason") or "")
        if not isinstance(role, str) or not role.strip() or old is None:
            continue
        company = company if isinstance(company, str) else ""
        if id(entry) in touched or preferences is None:  # no preferences file: nothing to check against, so each reason stays
            now = [(key, text) for key, text in old if key != "saved_role"]
        else:
            location = entry.get("location") if isinstance(entry.get("location"), str) else None
            job = {"company": company, "role": role, "description": "", "location": location}
            now = [pair for hit in _ruling_out(job, preferences, today, entry) for pair in reasons_in(hit.reason) or []]
            now += [(key, kept) for key, text in old if key in _TEXT_ONLY and _TEXT_ONLY[key](preferences)
                    and (kept := _restated(key, text, preferences, _days_since(entry.get("found"), today or date.today())))]
            days = _days_since(entry.get("found"), today or date.today())
            limit = preferences.max_posting_age_days
            source = _source(entry)
            if source in unread:  # it may be listed still: as it was
                now += [(key, text) for key, text in old if key == "unlisted_age" and limit is not None]
            elif (limit is not None and days is not None and days > limit and source not in read_in_full
                  and not any(k == "max_posting_age_days" for k, _ in now)):
                now.append(("unlisted_age", SCAN_REASONS["unlisted_age"].format(limit=limit)))
        if len(role) > TITLE_CHARACTERS and not any(k == "long_title" for k, _ in now):
            now.append(("long_title", SCAN_REASONS["long_title"]))
        if own or same_job(company, role) in saved_names:  # the saved job's own entry, or its role under another link
            now.append(("saved_role", SAVED_ROLE))
        reason = " ".join(text for _, text in sorted(now, key=lambda pair: _ORDER.index(pair[0]) if pair[0] in _ORDER else 0)) or None
        found = Found(str(entry.get("url")), company, role, entry.get("location"), str(entry.get("found")),
                      "skipped" if reason else "passed", reason, entry.get("via"))
        if found.filter != entry["filter"] and not own:
            now_listed.pop(found.url, None)  # checked earlier this scan too: once, as it is now
            now_listed[found.url] = found
        changed |= _recheck(entry, found)
    report.rechecked = list(now_listed.values())
    return changed


def _still_out_by_text(now: Found, entry, preferences, today: date) -> Found:
    """An entry's new result, with the skips only its description could tell, read when it was picked, kept."""
    if preferences is None:
        return now
    kept = [(key, text) for key, old in reasons_in(entry.get("reason") or "") or []
            if key in ("max_years_required", "location_text", "blocked_location_phrases") and _TEXT_ONLY[key](preferences)
            and (text := _restated(key, old, preferences, _days_since(entry.get("found"), today)))]
    if not kept:
        return now
    said = {**dict(kept), **dict(reasons_in(now.reason or "") or [])}
    return replace(now, filter="skipped", reason=" ".join(said[key] for key in _ORDER if key in said))


def _ruling_out(job: dict, preferences, today: date | None, entry) -> list:
    """The filter hits that skip an entry: all, but for one `find` added or let through, whose title the user asked for, not its
    title, nor its place for one in a country they asked for."""
    asked = entry if entry is not None else {}
    hits = hits_when_asked(job, preferences, one_line(asked.get("asked_in")) or None, today)
    title_asked_for = asked.get("via") == PUBLIC_LIST or asked.get("asked_for") is True
    return [hit for hit in hits if not (title_asked_for and hit.preference == "title_keywords")]


def _on_a_feed(entry) -> bool:
    """Whether a scan reads an entry on the job feed it was found `via`. Any other `via` (the public job list, a LinkedIn
    alert) says only how it was found: a scan reads it on its company's board."""
    return any(feed.name == str(entry.get("via")) for feed in FEEDS.values())


def _days_since(found, today: date) -> int | None:
    """Days from the day an entry was found, saved as a date or as text, to today; None when it isn't a date."""
    try:
        day = found if isinstance(found, date) else date.fromisoformat(str(found))
    except ValueError:
        return None
    return (today - day).days


def _source(entry) -> str | None:
    """Where a scan reads an entry: its feed's name, else its board's `board_key`; None for neither."""
    if _on_a_feed(entry):
        return str(entry["via"])
    if isinstance(entry.get("careers_page"), str):
        return board_key(entry["careers_page"])
    found = find_board(entry["url"]) if isinstance(entry.get("url"), str) else None
    return found[1].link.lower() if found else None


# The figure a kept reason states and the limit it was checked against, for the preferences that have both.
_STATED = {"max_years_required": re.compile(r"(The job asks for )(\d+(?:\.\d+)?)(\D.*? years of experience; your limit is )"
                                            r"(\d+(?:\.\d+)?)(\.)"),
           "max_posting_age_days": re.compile(r"(The posting (?:is|was) )(\d+)( days old(?: when found)?; your limit is )(\d+)(\.)")}


def _restated(key: str, text: str, preferences, since_found: int | None) -> str | None:
    """A reason kept from a posting's text, with today's limit in it; None when the figure it states is within today's
    limit, so the skip is lifted. That figure is the lowest years asked for, or the posting's age today: the age the
    reason gave when it was found plus the days since (`since_found`); with no day it was found, the reason stays. The
    age stays the one it had when found ("The posting was 10 days old when found"), so it is never counted twice. Only
    when the limit changed, so the file doesn't change each day."""
    m = _STATED[key].fullmatch(text) if key in _STATED else None
    limit = getattr(preferences, key) if m else None
    if m is None or float(m[4]) == limit:
        return text
    figure, now = m[2], float(m[2])
    if key == "max_posting_age_days":
        if since_found is None:
            return text
        now += max(since_found, 0)
    if now <= limit:
        return None
    limit_text = f"{limit:g}" if isinstance(limit, float) else str(limit)
    if key == "max_posting_age_days":
        return f"The posting was {figure} days old when found; your limit is {limit_text}."
    return f"{m[1]}{figure}{m[3]}{limit_text}{m[5]}"


def _shorten_reasons(entries: list) -> bool:
    """Write the scan's own reasons as they are written now (see short_reason); whether any changed."""
    changed = False
    for entry in entries:
        if isinstance(entry, dict) and _filtered_by_scan(entry) and isinstance(entry.get("reason"), str):
            short = short_reason(entry["reason"])
            if short != entry["reason"]:
                entry["reason"], changed = short, True
    return changed


def _recheck(entry: CommentedMap, now: Found) -> bool:
    """Bring a pipeline entry's filter result up to date; whether that changed the entry. Nothing else in it changes."""
    if (entry["filter"], entry.get("reason")) == (now.filter, now.reason):
        return False
    last = "reason" if "reason" in entry else "filter"
    entry["filter"] = now.filter
    if now.reason:
        if "reason" in entry:
            entry["reason"] = now.reason
        else:
            entry.insert(list(entry).index("filter") + 1, "reason", now.reason)
    else:
        entry.pop("reason", None)
    _keep_trailing_comments(entry, last)
    return True


def _keep_trailing_comments(entry: CommentedMap, last: str) -> None:
    """After `last` stopped being the entry's last key, move the comments that hung on it to the key that is last now:
    the comment lines before the next entry hang on this one's last key."""
    new_last = list(entry)[-1]
    if new_last != last and last in entry.ca.items:
        moved = entry.ca.items.pop(last)
        kept = entry.ca.items.setdefault(new_last, moved)
        if kept is not moved and kept[2] and moved[2]:  # both keys had a comment
            kept[2].value = kept[2].value.rstrip("\n") + "\n" + moved[2].value.lstrip("\n")


def _filtered_by_scan(entry) -> bool:
    """Whether a pipeline entry's filter result is the scan's own. One the user changed by hand stays: a skip with no
    reason or with their own, and a pass that still has the reason it was skipped for."""
    if not isinstance(entry, dict):
        return False
    reason = entry.get("reason")
    return (entry.get("filter") == "passed" and reason is None
            or entry.get("filter") == "skipped" and isinstance(reason, str) and bool(OWN_REASON.match(reason)))


def _skipped_by_scan(entry) -> bool:
    """Whether a pipeline entry was skipped by the search filters, not by the user."""
    return _filtered_by_scan(entry) and entry.get("filter") == "skipped"


def scan(root: Path, opener: Opener | None = None, wait: Callable[[float], None] | None = None,
         today: date | None = None, reading: Callable[[str], None] | None = None,
         progress: Callable[[str], None] | None = None) -> ScanReport:
    """Read every tracked company's board and add the postings not seen before to the pipeline. A posting found
    earlier and still listed is checked again with the search filters as they are now. Then the tracked job feeds are read
    the same way. `reading` is told what is read next ("the Acme board", "Remotive"), since a scan of large boards can take minutes,
    and `progress` how a long read goes ("still reading, 30 s so far", "1,000 of 3,600 postings checked")."""
    from jobfarming.profile import load_profile

    report = ScanReport()
    preferences = load_profile(root).preferences
    opener = _throttled(opener or fetch.open_board, wait or time.sleep)
    try:
        feeds = load_feeds(root)
    except FeedError as e:
        raise ScanError(str(e)) from e
    companies = load_companies(root, feeds)
    path = pipeline_file(root)
    pipe = _load_pipeline(path)
    entries = pipe.entries
    found_on = (today or date.today()).isoformat()
    keyed = [(_key(e.get("url")), e) for e in entries if isinstance(e, dict)]
    seen = {key for key, _ in keyed}
    earlier = {key: e for key, e in keyed if _filtered_by_scan(e)}
    states = saved_states(root)
    saved = {_key(state["url"]) for state in states if state.get("url")}
    seen |= saved | {_key(link) for link in _seen_links(root)}
    # The same job on a feed and on its company's board is one entry: postings are matched by company and role too.
    saved_names = {same_job(state["company"], state["role"]) for state in states}
    by_name = {same_job(e.get("company"), e.get("role")): e for e in entries if isinstance(e, dict)}
    shortened = _shorten_reasons(entries)
    touched: set[int] = set()  # entries this scan checked with a posting's own text, or added
    added_now: dict[int, int] = {}  # each entry this scan added, by id: its place in report.added
    left_for_saved: set = set()  # roles left out for a saved job's, by company and role: one on a feed and a board counts once

    def checked(posting, company_name: str, found: str, via: str | None, known=None) -> Found:
        """The posting as the pipeline lists it, checked with the search filters as they are now."""
        job = {"company": company_name, "role": posting.role, "description": posting.description, "location": posting.location,
               "posted": posting.posted}
        # in a scan, every hit is skipped: a title without the keywords too
        result, reason = filter_result(_ruling_out(job, preferences, today, known))
        if len(posting.role) > TITLE_CHARACTERS:
            result, reason = "skipped", " ".join(filter(None, [SCAN_REASONS["long_title"], reason]))
        return Found(posting.url, company_name, posting.role, posting.location, found, result, reason, via)

    def take(posting, company_name: str, via: str | None, page: str | None = None) -> bool:
        """Add one posting, or bring the filter result of one found earlier up to date. Whether the pipeline changed."""
        key, same = _key(posting.url), same_job(company_name, posting.role)
        known = earlier.pop(key, None)  # once a scan: a second board listing it has no say
        if key in saved or (key in seen and known is None):
            return False
        named = same if not known else None  # one found earlier is already its entry
        listed = by_name.get(named) if named else None
        if named and named in saved_names:  # a job already saved, posted again under another link or in another place
            left_for_saved.add(named)
            report.saved_roles = len(left_for_saved)
            return False
        if listed is not None and via:
            return False  # a feed's posting already in the pipeline, from a board or another feed
        if listed is not None and listed.get("via") not in (None, "", PUBLIC_LIST):  # found on a feed first: the company's own board has the better link
            earlier.pop(_key(listed.get("url")), None)  # the feed's copy, read later in this scan, has no say
            by_scan = _filtered_by_scan(listed)
            before = dict(listed)
            _adopt_board_link(listed, posting)
            _note_page(listed, page)
            touched.add(id(listed))
            seen.add(key)
            if by_scan:  # checked again with the board's text, which may differ from the feed's
                now = checked(posting, str(listed.get("company") or company_name), str(listed.get("found")), None)
                if only_meta_lines(posting.description):  # as for one found earlier, below
                    now = _still_out_by_text(now, before, preferences, today or date.today())
                if now.filter != listed["filter"]:
                    report.rechecked.append(now)
                _recheck(listed, now)
            return True
        entry = None
        if listed is not None:  # the same role again, under another link or in another place: one entry, the first link
            if not _skipped_by_scan(listed):
                return _also_at(listed, posting.location)
            entry = checked(posting, company_name, found_on, via)
            if entry.filter != "passed":
                return _also_at(listed, posting.location)
            # Skipped where it was first found, it passes here: its own entry, so it is reported, and the role's from now on.
        seen.add(key)
        company_name = str(known.get("company") or company_name) if known else company_name  # another board may list it too
        entry = entry or checked(posting, company_name, str(known.get("found")) if known else found_on, via, known)
        if known:
            if only_meta_lines(posting.description):  # a board that gives no text says nothing against what its text ruled out before
                entry = _still_out_by_text(entry, known, preferences, today or date.today())
            touched.add(id(known))
            was = known["filter"]
            if entry.filter != was:
                report.rechecked.append(entry)
            return _recheck(known, entry) | _note_page(known, page)
        entry = replace(entry, url=untracked(entry.url), careers_page=page)
        report.added.append(entry)
        new = CommentedMap((k, v) for k, v in vars(entry).items() if v is not None)
        entries.append(new)
        if listed is not None or same not in by_name:
            by_name[same] = new
        added_now[id(new)] = len(report.added) - 1
        touched.add(id(new))
        return True

    def _also_at(entry: CommentedMap, location: str | None) -> bool:
        """Add a location to an entry this scan added, when the role is listed again elsewhere. One found earlier stays as it is."""
        at = added_now.get(id(entry))
        places = [p.strip() for p in str(entry.get("location") or "").split(";")]
        if at is None or not location or location.strip() in places:
            return False
        if entry.get("location"):
            entry["location"] = f"{entry['location']}; {location}"
        else:  # it had none: put it where a location goes
            entry.insert(list(entry).index("role") + 1, "location", location)
        report.added[at] = replace(report.added[at], location=entry["location"])
        return True

    # Each job system's boards are read one after another, at its own pace, and different systems (and feeds) at the same
    # time; the postings are taken in the order of the files, so the pipeline reads the same whatever answers first.
    # Each step is (name, the company its postings are from: None for a feed's, the feed's name, its read or a problem).
    steps: list[tuple[str, str | None, str | None, int | str]] = []
    public = _once(lambda: PublicList(root))  # read only if a company needs it
    listed: dict[int, str] = {}  # the reads of a company on the public job list, with its link
    sources: dict[int, str] = {}  # each read's board link (lowercase) or feed name, as _source gives an entry's
    reads: list[tuple[object, Callable[[], object]]] = []
    for name, link, problem in (_company(company) for company in companies):
        if problem:
            steps.append((name or link or "an entry", None, None, problem))
            continue
        found = find_board(link)
        if found or closed_to_tools(link):
            reads.append((found[0].name if found else None, lambda link=link: read_board(link, opener)))
        else:
            listed[len(reads)] = link
            reads.append(((PUBLIC_LIST, len(listed) % 4), lambda link=link: _read_listed(public, link)))  # plain files: four at a time
        steps.append((name, name, None, len(reads) - 1))
        sources[len(reads) - 1] = board_key(link)
    read_feeds = set()
    for entry in feeds:
        fid = feed_id(entry) if isinstance(entry, str) else None
        if fid is not None and fid in read_feeds:
            continue  # listed twice: read once, since a feed allows only a few reads a day
        read_feeds.add(fid)
        if fid is None:
            steps.append((one_line(str(entry)) or "an entry", None, None, f"`{one_line(str(entry))}` in data/feeds.yaml isn't a job "
                          f"feed jobfarming reads. It reads {feed_names()}: fix or delete that line."))
            continue
        reads.append((fid, lambda fid=fid: read_feed(fid, opener)))
        steps.append((FEEDS[fid].name, None, FEEDS[fid].name, len(reads) - 1))
        sources[len(reads) - 1] = FEEDS[fid].name
    stop = threading.Event()
    boards = _read_at_once(reads, stop)
    unsaved, whole, written, took = shortened or pipe.aliased, True, time.monotonic(), 0.0
    listings: list[Listing] = []  # what each board and complete feed read in full lists
    unread: set[str] = set()  # the boards and feeds that failed or were read only in part: their postings may be listed still
    try:
        for name, company, via, step in steps:
            if isinstance(step, str):
                report.failed.append((name, step))
                continue
            if reading:
                reading(via or f"the {name} board")
            board = _answer(boards[step], progress)
            boards[step] = None  # its postings are taken next: then they can go
            if isinstance(board, BoardFailure):
                report.failed.append((name, board.message))
                unread.add(sources[step])
                continue
            report.read += 1
            if board.partial:
                report.partial.append((name, board.partial))
                unread.add(sources[step])
            elif board.postings and (via is None or any(feed.complete for feed in FEEDS.values() if feed.name == via)):
                listings.append(_listing(board, via or sources[step], via))  # an empty answer closes nothing: some systems give one for a board they lost
            whole = False  # a scan stopped while it takes a board's postings doesn't save half of them
            for n, posting in enumerate(board.postings, 1):
                unsaved |= take(posting, company or posting.company, via, listed.get(step))
                if progress and n % PROGRESS_POSTINGS == 0 and n < len(board.postings):
                    progress(f"{n:,} of {len(board.postings):,} postings checked")
            whole = True
            if unsaved and time.monotonic() - written >= max(SECONDS_BETWEEN_WRITES, 4 * took):  # so a scan stopped partway keeps what it found
                started = time.monotonic()
                _write_pipeline(path, pipe)
                unsaved, written = False, time.monotonic()
                took = written - started
        unsaved |= _recheck_the_rest(entries, touched, preferences, saved, saved_names, today, report, unread,
                                     {listing.link for listing in listings})
        report.closed, report.dropped, changed = _close_taken_down(pipe, listings, today or date.today())
        unsaved |= changed
    finally:
        stop.set()
        if unsaved and whole:  # nothing new: untouched
            _write_pipeline(path, pipe)
    return report


SCAN_FIELDS = {f.name for f in fields(Found)} | {"closed"}  # what a scan writes in an entry
assert SCAN_FIELDS == SCAN_KEYS  # pipeline.py writes out only these fields' aliases
CLOSED_KEPT_DAYS = 30  # a posting closed this long ago leaves the pipeline, unless the user wrote on it


@dataclass(frozen=True)
class Listing:
    """What a board or complete feed read in full lists, as closing needs it: the board's link, or the feed's name (`via`),
    its postings' keys, and their roles (with their companies, on a feed)."""
    link: str
    via: str | None
    keys: frozenset
    names: frozenset


def _listing(board: Board, link: str, via: str | None) -> Listing:
    return Listing(link, via, frozenset(_key(p.url) for p in board.postings),
                   frozenset(same_job(p.company, p.role) if via else _role(p.role) for p in board.postings))


def _close_taken_down(pipe: Pipeline, listings: list[Listing], today: date) -> tuple[int, int, bool]:
    """Mark `closed: <day>` on each pipeline entry whose board, or complete feed, was read in full (`listings`) and no
    longer lists it, by its link or by its role; take the mark off one listed again. Then drop the entries closed
    CLOSED_KEPT_DAYS ago or more whose filter result is the scan's own and that carry no comment. Entries from boards and
    feeds not read in full are left as they are. Returns how many were closed now, how many dropped, and whether any changed."""
    boards = {listing.link: listing for listing in listings if listing.via is None}
    feeds = {listing.via: listing for listing in listings if listing.via}
    closed, changed, entries = 0, False, pipe.entries
    for entry in entries:
        if not isinstance(entry, CommentedMap) or not isinstance(entry.get("url"), str):
            continue
        if _on_a_feed(entry):
            board, name = feeds.get(str(entry["via"])), same_job(entry.get("company"), entry.get("role"))
        else:
            board, name = boards.get(_source(entry)), _role(entry.get("role"))
        if board is None:
            continue
        on = _key(entry["url"]) in board.keys or (name is not None and name in board.names)
        if on and "closed" in entry:
            last = list(entry)[-1]
            del entry["closed"]
            _keep_trailing_comments(entry, last)
            changed = True
        elif not on and "closed" not in entry:
            last = list(entry)[-1]
            entry["closed"] = date.fromordinal(today.toordinal())  # a day of its own: one shared is written as an alias (`*id001`)
            _keep_trailing_comments(entry, last)
            closed, changed = closed + 1, True
    old = [i for i, entry in enumerate(entries) if _closed_long_ago(pipe, entry, today)]
    for i in reversed(old):
        del entries[i]
    return closed, len(old), changed or bool(old)


def _role(role) -> str | None:
    return " ".join(role.casefold().split()) if isinstance(role, str) and role.strip() else None


def _closed_long_ago(pipe: Pipeline, entry, today: date) -> bool:
    """Whether a pipeline entry was closed CLOSED_KEPT_DAYS ago or more, and the scan alone wrote it."""
    if not isinstance(entry, CommentedMap) or "closed" not in entry or not _filtered_by_scan(entry):
        return False
    if not set(entry) <= SCAN_FIELDS:  # the user added a field of their own
        return False
    if pipe.commented(entry):
        return False  # the user wrote on it, above it or after it on its line
    day = entry["closed"]
    if not isinstance(day, date):
        try:
            day = date.fromisoformat(str(day))
        except ValueError:
            return False
    return (today - day).days >= CLOSED_KEPT_DAYS


def _note_page(entry: CommentedMap, page: str | None) -> bool:
    """Keep which tracked company an entry's posting came from, when its link can't tell; whether that changed the entry."""
    if not page or entry.get("careers_page") == page:
        return False
    last = list(entry)[-1]
    entry["careers_page"] = page
    _keep_trailing_comments(entry, last)
    return True


def _adopt_board_link(listed: CommentedMap, posting) -> None:
    """Give a pipeline entry found on a feed the link and location of the same posting on its company's board, which are
    better: a feed's location was often too broad."""
    listed["url"] = posting.url
    if posting.location:
        listed["location"] = posting.location
    else:
        listed.pop("location", None)
    last = list(listed)[-1]
    del listed["via"]
    _keep_trailing_comments(listed, last)


def same_job(company, role) -> tuple[str, str] | None:
    """A posting by company and role, written either way: `Globex Inc.` and `Globex` are one company."""
    key = company_key(company) if isinstance(company, str) else ""
    if not key or not isinstance(role, str) or not role.strip():
        return None
    return key, " ".join(role.casefold().split())


COMPANIES_HEADER = """\
# Companies whose job boards `jobfarming scan` reads. Add one with `jobfarming add-company <board link>`.
# Each is a name and its job board's link, one company per line; to stop tracking one, delete its line."""


@dataclass(frozen=True)
class Tracked:
    name: str
    link: str
    postings: int | None  # how many the board lists now; None when it was already tracked (not read again)
    listed_on: str | None = None  # the job system it uses, when its jobs are read from the public job list
    read_first: int | None = None  # how many of its postings a scan reads, when its job system allows only few


def add_company(root: Path, link: str, name: str | None = None, opener: Opener | None = None,
                wait: Callable[[float], None] | None = None) -> Tracked | BoardFailure:
    """Track a company's board: read it first, and save it to data/companies.yaml only if its jobs can be read."""
    path = companies_file(root)
    companies, text = _read_companies(path)
    found, listed = find_board(link), None
    public = _once(lambda: PublicList(root))
    if found is None and web_address(link) and not closed_to_tools(link):
        listed = _on_the_list(public, link)
        if isinstance(listed, BoardFailure):
            return listed
        link = listed.board
    for company in companies or []:
        if isinstance(company, dict) and _same_board(company.get("board"), link):
            return Tracked(str(company.get("name")), str(company.get("board")), None)
    if listed:
        board = public().read(listed)
    else:
        board = read_board(link, _throttled(opener or fetch.open_board, wait or time.sleep), whole=False)
    if isinstance(board, BoardFailure):
        return board
    if found and not board.count and found[0].empty_is_unknown:
        system = found[0].name
        return BoardFailure(f"{system} lists no jobs for `{board.name}`, and answers the same for a company it doesn't have. Check the "
                            "name in the link; if it is right, track the company once it has a job open.")
    name = one_line(name) or (listed.name if listed else "")
    if not name:
        named = next((p.company for p in board.postings if p.company), None)
        slug = board.name
        name = named or (slug[:1].upper() + slug[1:] if slug.islower() else slug)
    companies = companies or _new_list(text)
    companies.append(_entry(name, board.link))
    write_yaml(path, companies)
    return Tracked(name, board.link, board.count, LISTED_SYSTEMS[listed.system] if listed else None,
                   found[0].newest_only if found else None)


def _new_list(text: str) -> CommentedSeq:
    """A companies list to start again, for no file, an empty one, or one whose last company was deleted: its comments are kept."""
    companies = CommentedSeq()
    kept = [line.strip()[1:].strip() for line in text.splitlines() if line.strip().startswith("#")]
    companies.yaml_set_start_comment("\n".join(kept) if kept else COMPANIES_HEADER.replace("# ", ""))
    return companies


def _entry(name: str, link: str) -> CommentedMap:
    entry = CommentedMap([("name", name), ("board", link)])
    entry.fa.set_flow_style()  # one line per company, so deleting a line stops tracking it
    return entry


def _has_anchor_or_alias(text: str) -> bool:
    """Whether YAML text uses an anchor (`&a`) or alias (`*a`), as ruamel reads it: words like them in a comment don't count."""
    try:
        return any(isinstance(event, AliasEvent) or getattr(event, "anchor", None) for event in YAML().parse(text))
    except YAMLError:
        return False  # the load says what is wrong


def remove_company(root: Path, which: str) -> Tracked:
    """Stop tracking a company, named by its name (any case or spelling) or its board link: its entry's lines leave
    data/companies.yaml, and every other line, comments too, stays as written. Raises ScanError, with what to do, when no
    company or several match, or the file can't be changed safely."""
    if not one_line(which).strip():
        raise ScanError("Name the company or paste its board link, like `jobfarming remove-company Acme`. The tracked "
                        "companies are in data/companies.yaml.")
    path = companies_file(root)
    companies, _ = _read_companies(path)
    raw = _read_text(path, newline="")
    cant = "data/companies.yaml isn't one company a line or block, so its lines can't be told apart: delete that company's lines by hand."
    if _has_anchor_or_alias(raw.replace("\r\n", "\n")):  # `- *a` repeats an entry written elsewhere: its lines aren't its own
        raise ScanError(cant)
    which = one_line(which)
    key = company_key(which)
    entries = [c for c in companies or []]
    by_link = [i for i, c in enumerate(entries) if isinstance(c, dict) and _same_board(c.get("board"), which)]
    by_name = [i for i, c in enumerate(entries) if key and isinstance(c, dict) and isinstance(c.get("name"), str)
               and company_key(c["name"]) == key]
    matches = by_link or by_name
    if not matches:
        names = [str(c.get("name")) for c in entries if isinstance(c, dict)]
        closest = sorted(names, key=lambda n: (which.casefold() not in n.casefold(), -difflib.SequenceMatcher(None, which.casefold(), n.casefold()).ratio()))[:5]
        raise ScanError(f"No tracked company is called {which} or has that board: the closest names tracked are "
                        f"{', '.join(closest) or 'none'}. Nothing was changed.")
    if len(matches) > 1:
        count = {2: "Two", 3: "Three"}.get(len(matches), str(len(matches)))
        raise ScanError(f"{count} tracked companies are called {which}: give the board link instead, like "
                        f"`jobfarming remove-company {entries[matches[0]].get('board')}`. Nothing was changed.")
    i = matches[0]
    try:
        groups, tail = split_entries(raw)
    except NotPlain as e:
        raise ScanError(cant) from e
    if len(groups) != len(entries):
        raise ScanError(cant)
    text = "".join(line for n, (above, own) in enumerate(groups) for line in above + ([] if n == i else own)) + "".join(tail)
    try:  # the file read again, without that entry, must be the same list without it (an empty file reads as none)
        same = (YAML(typ="safe").load(text.replace("\r\n", "\n")) or []) == [
            c for n, c in enumerate(YAML(typ="safe").load(raw.replace("\r\n", "\n"))) if n != i]
    except YAMLError as e:  # a tag such as `!foo`, which the round trip reads but the check can't
        raise ScanError(cant) from e
    if not same:
        raise ScanError(cant)
    write_atomic(path, text.encode("utf-8"))  # refuses a read-only file
    return Tracked(str(entries[i].get("name")), str(entries[i].get("board")), None)


def track_companies(root: Path, wanted: list[tuple[str, str]]) -> tuple[list[str], list[tuple[str, str]], list[str]]:
    """Track companies whose boards are known to work, without reading them: each (name, board link). Returns the names tracked, (name, why not) for each whose board already was under
    another name or is another wanted company's, and the names already tracked as they are, as by an earlier import."""
    path = companies_file(root)
    companies, text = _read_companies(path)
    known = [(str(c.get("name")), board_key(c["board"]), False) for c in companies or []
             if isinstance(c, dict) and isinstance(c.get("board"), str)]
    companies = companies or _new_list(text)
    tracked, left, already = [], [], []
    for name, link in wanted:
        found = find_board(link)
        board = found[1].link if found else link
        key = board_key(board)
        same = next(((n, new) for n, saved, new in known if saved == key), None)
        if same:
            if not same[1] and same[0] == name:
                already.append(name)
            else:
                left.append((name, f"the same board as {same[0]}" if same[1] else f"already tracked as {same[0]}"))
            continue
        companies.append(_entry(name, board))
        known.append((name, key, True))
        tracked.append(name)
    if tracked:
        write_yaml(path, companies)
    return tracked, left, already


def tracked_boards(root: Path) -> set[str]:
    """The boards tracked now, each by its `board_key`."""
    return {board_key(c["board"]) for c in _read_companies(companies_file(root))[0] or []
            if isinstance(c, dict) and isinstance(c.get("board"), str)}


def untracked(link: str) -> str:
    """A link without its tracking parameters (`utm_source`, `gh_src`, `ref=linkedin`), the rest as written: posting_key
    leaves them out already, so the link names the same posting."""
    try:
        parts = urlsplit(link)
    except ValueError:
        return link
    if not parts.query:
        return link
    kept = [piece for piece in parts.query.split("&") if piece and tells_jobs_apart(*unquote_plus(piece).partition("=")[::2])]
    return parts._replace(query="&".join(kept)).geturl()


def alert_link(link: str) -> str:
    """A LinkedIn or Indeed link from a job alert, cut to the posting it names (`linkedin.com/jobs/view/<id>`, Indeed's
    `viewjob?jk=<id>`): an alert's links carry one-time sign-in tokens that must never be saved. Any other link as given."""
    try:
        parts = urlsplit(link)
    except ValueError:
        return link
    host = (parts.hostname or "").lower()
    if host == "linkedin.com" or host.endswith(".linkedin.com"):
        job = re.search(r"/jobs/view/(?:[^/?#]*-)?(\d+)", parts.path)
        return f"https://www.linkedin.com/jobs/view/{job[1]}" if job else link
    if re.fullmatch(r"(?:[a-z]{2}\.|www\.)?indeed\.[a-z.]+", host):
        jk = next((value for key, _, value in (piece.partition("=") for piece in parts.query.split("&")) if key == "jk"), "")
        return f"https://{host}/viewjob?jk={jk}" if re.fullmatch(r"[A-Za-z0-9]+", jk) else link
    return link


def add_to_pipeline(root: Path, postings: list[Found], as_scan: bool = False) -> list[Found]:
    """Add postings found elsewhere to the pipeline, leaving out those already in it or saved as jobs. `as_scan` also
    leaves out, as a scan does, a posting with a saved job's company and role and one in data/seen.txt. Returns those added."""
    path = pipeline_file(root)
    pipe = _load_pipeline(path)
    entries = pipe.entries
    seen = {posting_key(e.get("url")) for e in entries if isinstance(e, dict)} | {posting_key(link) for link in saved_links(root)}
    saved_names = set()
    if as_scan:
        seen |= {posting_key(link) for link in _seen_links(root)}
        saved_names = {same_job(state["company"], state["role"]) for state in saved_states(root)}
    added = []
    for posting in postings:
        key = posting_key(posting.url)
        if not key or key in seen or same_job(posting.company, posting.role) in saved_names:
            continue
        seen.add(key)
        posting = replace(posting, url=untracked(posting.url))
        entries.append(CommentedMap((k, v) for k, v in vars(posting).items() if v is not None))
        added.append(posting)
    if added:
        _write_pipeline(path, pipe)
    return added


def not_in_pipeline(root: Path, postings: list[Found], asked: frozenset[str] = frozenset()) -> list[Found]:
    """The postings that are new to the user: neither the link nor the company and role is in the pipeline, saved as a job, or
    (the link) in data/seen.txt. A role a scan skipped only by the filters the user now `asked` past doesn't count: the same
    role elsewhere, under its own link, is one the user hasn't been shown."""
    entries = [e for e in _load_pipeline(pipeline_file(root)).entries if isinstance(e, dict)]
    links = {posting_key(link) for link in [*(e.get("url") for e in entries), *saved_links(root), *_seen_links(root)]}
    roles = {same_job(e.get("company"), e.get("role")) for e in entries if not _skipped_only_by(e, asked)} | {same_job(s["company"], s["role"]) for s in saved_states(root)}
    return [p for p in postings if posting_key(p.url) not in links and (same_job(p.company, p.role) or p.url) not in roles]


def _skipped_only_by(entry, filters: frozenset[str]) -> bool:
    """Whether a scan skipped an open entry only by these search filters, such as `title_keywords`, and by no other."""
    return (isinstance(entry, CommentedMap) and "closed" not in entry and _skipped_by_scan(entry)
            and bool(why := {key for key, _ in reasons_in(entry["reason"]) or []}) and why <= filters)


def bring_back(root: Path, wanted: list[Found], most: int, asked: frozenset[str]) -> tuple[list[Found], int]:
    """Let through the entries a scan skipped only for their title, or their place, when the user now `asked` for that title or
    country: those with the link of one `wanted` (which pass every other filter), the first `most` of them. Each is marked
    `asked_for`, or `asked_in` the country, so that filter no longer rules it out, and every other still can. Returns them, and how many more there are."""
    path = pipeline_file(root)
    pipe = _load_pipeline(path)
    order = {posting_key(p.url): n for n, p in reversed(list(enumerate(wanted)))}
    saved = {posting_key(link) for link in saved_links(root)}
    saved_roles = {same_job(state["company"], state["role"]) for state in saved_states(root)}
    fits = [(order[key], entry) for entry in pipe.entries if _skipped_only_by(entry, asked) and (key := posting_key(entry.get("url"))) in order
            and key not in saved and same_job(entry.get("company"), entry.get("role")) not in saved_roles]
    fits.sort(key=lambda fit: fit[0])
    back = []
    for n, entry in fits[:most]:
        _recheck(entry, replace(wanted[n], filter="passed", reason=None))
        last = list(entry)[-1]
        if "title_keywords" in asked:
            entry["asked_for"] = True
        if wanted[n].asked_in:
            entry["asked_in"] = wanted[n].asked_in
        _keep_trailing_comments(entry, last)
        back.append(Found(str(entry["url"]), one_line(entry.get("company")), one_line(entry.get("role")), one_line(entry.get("location")) or None,
                          str(entry.get("found")), "passed", via=entry.get("via")))
    if back:
        _write_pipeline(path, pipe)
    return back, len(fits) - len(back)


def matches(root: Path, preferences, today: date) -> list[Found]:
    """The postings waiting in the pipeline for the user to pick from: open, not saved as a job, and let through by the search
    filters as they are now (or by the user's own hand). Those found last come first, and each role once."""
    seen = {posting_key(link) for link in saved_links(root)}
    roles = {same_job(state["company"], state["role"]) for state in saved_states(root)}
    waiting = []
    for entry in _load_pipeline(pipeline_file(root)).entries:
        if not isinstance(entry, dict) or entry.get("filter") != "passed" or "closed" in entry:
            continue
        url, company, role = (one_line(entry.get(key)) for key in ("url", "company", "role"))
        location = one_line(entry.get("location")) or None
        if not url or not role or posting_key(url) in seen:
            continue
        if _filtered_by_scan(entry):  # one the user passed by hand stays, whatever the filters say
            job = {"company": company, "role": role, "description": "", "location": location}
            if _ruling_out(job, preferences, today, entry):  # how long ago it was found is left to a scan, which knows if it is still listed
                continue
        waiting.append(Found(url, company, role, location, str(entry.get("found")), "passed", via=entry.get("via")))
    first = {}
    for found in sorted(waiting, key=lambda f: f.found, reverse=True):
        if (name := same_job(found.company, found.role)) not in roles:
            first.setdefault(name or found.url, found)
    return list(first.values())


def pipeline_names(root: Path) -> dict[object, tuple[str, str, bool]]:
    """The company and role the pipeline gives each posting, by its key, and whether the user passed it by hand."""
    return {posting_key(e["url"]): (one_line(e.get("company")), one_line(e.get("role")),
                                    e.get("filter") == "passed" and not _filtered_by_scan(e))
            for e in _load_pipeline(pipeline_file(root)).entries if isinstance(e, dict) and isinstance(e.get("url"), str)}


def rule_out(root: Path, skipped: dict[str, str], closed: list[str], today: date) -> None:
    """Mark the pipeline's entries for these links, read one by one, as a scan would: skipped with the filters' reason, or
    closed. A filter result the user set by hand stays."""
    path = pipeline_file(root)
    pipe = _load_pipeline(path)
    reasons, gone, changed = {posting_key(url): reason for url, reason in skipped.items()}, {posting_key(url) for url in closed}, False
    for entry in pipe.entries:
        if not isinstance(entry, CommentedMap):
            continue
        key = posting_key(entry.get("url"))
        if key in reasons and _filtered_by_scan(entry):
            changed |= _recheck(entry, Found(entry["url"], "", "", None, "", "skipped", reasons[key]))
        elif key in gone and "closed" not in entry:
            last = list(entry)[-1]
            entry["closed"] = date.fromordinal(today.toordinal())  # a day of its own, as in _close_taken_down
            _keep_trailing_comments(entry, last)
            changed = True
    if changed:
        _write_pipeline(path, pipe)


def _same_board(saved, link: str) -> bool:
    """Whether a saved board link names the same board as another."""
    return isinstance(saved, str) and board_key(saved) == board_key(link)
