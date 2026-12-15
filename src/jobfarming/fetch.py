"""Job fetcher: read one job posting through its job system's public API (Greenhouse, Ashby, Lever).

It makes one request per call and never guesses a description: anything it can't read for certain comes back as
NotSupported or Unreadable, and the skill falls back to Claude's own web fetch, then to asking the user to paste the text.
URL patterns and text extraction follow career-ops (MIT, see THIRD_PARTY_NOTICES.md).
"""

import html
import http.client
import json
import re
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from urllib.parse import urlsplit

Opener = Callable[[str], tuple[int, bytes]]
"""Sends one GET request and returns (HTTP status, body). Raises OSError when the job system can't be reached."""

USER_AGENT = "jobfarming (job description fetcher)"
TIMEOUT_SECONDS = 20  # Ashby's board API is slow; the others answer well within this
MAX_BYTES = 10_000_000  # a large Ashby board is a few MB


class _NoRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None  # a redirect comes back as its own 3xx status, never followed


def _urlopen(url: str) -> tuple[int, bytes]:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    try:
        with urllib.request.build_opener(_NoRedirects).open(request, timeout=TIMEOUT_SECONDS) as answer:
            body = answer.read(MAX_BYTES + 1)
            if len(body) > MAX_BYTES:
                raise OSError(f"its answer is larger than {MAX_BYTES // 1_000_000} MB")
            return answer.status, body
    except urllib.error.HTTPError as e:
        return e.code, b""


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
