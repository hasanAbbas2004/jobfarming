"""Job fetcher: read one job posting, or a company's whole board, through its job system's public API (Greenhouse, Ashby,
Lever).

It makes one request per call and never guesses a description: anything it can't read for certain comes back as
NotSupported or Unreadable, and the skill falls back to Claude's own web fetch, then to asking the user to paste the text.
URL patterns and text extraction follow career-ops (MIT, see THIRD_PARTY_NOTICES.md).
"""

import html
import http.client
import json
import re
import unicodedata
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from urllib.parse import parse_qsl, urlsplit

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
    company: str | None  # Lever and Ashby don't name it
    text: str
    source: str  # the job system: Greenhouse, Ashby or Lever
    listed: bool = True  # False: Ashby serves it but marks it unlisted (`isListed: false`), as when it is off the board


@dataclass(frozen=True)
class Open:
    """The job system still lists the posting."""


@dataclass(frozen=True)
class Closed:
    reason: str


@dataclass(frozen=True)
class NotSupported:
    """Not a posting link of a job system the fetcher knows. Fall back to the web page."""

    reason: str


@dataclass(frozen=True)
class Unreadable:
    """The job system answered, but not with a posting that can be read for certain. Fall back to the web page."""

    reason: str


READ_PAGE = "Read the web page instead."
CHECK_BY_HAND = "Open the link to check by hand."


def fetch_job(url: str, opener: Opener | None = None, now: datetime | None = None) -> Fetched | Closed | NotSupported | Unreadable:
    """Read one posting: one request to its job system's public API, through `opener` (tests pass saved responses)."""
    found = _fetch(url, opener, now)
    if isinstance(found, _NotOnBoard):  # unlisted postings can still be open by their link: only the page can tell
        return Unreadable(f"{found.reason} An unlisted posting can still be open by its link. {READ_PAGE}")
    if isinstance(found, NotSupported):
        return NotSupported(f"{found.reason} {READ_PAGE}")
    if isinstance(found, Unreadable):
        return Unreadable(f"{found.reason} {READ_PAGE}")
    if isinstance(found, _Gone):
        return Closed(f"{found.reason} Check the link; if the posting is still open, paste its text instead.")
    return found


def check_open(url: str, opener: Opener | None = None, now: datetime | None = None,
               was_listed: bool = False) -> Open | Closed | NotSupported | Unreadable:
    """Whether a saved job is still open, by career-ops' rules: taken down or past its deadline is closed, and so is a job
    its Ashby board no longer lists, if an earlier answer (`was_listed`) found it listed. Never seen listed, it may be
    unlisted but open by its link, or the link may be wrong: no verdict, as is anything else the job system can't answer
    for certain. A job the system still serves is open, even with no description."""
    found = _fetch(url, opener, now)
    if isinstance(found, _NotOnBoard) or isinstance(found, Fetched) and not found.listed:
        if was_listed:
            return Closed("The company's Ashby board no longer lists this job.")
        return Unreadable("The company's Ashby board doesn't list this job: it may be unlisted but still open by its link, "
                          f"or the link is wrong. {CHECK_BY_HAND}")
    if isinstance(found, NotSupported):
        return NotSupported(f"jobfarming can check only Greenhouse, Ashby and Lever links. {CHECK_BY_HAND}")
    if isinstance(found, (Fetched, _Blank)):
        return Open()
    if isinstance(found, Unreadable):
        return Unreadable(f"{found.reason} {CHECK_BY_HAND}")
    return Closed(found.reason)


class _Blank(Unreadable):
    """A posting the job system serves with no title or description: nothing to save, but still open."""


class _Gone(Closed):
    """A posting its job system no longer has: when adding a job, the user may have mistyped the link."""


class _NotOnBoard(Unreadable):
    """An Ashby board that doesn't list the posting: unknown when adding a job, closed when checking a saved one."""


def _fetch(url: str, opener: Opener | None, now: datetime | None) -> Fetched | Closed | NotSupported | Unreadable:
    """fetch_job without its advice: each reason states only what happened."""
    resolved = _resolve(url)
    if resolved is None:
        return NotSupported("jobfarming reads only Greenhouse, Ashby and Lever posting links.")
    system, api_url, job_id = resolved
    name = system.capitalize()
    try:
        status, body = (opener or _urlopen)(api_url)
    except (OSError, http.client.HTTPException) as e:  # HTTPException: a cut-off or garbled answer
        return Unreadable(f"Couldn't reach {name} ({e or type(e).__name__}). If the internet connection is down, connect and run this again; otherwise:")
    if status in (404, 410):
        return {
            "greenhouse": _Gone(f"Greenhouse has no posting at this link (HTTP {status}): it was taken down, or the link is wrong."),
            "lever": Unreadable("Lever's API doesn't list this posting, and Lever hides some live postings from it."),
            "ashby": Unreadable("This company's Ashby job board isn't public through Ashby's API."),
        }[system]
    if status != 200:
        return Unreadable(f"{name} answered HTTP {status} instead of the posting.")
    try:
        data = json.loads(body.decode("utf-8"))
        found = READERS[system](data, job_id, now or datetime.now(UTC))
    except (UnicodeDecodeError, ValueError, KeyError, TypeError, AttributeError):
        return Unreadable(f"{name}'s answer isn't a job posting jobfarming can read.")
    if isinstance(found, (Closed, Unreadable)):
        return found
    title, company, text, meta, *listed = found
    if not isinstance(title, str) or not title.strip() or not text.strip():
        return _Blank(f"{name} gave this posting no title or description.")
    company = company.strip() if isinstance(company, str) and company.strip() else None
    return Fetched(title.strip(), company, _with_meta(text, meta), name, listed=listed != [False])


GREENHOUSE_HOSTS = {"boards.greenhouse.io", "job-boards.greenhouse.io", "boards.eu.greenhouse.io", "job-boards.eu.greenhouse.io"}
LEVER_HOSTS = {"jobs.lever.co": "api.lever.co", "jobs.eu.lever.co": "api.eu.lever.co"}
_SAFE = re.compile(r"[A-Za-z0-9._-]+")


def posting_link(url: str) -> str:
    """A link as the user meant it: spaces around it dropped, and `https://` added when it was left out."""
    url = url.strip()
    return url if "://" in url else f"https://{url}"


def web_address(link: str) -> str | None:
    """The link as a web address, with `https://` added if it was left out, or None if it isn't one."""
    url = posting_link(link)
    try:
        parts = urlsplit(url)
        parts.port  # noqa: B018 -- raises ValueError for `javascript:alert(1)` read as a host and port
    except ValueError:
        return None
    ok = parts.scheme.lower() in ("http", "https") and "." in (parts.hostname or "") and not any(c.isspace() for c in url)
    return url if ok else None


def _resolve(url: str) -> tuple[str, str, str] | None:
    """Which job system a posting URL belongs to, the fixed-host API URL that serves it, and the posting's id.

    None for anything else. Only exact hosts count, and every value copied from the URL into the API URL is a plain
    path segment (letters, digits, `.`, `_`, `-`, never `..`), so a URL can't steer the request anywhere else."""
    try:
        parts = urlsplit(posting_link(url))
        port = parts.port
    except ValueError:
        return None
    if parts.scheme not in ("http", "https") or parts.username is not None or port is not None:
        return None
    host = (parts.hostname or "").lower()
    if host in GREENHOUSE_HOSTS:
        m = re.fullmatch(r"/([^/]+)/jobs/([0-9]+)/?", parts.path)
        if m and _safe(m[1]):
            return "greenhouse", f"https://boards-api.greenhouse.io/v1/boards/{m[1]}/jobs/{m[2]}?content=true", m[2]
    elif host == "jobs.ashbyhq.com":
        m = re.fullmatch(r"/([^/]+)/([^/]+?)(?:/application)?/?", parts.path)
        if m and _safe(m[1], m[2]):
            return "ashby", f"https://api.ashbyhq.com/posting-api/job-board/{m[1]}", m[2]
    elif host in LEVER_HOSTS:
        m = re.fullmatch(r"/([^/]+)/([^/]+?)(?:/apply)?/?", parts.path)
        if m and _safe(m[1], m[2]):
            return "lever", f"https://{LEVER_HOSTS[host]}/v0/postings/{m[1]}/{m[2]}", m[2]
    return None


def _safe(*segments: str) -> bool:
    return all(_SAFE.fullmatch(s) and ".." not in s for s in segments)


# Each reader takes the parsed API answer and returns Closed or Unreadable, or (title, company, text, meta lines). A wrong shape
# raises KeyError, TypeError or AttributeError, which fetch_job turns into Unreadable.

def _greenhouse(posting: dict, job_id: str, now: datetime):
    if posting.get("application_deadline"):
        deadline = datetime.fromisoformat(posting["application_deadline"])  # ValueError: Unreadable
        if deadline.tzinfo is None:
            deadline = deadline.replace(tzinfo=UTC)
        if deadline < now:
            return Closed(f"Its application deadline, {deadline:%Y-%m-%d %H:%M} ({deadline:%Z}), has passed.")
    location = (posting.get("location") or {}).get("name")
    content = html.unescape(posting.get("content") or "")  # Greenhouse escapes its HTML once more
    return posting["title"], posting.get("company_name"), _html_to_text(content), {"Location": location}


def _lever(posting: dict, job_id: str, now: datetime):
    sections = [f"{_clean(s.get('text'))}\n{_html_to_text(s.get('content') or '')}".strip() for s in posting.get("lists") or []]
    intro = _clean(posting.get("descriptionPlain")) or _html_to_text(posting.get("description") or "")
    body = [intro, *sections, _clean(posting.get("additionalPlain"))] if intro or sections else []
    categories = posting.get("categories") or {}
    location = categories.get("location")
    meta = {"Location": location, "Additional locations": _others(categories.get("allLocations"), location),
            "Team": categories.get("team"), "Type": categories.get("commitment"),
            "Work model": {"onsite": "On-site", "hybrid": "Hybrid", "remote": "Remote"}.get(str(posting.get("workplaceType")).lower())}
    return posting["text"], None, "\n\n".join(p for p in body if p), meta


def _ashby(board: dict, job_id: str, now: datetime):
    posting = next((j for j in board["jobs"] if str(j.get("id", "")).lower() == job_id.lower()), None)
    if posting is None:  # taken down, or unlisted but still open by direct link: only the page can tell
        return _NotOnBoard("The company's public Ashby board doesn't list this posting.")
    model = posting.get("workplaceType") or ("Remote" if posting.get("isRemote") is True else None)
    others = [place.get("location") for place in posting.get("secondaryLocations") or [] if isinstance(place, dict)]
    meta = {"Location": posting.get("location"), "Additional locations": _others(others, posting.get("location")),
            "Type": _words(posting.get("employmentType")), "Work model": model}
    return posting["title"], None, _clean(posting.get("descriptionPlain")), meta, posting.get("isListed") is not False


READERS = {"greenhouse": _greenhouse, "lever": _lever, "ashby": _ashby}


def _others(places, first) -> str | None:
    """The places a job is in besides its first, once each, as one line: a job in several cities lists them all."""
    seen = {str(first).strip().lower()}
    kept = []
    for place in places or []:
        if isinstance(place, str) and place.strip() and place.strip().lower() not in seen:
            seen.add(place.strip().lower())
            kept.append(place.strip())
    return "; ".join(kept) or None


def _words(value) -> str | None:
    """A system's code as words: Ashby's `FullTime` is `Full time`."""
    if not isinstance(value, str):
        return None
    words = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", value.strip())
    return words[:1] + words[1:].lower()


def _clean(value) -> str:
    """Plain text from the API, with runs of spaces (and non-breaking spaces) made single and blank lines emptied."""
    if not isinstance(value, str):
        return ""
    text = re.sub(r" *\n *", "\n", re.sub(r"[ \t\u00a0]+", " ", value))
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def _with_meta(text: str, fields: dict) -> str:
    """The posting's text under a few `Name: value` lines the description itself may not state (location, team)."""
    meta = "\n".join(f"{name}: {value.strip()}" for name, value in fields.items() if isinstance(value, str) and value.strip())
    return f"{meta}\n\n{text}" if meta else text


_TAG = re.compile(r"<(/?)([A-Za-z][A-Za-z0-9]*)[^<>]*>|<![^<>]*>")  # never spans another `<`: linear on any input
_HREF = re.compile(r"""\shref\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s"'>]+))""", re.IGNORECASE)
_BLOCKS = {"p", "div", "h1", "h2", "h3", "h4", "h5", "h6", "ul", "ol", "tr", "table", "section", "article", "header",
           "footer", "blockquote", "pre"}


def _html_to_text(markup: str) -> str:
    """Readable text from a fragment of HTML: line breaks from the markup, `- ` for list items, no scripts or styles.

    Only real tags count as tags, and entities are decoded after the tags are split out, so a literal `&lt;2 years`
    stays text. A line break in the HTML source is just a space, as in a browser."""
    parts, hidden, at, link = [], None, 0, None  # link: (address, where its words start in parts)
    for tag in _TAG.finditer(markup):
        if hidden is None:
            parts.append(re.sub(r"\s+", " ", html.unescape(markup[at:tag.start()])))
        at = tag.end()
        closing, name = tag.group(1), (tag.group(2) or "").lower()
        if hidden is not None:
            hidden = None if closing and name == hidden else hidden
        elif name in ("script", "style") and not closing:
            hidden = name
        elif name == "br":
            parts.append("\n")
        elif name == "li" and not closing:
            parts.append("\n- ")
        elif name == "a" and not closing:
            link = (_address(tag.group(0)), len(parts))
        elif name == "a" and link:
            address, start = link
            if address and address not in "".join(parts[start:]):
                parts.append(f" ({address})")
            link = None
        elif name in _BLOCKS:
            parts.append("\n")
    if hidden is None:
        parts.append(re.sub(r"\s+", " ", html.unescape(markup[at:])))
    text = re.sub(r"[ \t\u00a0]+", " ", "".join(parts))
    text = re.sub(r" *\n *", "\n", text)
    text = re.sub(r" +([.,;:!?])(?=\s|$)", r"\1", text)  # "here ." where a tag stood before the full stop
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def _address(tag: str) -> str | None:
    """Where a link points, if it is a web page or an email address: a link's words alone can lose a fact (`here`)."""
    m = _HREF.search(tag)
    href = html.unescape(next(g for g in m.groups() if g is not None)).strip() if m else ""
    if re.match(r"https?://", href, re.IGNORECASE):
        return href
    if href.lower().startswith("mailto:"):
        return href[len("mailto:"):].split("?")[0] or None
    return None


# Boards: every posting a company lists on one job system, read in one request, for the discovery scan.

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


def open_board(url: str) -> tuple[int, bytes]:
    """Send one board request: a whole board may be larger and slower than one posting."""
    return _urlopen(url, max_bytes=BOARD_MAX_BYTES, timeout=BOARD_TIMEOUT_SECONDS)


def read_board(link: str, opener: Opener | None = None, now: datetime | None = None) -> Board | BoardFailure:
    """Every posting on a company's job board, read in one request, or why it can't be read."""
    parts = _board_parts(link)
    resolved = _resolved(*parts) if parts else None
    if parts and not parts[1]:
        return BoardFailure(f"The link has no company after {parts[0]}/: give the link of the company's own list of jobs, like "
                            f"https://{parts[0]}/acme.")
    if resolved is None:
        return BoardFailure(f"`{link}` isn't a Greenhouse, Ashby or Lever job board. Give the link of the company's list of jobs, like "
                            "https://job-boards.greenhouse.io/acme, https://jobs.ashbyhq.com/acme or https://jobs.lever.co/acme.")
    system, board_link, api_url = resolved
    name, board_name = system.capitalize(), board_link.rsplit("/", 1)[1]
    try:
        status, body = (opener or open_board)(api_url)
    except (OSError, http.client.HTTPException) as e:
        if isinstance(e, TimeoutError):
            return BoardFailure(f"{name} took too long to answer ({e}). Its board may be very large, or {name} is slow right now: "
                                "run this again later.")
        if isinstance(e, TooLarge):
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
    except (UnicodeDecodeError, ValueError, KeyError, TypeError, AttributeError, RecursionError):  # RecursionError: nested too deep
        return BoardFailure(f"{name}'s answer isn't a job board jobfarming can read. Open the link in a browser: if it lists jobs, "
                            "the board's format has changed.")


def _postings(system: str, board_link: str, data, now: datetime) -> list[Posting]:
    listed_items = data if system == "lever" else data["jobs"]  # Lever answers with the list itself
    if not isinstance(listed_items, list):
        raise TypeError("not a list of postings")
    postings = []
    for item in listed_items:
        try:
            job_id = str(item["id"])
            # The single-posting readers: Ashby's finds its posting on a board, so it gets a board of one.
            found = _ashby({"jobs": [item]}, job_id, now) if system == "ashby" else READERS[system](item, job_id, now)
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
    a line of jobfarming's own output or be shown in another order."""
    if not isinstance(text, str):
        return ""
    visible = "".join(c for c in text if unicodedata.category(c) != "Cf")  # zero-width and text-direction characters
    return " ".join(_ESCAPE.sub(" ", visible).split())


def resolve_board(link: str) -> tuple[str, str, str] | None:
    """The job system of a board link, the board's link written one way, and the fixed-host API URL that lists it."""
    parts = _board_parts(link)
    return _resolved(*parts) if parts else None


def _resolved(host: str, name: str) -> tuple[str, str, str] | None:
    if not name or not _safe(name):
        return None
    if host in GREENHOUSE_HOSTS:
        board_host = "job-boards.eu.greenhouse.io" if ".eu." in host else "job-boards.greenhouse.io"
        return "greenhouse", f"https://{board_host}/{name}", f"https://boards-api.greenhouse.io/v1/boards/{name}/jobs?content=true"
    if host in LEVER_HOSTS:
        return "lever", f"https://{host}/{name}", f"https://{LEVER_HOSTS[host]}/v0/postings/{name}?mode=json"
    return "ashby", f"https://{host}/{name}", f"https://api.ashbyhq.com/posting-api/job-board/{name}"


def _board_parts(link: str) -> tuple[str, str] | None:
    """A job system's host and the board's name in a link ('' when the link stops at the host); None for any other link."""
    try:
        parts = urlsplit(posting_link(link))
        port = parts.port
        query = parse_qsl(parts.query)
    except ValueError:
        return None
    host = (parts.hostname or "").lower()
    if parts.scheme not in ("http", "https") or parts.username is not None or port is not None:
        return None
    if host not in GREENHOUSE_HOSTS and host not in LEVER_HOSTS and host != "jobs.ashbyhq.com":
        return None
    if host in GREENHOUSE_HOSTS and parts.path.startswith("/embed/"):  # a careers page's embed: `/embed/job_board?for=acme`
        return host, next((value for key, value in query if key == "for"), "")
    return host, parts.path.strip("/").split("/")[0]
    host = (parts.hostname or "").lower()
    name = re.match(r"/([^/]+)", parts.path)
    if host in GREENHOUSE_HOSTS and parts.path.startswith("/embed/"):  # a careers page's embed: `/embed/job_board?for=acme`
        named = [value for key, value in parse_qsl(parts.query) if key == "for"]
        name = re.match(r"(.+)", named[0]) if named else None
        name = name and re.match(r"([^/]+)$", name[1])
        name = name and type("Name", (), {"__getitem__": lambda self, i, n=name[1]: n})()
    if host in GREENHOUSE_HOSTS and name and _safe(name[1]):
        board_host = "job-boards.eu.greenhouse.io" if ".eu." in host else "job-boards.greenhouse.io"
        return ("greenhouse", f"https://{board_host}/{name[1]}",
                f"https://boards-api.greenhouse.io/v1/boards/{name[1]}/jobs?content=true")
    if host in LEVER_HOSTS and name and _safe(name[1]):
        return "lever", f"https://{host}/{name[1]}", f"https://{LEVER_HOSTS[host]}/v0/postings/{name[1]}?mode=json"
    if host == "jobs.ashbyhq.com" and name and _safe(name[1]):
        return "ashby", f"https://{host}/{name[1]}", f"https://api.ashbyhq.com/posting-api/job-board/{name[1]}"
    return None
