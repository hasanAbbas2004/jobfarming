"""Job fetcher: read one job posting, or a company's whole board, through its job system's public API.

It never guesses a description: anything it can't read for certain comes back as NotSupported or Unreadable, and the skill
falls back to Claude's own web fetch, then to asking the user to paste the text. What differs between the job systems is in
`job_systems`; this module sends the requests and says what the answers mean.
"""

import http.client
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime

from jobfarming.job_systems import (
    SYSTEMS,
    BoardAt,
    Closed,
    Gone,
    NotOnBoard,
    Posting,
    Unreadable,
    find_board,
    find_posting,
    one_line,
    posting_link,
    system_names,
    web_address,
    with_meta,
)

__all__ = ["Closed", "Posting", "Unreadable", "one_line", "posting_link", "web_address"]  # used through this module too

Opener = Callable[[str], tuple[int, bytes]]
"""Sends one GET request and returns (HTTP status, body). Raises OSError when the job system can't be reached."""

USER_AGENT = "jobfarming (job description fetcher)"
TIMEOUT_SECONDS = 20  # Ashby's board API is slow; the others answer well within this
MAX_BYTES = 10_000_000  # a large Ashby board is a few MB
BOARD_TIMEOUT_SECONDS = 180  # a whole board with its descriptions: Palantir's Lever board is 6 MB and takes about a minute
BOARD_MAX_BYTES = 100_000_000  # OpenAI's Ashby board is over 10 MB


class TooLarge(OSError):
    """The job system's answer is larger than jobfarming reads at once."""


class _NoRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None  # a redirect comes back as its own 3xx status, never followed


def _urlopen(url: str, max_bytes: int = MAX_BYTES, timeout: float = TIMEOUT_SECONDS) -> tuple[int, bytes]:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    try:
        with urllib.request.build_opener(_NoRedirects).open(request, timeout=timeout) as answer:
            body = answer.read(max_bytes + 1)
            if len(body) > max_bytes:
                raise TooLarge(f"its answer is larger than {max_bytes // 1_000_000} MB")
            return answer.status, body
    except urllib.error.HTTPError as e:
        return e.code, b""
    except urllib.error.URLError as e:
        if isinstance(e.reason, TimeoutError):  # urllib wraps a timeout while connecting: raise it as one, like a read timeout
            raise e.reason from e
        raise


@dataclass(frozen=True)
class Fetched:
    title: str
    company: str | None  # not every job system names it
    text: str
    source: str  # the job system's name
    listed: bool = True  # False: served, but marked as off the company's board


@dataclass(frozen=True)
class Open:
    """The job system still lists the posting."""


@dataclass(frozen=True)
class NotSupported:
    """Not a posting link of a job system the fetcher knows. Fall back to the web page."""

    reason: str


READ_PAGE = "Read the web page instead."
CHECK_BY_HAND = "Open the link to check by hand."


def fetch_job(url: str, opener: Opener | None = None, now: datetime | None = None) -> Fetched | Closed | NotSupported | Unreadable:
    """Read one posting: one request to its job system's public API, through `opener` (tests pass saved responses)."""
    found = _fetch(url, opener, now)
    if isinstance(found, NotOnBoard):  # unlisted postings can still be open by their link: only the page can tell
        return Unreadable(f"{found.reason} An unlisted posting can still be open by its link. {READ_PAGE}")
    if isinstance(found, NotSupported):
        return NotSupported(f"{found.reason} {READ_PAGE}")
    if isinstance(found, Unreadable):
        return Unreadable(f"{found.reason} {READ_PAGE}")
    if isinstance(found, Gone):
        return Closed(f"{found.reason} Check the link; if the posting is still open, paste its text instead.")
    return found


def check_open(url: str, opener: Opener | None = None, now: datetime | None = None,
               was_listed: bool = False) -> Open | Closed | NotSupported | Unreadable:
    """Whether a saved job is still open, by career-ops' rules: taken down or past its deadline is closed, and so is a job
    its Ashby board no longer lists, if an earlier answer (`was_listed`) found it listed. Never seen listed, it may be
    unlisted but open by its link, or the link may be wrong: no verdict, as is anything else the job system can't answer
    for certain. A job the system still serves is open, even with no description."""
    found = _fetch(url, opener, now)
    if isinstance(found, NotOnBoard) or isinstance(found, Fetched) and not found.listed:
        if was_listed:
            return Closed("The company's Ashby board no longer lists this job.")
        return Unreadable("The company's Ashby board doesn't list this job: it may be unlisted but still open by its link, "
                          f"or the link is wrong. {CHECK_BY_HAND}")
    if isinstance(found, NotSupported):
        return NotSupported(f"jobfarming can check only {system_names()} links. {CHECK_BY_HAND}")
    if isinstance(found, (Fetched, _Blank)):
        return Open()
    if isinstance(found, Unreadable):
        return Unreadable(f"{found.reason} {CHECK_BY_HAND}")
    return Closed(found.reason)


class _Blank(Unreadable):
    """A posting the job system serves with no title or description: nothing to save, but still open."""


def _fetch(url: str, opener: Opener | None, now: datetime | None) -> Fetched | Closed | NotSupported | Unreadable:
    """fetch_job without its advice: each reason states only what happened."""
    found = find_posting(url)
    if found is None:
        return NotSupported(f"jobfarming reads only {system_names()} posting links.")
    system, at = found
    name = system.name
    try:
        status, body = (opener or _urlopen)(at.api_url)
    except (OSError, http.client.HTTPException) as e:  # HTTPException: a cut-off or garbled answer
        return Unreadable(f"Couldn't reach {name} ({e or type(e).__name__}). If the internet connection is down, connect and run this again; otherwise:")
    if status != 200:
        return system.refused(status, body) or Unreadable(f"{name} answered HTTP {status} instead of the posting.")
    try:
        read = system.read(system.parse(body), at.job_id, now or datetime.now(UTC))
    except (ValueError, KeyError, TypeError, AttributeError):
        return Unreadable(f"{name}'s answer isn't a job posting jobfarming can read.")
    if isinstance(read, (Closed, Unreadable)):
        return read
    title, company = read.title, read.company
    if not isinstance(title, str) or not title.strip() or not read.text.strip():
        return _Blank(f"{name} gave this posting no title or description.")
    company = company.strip() if isinstance(company, str) and company.strip() else None
    return Fetched(title.strip(), company, with_meta(read.text, read.meta), name, listed=read.listed)


# Boards: every posting a company lists on one job system, for the discovery scan.

@dataclass(frozen=True)
class Board:
    """A board that was read: its link as saved, and its postings."""
    link: str
    postings: list[Posting]
    name: str = ""  # what the job system calls the company


@dataclass(frozen=True)
class BoardFailure:
    """A board that couldn't be read: what happened and how to fix it."""
    message: str


def open_board(url: str) -> tuple[int, bytes]:
    """Send one board request: a whole board may be larger and slower than one posting."""
    return _urlopen(url, max_bytes=BOARD_MAX_BYTES, timeout=BOARD_TIMEOUT_SECONDS)


def read_board(link: str, opener: Opener | None = None, now: datetime | None = None) -> Board | BoardFailure:
    """Every posting on a company's job board, read in one request, or why it can't be read."""
    found = find_board(link)
    if found is None:
        *examples, last = [system.example for system in SYSTEMS]
        return BoardFailure(f"`{link}` isn't a {system_names('or')} job board. Give the link of the company's list of jobs, like "
                            f"{', '.join(examples)} or {last}.")
    system, at = found
    name = system.name
    if not at.name:
        host = at.link.split("/")[2]
        return BoardFailure(f"The link has no company after {host}/: give the link of the company's own list of jobs, like "
                            f"https://{host}/acme.")
    try:
        status, body = (opener or open_board)(at.api_url)
    except (OSError, http.client.HTTPException) as e:
        if isinstance(e, TimeoutError):
            return BoardFailure(f"{name} took too long to answer ({e}). Its board may be very large, or {name} is slow right now: "
                                "run this again later.")
        if isinstance(e, TooLarge):
            return BoardFailure(f"{name}'s answer for this board is larger than jobfarming reads at once ({e}). Add its jobs one at a "
                                "time with add-job instead.")
        return BoardFailure(f"Couldn't reach {name} ({e or type(e).__name__}). Check the internet connection, then run this again.")
    if status == 404:
        return BoardFailure(f"{name} has no {system.board_word} called `{at.name}` (HTTP 404). Open the company's careers page, follow it "
                            "to its list of jobs, and use that link.")
    if status != 200:
        return BoardFailure(f"{name} answered HTTP {status} instead of the board. Run this again later.")
    try:
        items = system.items(system.parse(body))
        if not isinstance(items, list):
            raise TypeError("not a list of postings")
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError):  # RecursionError: nested too deep
        return BoardFailure(f"{name}'s answer isn't a job board jobfarming can read. Open the link in a browser: if it lists jobs, "
                            "the board's format has changed.")
    return Board(at.link, _postings(system, at, items, now or datetime.now(UTC)), at.name)


def _postings(system, at: BoardAt, items: list, now: datetime) -> list[Posting]:
    postings = []
    for item in items:
        try:
            posting = system.listed(at, item, now)
        except (ValueError, KeyError, TypeError, AttributeError):  # one broken posting doesn't hide the rest of the board
            continue
        if posting:
            postings.append(posting)
    return postings
