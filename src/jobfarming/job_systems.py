"""The job systems jobfarming reads: for each, how its links look, which public API serves them, and how to read the answers.

Each system is one `JobSystem`: everything that differs between systems lives in its class, and `fetch` holds what is the same
for all of them. URL patterns, endpoints, text extraction and the rules for what counts as closed follow career-ops (MIT, see
THIRD_PARTY_NOTICES.md).
"""

import html
import json
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import UTC, datetime
from urllib.parse import parse_qsl, urlsplit


@dataclass(frozen=True)
class Closed:
    reason: str


@dataclass(frozen=True)
class Unreadable:
    """The job system answered, but not with a posting that can be read for certain. Fall back to the web page."""

    reason: str


class Gone(Closed):
    """A posting its job system no longer has: when adding a job, the user may have mistyped the link."""


@dataclass(frozen=True)
class NotOnBoard(Unreadable):
    """A company board that doesn't list the posting: unknown when adding a job, closed when checking one seen listed."""

    source: str = ""


@dataclass(frozen=True)
class PostingAt:
    """Where a posting link leads: the fixed-host API address that serves it, and its id there."""

    api_url: str
    job_id: str
    key: str  # names the posting one way, however its link is written


@dataclass(frozen=True)
class BoardAt:
    """Where a company's board is: its link written one way, and the fixed-host API address that lists it."""

    link: str
    api_url: str
    name: str  # what the job system calls the company


@dataclass(frozen=True)
class Read:
    """A posting as its job system gives it, before the blank ones are sorted out."""

    title: object
    company: object
    text: str
    meta: dict = field(default_factory=dict)  # facts the description itself may not state (location, team)
    listed: bool = True  # False: Ashby serves it but marks it unlisted (`isListed: false`), as when it is off the board


@dataclass(frozen=True)
class Posting:
    """One posting on a board, as the board lists it."""
    url: str
    role: str
    company: str | None
    location: str | None
    description: str


class JobSystem:
    """One job system. A wrong shape in an answer raises ValueError, KeyError, TypeError or AttributeError, which `fetch`
    turns into a message. Every value copied from a link into an API address is a plain path segment (see `safe`), so a
    link can't steer a request anywhere else."""

    name = ""
    example = ""  # a board link, shown when a link can't be used
    board_word = "board"

    def owns(self, host: str) -> bool:
        raise NotImplementedError

    def posting(self, host: str, path: str) -> PostingAt | None:
        """The posting a link on one of this system's hosts names, or None if it names none."""
        raise NotImplementedError

    def board(self, host: str, path: str, query: list[tuple[str, str]]) -> BoardAt | None:
        """The company board a link is on: None for an unusable name, and an empty `name` when the link holds none."""
        raise NotImplementedError

    def refused(self, status: int, body: bytes) -> Closed | Unreadable | None:
        """What an answer other than 200 says about a posting; None when it says nothing about it."""
        return None

    def parse(self, body: bytes):
        return json.loads(body.decode("utf-8"))

    def read(self, data, job_id: str, now: datetime) -> Read | Closed | Unreadable:
        raise NotImplementedError

    def items(self, data) -> list:
        """The postings in a board's answer."""
        return data["jobs"]

    def listed(self, at: BoardAt, item: dict, now: datetime) -> Posting | None:
        """One posting of a board, or None for one that is closed, unlisted or blank."""
        job_id = str(item["id"])
        found = self.read(item, job_id, now)
        url = self.posting_url(at, job_id)
        if not isinstance(found, Read) or not found.listed or url is None:
            return None
        return to_posting(url, found)

    def posting_url(self, at: BoardAt, job_id: str) -> str | None:
        """A posting's link, built on its own board from its id and never taken from the answer: it can't point at another
        company's board or carry extra text, and `add-job --url` can read it. None for an id that can't be in a link."""
        return f"{at.link}/{job_id}" if safe(job_id) else None

    def gone(self, status: int) -> Gone:
        return Gone(f"{self.name} has no posting at this link (HTTP {status}): it was taken down, or the link is wrong.")


def to_posting(url: str, found: Read) -> Posting | None:
    role = one_line(found.title)
    if not role:
        return None
    return Posting(url, role, one_line(found.company) or None, one_line(found.meta.get("Location")) or None,
                   with_meta(found.text, found.meta))


_SAFE = re.compile(r"[A-Za-z0-9._-]+")


def safe(*segments: str) -> bool:
    return all(_SAFE.fullmatch(s) and ".." not in s for s in segments)


def _first(path: str) -> str:
    return path.strip("/").split("/")[0]


class Greenhouse(JobSystem):
    name = "Greenhouse"
    example = "https://job-boards.greenhouse.io/acme"
    hosts = {"boards.greenhouse.io", "job-boards.greenhouse.io", "boards.eu.greenhouse.io", "job-boards.eu.greenhouse.io"}
    api = "https://boards-api.greenhouse.io/v1/boards"

    def owns(self, host):
        return host in self.hosts

    def posting(self, host, path):
        m = re.fullmatch(r"/([^/]+)/jobs/([0-9]+)/?", path)
        if m and safe(m[1]):  # ids are global: the company isn't part of the key
            return PostingAt(f"{self.api}/{m[1]}/jobs/{m[2]}?content=true", m[2], greenhouse_key(m[2]))
        return None

    def board(self, host, path, query):
        name = _first(path)
        if path.startswith("/embed/"):  # a careers page's embed: `/embed/job_board?for=acme`
            name = next((value for key, value in query if key == "for"), "")
        board_host = "job-boards.eu.greenhouse.io" if ".eu." in host else "job-boards.greenhouse.io"
        return BoardAt(f"https://{board_host}/{name}", f"{self.api}/{name}/jobs?content=true", name)

    def refused(self, status, body):
        return self.gone(status) if status in (404, 410) else None

    def read(self, posting, job_id, now):
        if posting.get("application_deadline"):
            deadline = datetime.fromisoformat(posting["application_deadline"])  # ValueError: Unreadable
            if deadline.tzinfo is None:
                deadline = deadline.replace(tzinfo=UTC)
            if deadline < now:
                return Closed(f"Its application deadline, {deadline:%Y-%m-%d %H:%M} ({deadline:%Z}), has passed.")
        location = (posting.get("location") or {}).get("name")
        content = html.unescape(posting.get("content") or "")  # Greenhouse escapes its HTML once more
        return Read(posting["title"], posting.get("company_name"), html_to_text(content), {"Location": location})

    def posting_url(self, at, job_id):
        return f"{at.link}/jobs/{job_id}" if re.fullmatch(r"[0-9]+", job_id) else None


def greenhouse_key(job_id: str) -> str:
    return f"greenhouse:{job_id}"


class Ashby(JobSystem):
    name = "Ashby"
    example = "https://jobs.ashbyhq.com/acme"
    board_word = "public board"

    def owns(self, host):
        return host == "jobs.ashbyhq.com"

    def posting(self, host, path):
        m = re.fullmatch(r"/([^/]+)/([^/]+?)(?:/application)?/?", path)
        if m and safe(m[1], m[2]):  # Ashby serves only the whole board
            return PostingAt(f"https://api.ashbyhq.com/posting-api/job-board/{m[1]}", m[2], f"ashby:{m[1]}/{m[2]}".lower())
        return None

    def board(self, host, path, query):
        name = _first(path)
        return BoardAt(f"https://{host}/{name}", f"https://api.ashbyhq.com/posting-api/job-board/{name}", name)

    def refused(self, status, body):
        return Unreadable("This company's Ashby job board isn't public through Ashby's API.") if status in (404, 410) else None

    def read(self, board, job_id, now):
        posting = next((j for j in board["jobs"] if str(j.get("id", "")).lower() == job_id.lower()), None)
        if posting is None:  # taken down, or unlisted but still open by direct link: only the page can tell
            return NotOnBoard("The company's public Ashby board doesn't list this posting.", self.name)
        model = posting.get("workplaceType") or ("Remote" if posting.get("isRemote") is True else None)
        others = [place.get("location") for place in posting.get("secondaryLocations") or [] if isinstance(place, dict)]
        meta = {"Location": posting.get("location"), "Additional locations": _others(others, posting.get("location")),
                "Type": _words(posting.get("employmentType")), "Work model": model}
        return Read(posting["title"], None, clean(posting.get("descriptionPlain")), meta, posting.get("isListed") is not False)

    def listed(self, at, item, now):
        job_id = str(item["id"])
        found = self.read({"jobs": [item]}, job_id, now)  # the single-posting reader, given a board of one
        url = self.posting_url(at, job_id)
        return to_posting(url, found) if isinstance(found, Read) and found.listed and url else None


class Lever(JobSystem):
    name = "Lever"
    example = "https://jobs.lever.co/acme"
    hosts = {"jobs.lever.co": "api.lever.co", "jobs.eu.lever.co": "api.eu.lever.co"}

    def owns(self, host):
        return host in self.hosts

    def posting(self, host, path):
        m = re.fullmatch(r"/([^/]+)/([^/]+?)(?:/apply)?/?", path)
        if m and safe(m[1], m[2]):
            return PostingAt(f"https://{self.hosts[host]}/v0/postings/{m[1]}/{m[2]}", m[2], f"lever:{m[1]}/{m[2]}".lower())
        return None

    def board(self, host, path, query):
        name = _first(path)
        return BoardAt(f"https://{host}/{name}", f"https://{self.hosts[host]}/v0/postings/{name}?mode=json", name)

    def refused(self, status, body):
        if status in (404, 410):
            return Unreadable("Lever's API doesn't list this posting, and Lever hides some live postings from it.")
        return None

    def read(self, posting, job_id, now):
        sections = [f"{clean(s.get('text'))}\n{html_to_text(s.get('content') or '')}".strip() for s in posting.get("lists") or []]
        intro = clean(posting.get("descriptionPlain")) or html_to_text(posting.get("description") or "")
        body = [intro, *sections, clean(posting.get("additionalPlain"))] if intro or sections else []
        categories = posting.get("categories") or {}
        location = categories.get("location")
        meta = {"Location": location, "Additional locations": _others(categories.get("allLocations"), location),
                "Team": categories.get("team"), "Type": categories.get("commitment"),
                "Work model": WORK_MODELS.get(str(posting.get("workplaceType")).lower())}
        return Read(posting["text"], None, "\n\n".join(p for p in body if p), meta)

    def items(self, data):
        return data  # Lever answers with the list itself


WORK_MODELS = {"onsite": "On-site", "hybrid": "Hybrid", "remote": "Remote"}

SYSTEMS: list[JobSystem] = [Greenhouse(), Ashby(), Lever()]


def system_names(last: str = "and") -> str:
    """Every job system by name, in a sentence: `Greenhouse, Ashby and Lever`."""
    *names, final = [system.name for system in SYSTEMS]
    return f"{', '.join(names)} {last} {final}"


def find_posting(url: str) -> tuple[JobSystem, PostingAt] | None:
    """Which job system a posting link belongs to, and where its API serves it. None for anything else: only exact hosts
    count."""
    link = _parts(url)
    if link is None:
        return None
    host, path, _ = link
    system = next((s for s in SYSTEMS if s.owns(host)), None)
    at = system.posting(host, path) if system else None
    return (system, at) if at else None


def find_board(link: str) -> tuple[JobSystem, BoardAt] | None:
    """The job system of a board link and the board itself (an empty `name` when the link stops before it); None for any
    other link."""
    parts = _parts(link)
    system = next((s for s in SYSTEMS if s.owns(parts[0])), None) if parts else None
    if system is None:
        return None
    at = system.board(*parts)
    return (system, at) if at and (not at.name or safe(at.name)) else None


def _parts(url: str) -> tuple[str, str, list[tuple[str, str]]] | None:
    try:
        parts = urlsplit(posting_link(url))
        port = parts.port
        query = parse_qsl(parts.query)
    except ValueError:
        return None
    if parts.scheme not in ("http", "https") or parts.username is not None or port is not None:
        return None
    return (parts.hostname or "").lower(), parts.path, query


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


def clean(value) -> str:
    """Plain text from the API, with runs of spaces (and non-breaking spaces) made single and blank lines emptied."""
    if not isinstance(value, str):
        return ""
    text = re.sub(r" *\n *", "\n", re.sub(r"[ \t\u00a0]+", " ", value))
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def with_meta(text: str, fields: dict) -> str:
    """The posting's text under a few `Name: value` lines the description itself may not state (location, team)."""
    meta = "\n".join(f"{name}: {value.strip()}" for name, value in fields.items() if isinstance(value, str) and value.strip())
    return f"{meta}\n\n{text}" if meta else text


_TAG = re.compile(r"<(/?)([A-Za-z][A-Za-z0-9]*)[^<>]*>|<![^<>]*>")  # never spans another `<`: linear on any input
_HREF = re.compile(r"""\shref\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s"'>]+))""", re.IGNORECASE)
_BLOCKS = {"p", "div", "h1", "h2", "h3", "h4", "h5", "h6", "ul", "ol", "tr", "table", "section", "article", "header",
           "footer", "blockquote", "pre"}


def html_to_text(markup: str) -> str:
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


_ESCAPE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]|[\x00-\x1f\x7f-\x9f]")


def one_line(text) -> str:
    """Board text as one plain line: no line breaks, terminal escapes or other control characters, so a title can't pass for
    a line of jobfarming's own output or be shown in another order."""
    if not isinstance(text, str):
        return ""
    visible = "".join(c for c in text if unicodedata.category(c) != "Cf")  # zero-width and text-direction characters
    return " ".join(_ESCAPE.sub(" ", visible).split())
