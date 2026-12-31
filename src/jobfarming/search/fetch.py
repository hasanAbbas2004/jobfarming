"""Job fetcher: read one job posting, or a company's whole board, through its job system's public API.

It never guesses a description: anything it can't read for certain comes back as NotSupported or Unreadable, and the skill
falls back to Claude's own web fetch, then to asking the user to paste the text. What differs between the job systems is in
`job_systems`; this module sends the requests and says what the answers mean.
"""

import http.client
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from jobfarming.basics import one_line
from jobfarming.search.job_systems import (
    BoardAt,
    Closed,
    Gone,
    JobSystem,
    NoText,
    NotOnBoard,
    Posting,
    Unreadable,
    closed_to_tools,
    find_board,
    find_posting,
    system_names,
    web_address,
    with_meta,
)

Opener = Callable[..., tuple[int, bytes]]
"""Called with an address, sends one GET request and returns (HTTP status, body); called with an address and a body, POSTs that
JSON body (how a Workday board is read). Raises OSError when the job system can't be reached."""

USER_AGENT = "jobfarming (job description fetcher)"
TIMEOUT_SECONDS = 20  # Ashby's board API is slow; the others answer well within this
MAX_BYTES = 10_000_000  # a large Ashby board is a few MB
BOARD_TIMEOUT_SECONDS = 60  # with no byte of a whole board for this long, it stalled: Palantir's 6 MB Lever board streams for 90 s
BOARD_MAX_BYTES = 100_000_000  # OpenAI's Ashby board is over 10 MB


class TooLarge(OSError):
    """The job system's answer is larger than jobfarming reads at once."""


class _NoRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None  # a redirect comes back as its own 3xx status, never followed


def _urlopen(url: str, data: bytes | None = None, *, max_bytes: int = MAX_BYTES, timeout: float = TIMEOUT_SECONDS) -> tuple[int, bytes]:
    headers = {"User-Agent": USER_AGENT, "Accept": "application/json"} | ({"Content-Type": "application/json"} if data else {})
    request = urllib.request.Request(url, data=data, headers=headers)
    try:
        with urllib.request.build_opener(_NoRedirects).open(request, timeout=timeout) as answer:
            body = answer.read(max_bytes + 1)
            if len(body) > max_bytes:
                raise TooLarge(f"its answer is larger than {max_bytes // 1_000_000} MB")
            return answer.status, body
    except urllib.error.HTTPError as e:
        try:
            return e.code, e.read(100_000)  # an error is short; Workday's says why a posting is gone
        except (OSError, http.client.HTTPException):
            return e.code, b""
    except UnicodeError as e:  # a part of the host name is too long, or empty
        raise OSError("the address isn't valid") from e
    except urllib.error.URLError as e:
        if isinstance(e.reason, TimeoutError):  # urllib wraps a timeout while connecting: raise it as one, like a read timeout
            raise e.reason from e
        raise


SECONDS_WHEN_BUSY = (10.0, 30.0)  # before asking again, when a job system says it is asked too often (HTTP 429)


def patient(opener: Opener, wait: Callable[[float], None]) -> Opener:
    """The same opener, asking again after a pause when a job system is busy (Workday is, for a moment, after each request),
    and once more at once when an answer stalls: in a scan of a hundred boards a few stop sending partway, then answer."""
    def asking(url: str, *data: bytes) -> tuple[int, bytes]:
        try:
            answer = opener(url, *data)
        except TimeoutError:
            answer = opener(url, *data)
        for seconds in SECONDS_WHEN_BUSY:
            if answer[0] != 429:
                break
            wait(seconds)
            answer = opener(url, *data)
        return answer

    return asking


def _open_posting(url: str) -> tuple[int, bytes]:
    return patient(_urlopen, time.sleep)(url)


@dataclass(frozen=True)
class Fetched:
    title: str
    company: str | None  # not every job system names it
    text: str
    source: str  # the job system's name
    listed: bool = True  # False: served, but marked as off the company's board
    moved_to: str | None = None  # the address its page was read at, when the link redirected there
    note: str | None = None  # what the user should check


@dataclass(frozen=True)
class Open:
    """The job system still lists the posting."""


@dataclass(frozen=True)
class NotSupported:
    """Not a posting link of a job system the fetcher knows. Fall back to the web page."""

    reason: str


@dataclass(frozen=True)
class PageText(NotSupported):
    """A posting's page that doesn't say which part is the posting: all its words, for Claude to take the description from."""

    text: str = ""


READ_PAGE = "Read the web page instead."
CHECK_BY_HAND = "Open the link to check by hand."


def fetch_job(url: str, opener: Opener | None = None, now: datetime | None = None) -> Fetched | Closed | NotSupported | Unreadable:
    """Read one posting: one request to its job system's public API, through `opener` (tests pass saved responses), or to
    the API of the job feed it is on (see feeds.fetch_posting)."""
    if closed := closed_to_tools(url):
        return NotSupported(f"{closed}: open the page yourself and paste the posting's text.")
    at = find_posting(url)
    if at and at[1].problem and opener is None:  # a short link, which names no company: the one it leads to does
        from jobfarming.search import page
        full = page.leads_to(url)
        there = find_posting(full) if full else None
        if there and there[1].key == at[1].key and not there[1].problem:
            url = full
    if at is None:
        from jobfarming.search.feeds import fetch_posting  # feeds builds on this module
        on_feed = fetch_posting(url, opener or _open_posting)
        if on_feed is not None:
            return on_feed
        if opener is None:
            return _read_page(url)
    found = _fetch(url, opener, now)
    if isinstance(found, NotOnBoard):  # unlisted postings can still be open by their link: only the page can tell
        return Unreadable(f"{found.reason} An unlisted posting can still be open by its link. {READ_PAGE}")
    if isinstance(found, (NotSupported, Unreadable)):
        return type(found)(f"{found.reason} {READ_PAGE}")
    if isinstance(found, Gone):
        return Closed(f"{found.reason} Check the link; if the posting is still open, paste its text instead.")
    return found


def _read_page(url: str) -> Fetched | NotSupported:
    """A posting on a site jobfarming has no reader for, from its own page."""
    from jobfarming.search import page  # only for such a link
    if not web_address(url):
        return NotSupported("This isn't a web address, like https://careers.globex.com/job/42. Check the link, or paste the posting's text.")
    opened = page.open_page(url)
    if opened is None:
        return NotSupported("The page at this link couldn't be opened: the link may be mistyped, the job gone, or the site down or refusing tools. "
                            "Check the link; if it is right, read the web page instead.")
    shown, at = opened
    moved_to = at if at != url else None
    if posting := page.posting_on(shown):
        title, company, text, meta = posting
        until, note = meta.get("Closing date"), None
        if until and until < (datetime.now(UTC) - timedelta(hours=12)).date().isoformat():  # some sites never update it: not proof
            note = f"The page gives {until} as its closing date, which has passed: check that it is still open."
        # not `listed`: a page can stay up after its job is filled
        return Fetched(one_line(title), one_line(company) or None, with_meta(text, meta), "The job's page", listed=False, moved_to=moved_to, note=note)
    text = page.plain_text(shown)
    if not text:
        return NotSupported(f"The job's page gave jobfarming no text: it may be drawn by scripts, or the job gone. {READ_PAGE}")
    where = f" The link led to {at}: check that it is the same job, still open." if moved_to else ""
    return PageText(f"The job's page doesn't mark which part of it is the posting.{where}", text)


def can_read(url: str) -> bool:
    """Whether fetch_job has a way to read a posting by this link, without asking: on a job system it reads, or on a feed
    that gives one posting. Any other link's page has to be opened."""
    if find_posting(url):
        return True
    from jobfarming.search.feeds import gives_postings  # feeds builds on this module
    return gives_postings(url)


def check_open(url: str, opener: Opener | None = None, now: datetime | None = None,
               was_listed: bool = False) -> Open | Closed | NotSupported | Unreadable:
    """Whether a saved job is still open: taken down or past its deadline is closed, and so is a job
    its Ashby board no longer lists, if an earlier answer (`was_listed`) found it listed. Never seen listed, it may be
    unlisted but open by its link, or the link may be wrong: no verdict, as is anything else the job system can't answer
    for certain. A job the system still serves is open, even with no description. A posting on a job feed is checked as
    `feeds.check_posting` says."""
    if closed := closed_to_tools(url):
        return NotSupported(f"{closed}. {CHECK_BY_HAND}")
    if find_posting(url) is None:
        from jobfarming.search.feeds import check_posting, feed_names  # feeds builds on this module
        on_feed = check_posting(url, opener or _open_posting)
        if on_feed is not None:
            return on_feed
        return NotSupported(f"This link isn't on a job system or job feed jobfarming reads: it reads {system_names()} posting links, "
                            f"and postings on the job feeds {feed_names()}. {CHECK_BY_HAND}")
    found = _fetch(url, opener, now)
    if isinstance(found, NotOnBoard) or isinstance(found, Fetched) and not found.listed:
        if was_listed:
            return Closed("The company's Ashby board no longer lists this job.")
        return Unreadable("The company's Ashby board doesn't list this job: it may be unlisted but still open by its link, "
                          f"or the link is wrong. {CHECK_BY_HAND}")
    if isinstance(found, (Fetched, _Blank)):
        return Open()
    if isinstance(found, (NotSupported, Unreadable)):
        return type(found)(f"{found.reason} {CHECK_BY_HAND}")
    return Closed(found.reason)


class _Blank(Unreadable):
    """A posting the job system serves with no title or description: nothing to save, but still open."""


def _fetch(url: str, opener: Opener | None, now: datetime | None) -> Fetched | Closed | NotSupported | Unreadable:
    """fetch_job without its advice: each reason states only what happened."""
    found = find_posting(url)
    if found is None:
        return NotSupported(f"jobfarming reads only {system_names()} posting links.")
    system, at = found
    name, opener = system.name, opener or _open_posting
    if at.problem:
        return Unreadable(at.problem)
    url, before = at.api_url, None
    for page in range(1, system.max_pages + 1):  # one request, except for a posting further down a long Teamtailor feed
        try:
            status, body = opener(url)
        except (OSError, http.client.HTTPException) as e:  # HTTPException: a cut-off or garbled answer
            return Unreadable(f"Couldn't reach {name} ({e or type(e).__name__}). If the internet connection is down, connect and run this again; otherwise:")
        if status != 200:
            return system.refused(status, body) or Unreadable(f"{name} answered HTTP {status} instead of the posting.")
        try:
            data = system.parse(body)
            read = system.read(data, at.job_id, now or datetime.now(UTC))
            url = system.next_posting_page(at, data, page) if isinstance(read, NotOnBoard) and data != before else None
        except (ValueError, KeyError, TypeError, AttributeError):
            return Unreadable(f"{name}'s answer isn't a job posting jobfarming can read.")
        if url is None:
            break
        before = data
    if isinstance(read, NoText):
        return _Blank(read.reason)
    if isinstance(read, NotOnBoard) and at.page_url:
        if _page_gone(at.page_url, opener):
            return Gone(f"{name} no longer lists this posting, and its page is gone: it was taken down, or the link is wrong.")
        return Unreadable(f"{read.reason} Its page may still be open.")
    if isinstance(read, (Closed, Unreadable)):
        return read
    title, company = read.title, read.company
    if not isinstance(title, str) or not title.strip() or not read.text.strip():
        return _Blank(f"{name} gave this posting no title or description.")
    return Fetched(one_line(title), one_line(company) or None, with_meta(read.text, read.meta), name, listed=read.listed)


def _page_gone(url: str, opener: Opener) -> bool:
    try:
        return opener(url)[0] in (404, 410)
    except (OSError, http.client.HTTPException):
        return False


# Boards: every posting a company lists on one job system, for the discovery scan.

@dataclass(frozen=True)
class Board:
    """A board that was read: its link as saved, and its postings."""
    link: str
    postings: list[Posting]
    name: str = ""  # what the job system calls the company
    partial: str | None = None  # how much of the board was read, and why not all of it
    count: int = 0  # how many postings it has, by its own count if it gives one


@dataclass(frozen=True)
class BoardFailure:
    """A board that couldn't be read: what happened and how to fix it."""
    message: str


def open_board(url: str, data: bytes | None = None) -> tuple[int, bytes]:
    """Send one board request: a whole board may be larger and slower than one posting."""
    return _urlopen(*((url,) if data is None else (url, data)), max_bytes=BOARD_MAX_BYTES, timeout=BOARD_TIMEOUT_SECONDS)


def read_board(link: str, opener: Opener | None = None, now: datetime | None = None,
               whole: bool = True) -> Board | BoardFailure:
    """The postings on a company's job board, or why it can't be read. A board that comes in pages is read up to its system's `max_pages`,
    or with `whole=False`, only until it says how many postings it has."""
    found = find_board(link)
    if closed := closed_to_tools(link):
        return BoardFailure(f"{closed}, so it can't be tracked. If it is tracked already, stop with `jobfarming remove-company {link}`.")
    if found is None:
        return BoardFailure(f"`{link}` isn't a {system_names('or')} job board. Give the link of the company's list of jobs, like "
                            "https://jobs.lever.co/acme or https://acme.recruitee.com.")
    system, at = found
    if not at.name:
        host = at.link.split("/")[2]
        return BoardFailure(f"The link has no company after {host}/: give the link of the company's own list of jobs, like "
                            f"https://{host}/acme.")
    postings: dict[str, Posting] = {}  # by link: a board that changes while it is read can repeat one
    total, seen = None, 0

    def board(partial: str | None = None) -> Board:
        return Board(at.link, list(postings.values()), at.name, partial, total or len(postings))

    for page in range(system.max_pages if system.paged else 1):
        data = _ask_board(system, at, seen, opener or open_board)
        if isinstance(data, BoardFailure):
            if page == 0:
                return data
            return board(f"{_so_far(seen, total)}, then: {data.message}")
        items, known = system.items(data), len(postings)
        if page == 0:
            count = system.total(data)  # Workday gives it only once
            total = count if isinstance(count, int) and not isinstance(count, bool) else None
        for posting in _postings(system, at, items, now or datetime.now(UTC)):
            postings.setdefault(posting.url, posting)
        seen += len(items)
        if total is None:
            if not system.paged or not items or page and len(postings) == known:  # the last: a feed that repeats itself
                return board()
        elif seen >= total or not whole:
            return board()
        elif not items:  # it ended before its own count
            break
    return board(f"{_so_far(seen, total)}. Open {at.link} to look through the rest.")


def _so_far(seen: int, total: int | None) -> str:
    return f"Read the first {seen}" + (f" of at least {total}" if total else "") + " postings"


def _ask_board(system: JobSystem, at: BoardAt, offset: int, opener: Opener):
    """One answer of a board, parsed and known to hold a list of postings, or why there is none."""
    name = system.name
    url, data = system.page(at, offset)
    try:
        status, body = opener(url) if data is None else opener(url, data)
    except (OSError, http.client.HTTPException) as e:
        if isinstance(e, TimeoutError):
            return BoardFailure(f"{name} took too long to answer ({e}). Its board may be very large, or {name} is slow right now: "
                                "run this again later.")
        if isinstance(e, TooLarge):
            return BoardFailure(f"{name}'s answer for this board is larger than jobfarming reads at once ({e}). Add its jobs one at a "
                                "time with add-job instead.")
        return BoardFailure(f"Couldn't reach {name} ({e or type(e).__name__}). Check the internet connection, then run this again.")
    if status in system.no_board:
        return BoardFailure(f"{name} has no {system.board_word} called `{at.name}` (HTTP {status}). Open the company's careers page, follow it "
                            "to its list of jobs, and use that link. If it's a board you track, it is gone: stop tracking it with "
                            f"`jobfarming remove-company {at.link}`, or track its new board with `jobfarming add-company <link>`.")
    if status != 200:
        return BoardFailure(f"{name} answered HTTP {status} instead of the board. Run this again later.")
    try:
        answer = system.parse(body)
        if not isinstance(system.items(answer), list):
            raise TypeError("not a list of postings")
        return answer
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError):  # RecursionError: nested too deep
        return BoardFailure(f"{name}'s answer isn't a job board jobfarming can read. Open the link in a browser: if it lists jobs, "
                            "the board's format has changed.")


def _postings(system: JobSystem, at: BoardAt, items: list, now: datetime) -> list[Posting]:
    postings = []
    for item in items:
        try:
            posting = system.listed(at, item, now)
        except (ValueError, KeyError, TypeError, AttributeError):  # one broken posting doesn't hide the rest of the board
            continue
        if posting:
            postings.append(posting)
    return postings
