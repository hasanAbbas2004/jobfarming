"""The job systems jobfarming reads: for each, how its links look, which public API serves them, and how to read the answers.

Each system is one `JobSystem`: everything that differs between systems lives in its class, and `fetch` holds what is the same
for all of them. Credits for the URL patterns, endpoints and closed-posting rules are in
THIRD_PARTY_NOTICES.md.
"""

import email.utils
import html
import json
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from html.parser import HTMLParser
from urllib.parse import parse_qsl, urlsplit

from jobfarming.basics import is_number, one_line


@dataclass(frozen=True)
class Closed:
    reason: str


@dataclass(frozen=True)
class Unreadable:
    """The job system answered, but not with a posting that can be read for certain. Fall back to the web page."""

    reason: str


class Gone(Closed):
    """A posting its job system no longer has: when adding a job, the user may have mistyped the link."""


class NotOnBoard(Unreadable):
    """A company board that doesn't list the posting: unknown when adding a job, closed when checking one seen listed."""


class NoText(NotOnBoard):
    """A posting its company's board lists, so it is open, but gives no text for in the language asked for: another may have it."""


@dataclass(frozen=True)
class PostingAt:
    """Where a posting link leads: the fixed-host API address that serves it, and its id there."""

    api_url: str
    job_id: str
    key: str  # names the posting one way, however its link is written
    page_url: str | None = None  # asked when a board doesn't list the posting: the system answers 404 here once it is gone
    problem: str | None = None  # why this link, though it names a posting, can't be read; nothing is requested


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
    posted: str | None = None  # the day it was first posted (2026-12-01), when the system says


@dataclass(frozen=True)
class Posting:
    """One posting on a board, as the board lists it."""
    url: str
    role: str
    company: str | None
    location: str | None
    description: str
    posted: str | None = None  # the day it was first posted (2026-12-01), when its job system says: a scan skips one too old


class JobSystem:
    """One job system. A wrong shape in an answer raises ValueError, KeyError, TypeError or AttributeError, which `fetch`
    turns into a message. Every value copied from a link into an API address is a plain path segment (see `safe`), so a
    link can't steer a request anywhere else."""

    name = ""
    board_word = "board"
    paged = False  # whether a board comes in several answers
    max_pages = 50  # how many of them to read at a time
    seconds_between = 1.0  # between two requests of a scan, so a scan of many boards never hammers one system
    no_board: tuple[int, ...] = (404,)  # the statuses that say a company has no board here
    empty_is_unknown = False  # whether a company the system doesn't have looks like one with no jobs

    def owns(self, host: str) -> bool:
        raise NotImplementedError

    def posting(self, host: str, path: str) -> PostingAt | None:
        """The posting a link on one of this system's hosts names, or None if it names none."""
        raise NotImplementedError

    def board(self, host: str, path: str, query: list[tuple[str, str]]) -> BoardAt | None:
        """The company board a link is on: None for an unusable name, and an empty `name` when the link holds none."""
        raise NotImplementedError

    def refused(self, status: int, body: bytes) -> Closed | Unreadable | None:
        """What an answer other than 200 says about a posting; None when it says nothing about it. Unless a system says
        otherwise, a posting it doesn't have (404 or 410) was taken down."""
        return self.gone(status) if status in (404, 410) else None

    def parse(self, body: bytes):
        return json.loads(body.decode("utf-8"))

    def read(self, data, job_id: str, now: datetime) -> Read | Closed | Unreadable:
        raise NotImplementedError

    def page(self, at: BoardAt, offset: int) -> tuple[str, bytes | None]:
        """The request for a board's postings from `offset` on: an address, and the body to POST to it, if any."""
        return at.api_url, None

    def next_posting_page(self, at: PostingAt, data, page: int) -> str | None:
        """Where to look next for a posting that isn't in `data`, when the system has only a board in pages."""
        return None

    def items(self, data) -> list:
        """The postings in a board's answer."""
        return data["jobs"]

    def total(self, data) -> int | None:
        """How many postings the board has, if its first answer says."""
        return None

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
                   with_meta(found.text, found.meta), found.posted)


def posted_day(value) -> str | None:
    """The day in UTC (2026-12-01) of a time as a job system writes it: ISO (`2026-12-01T10:00:00Z`, `2026-12-01 10:00:00
    UTC`), milliseconds since 1970 (Lever) or an RSS date (Teamtailor). None for anything else: no date is never too old."""
    try:
        if is_number(value):
            moment = datetime.fromtimestamp(value / 1000, UTC)
        elif isinstance(value, str) and value.strip():
            text = re.sub(r"\s*UTC$", "+00:00", value.strip())
            try:
                moment = datetime.fromisoformat(text)
            except ValueError:
                moment = email.utils.parsedate_to_datetime(text)
        else:
            return None
    except (ValueError, TypeError, OverflowError, OSError):
        return None
    return (moment if moment.tzinfo else moment.replace(tzinfo=UTC)).astimezone(UTC).date().isoformat()


# Escaped letters (`Acme%20Labs`) are allowed, but never an escaped `.`, `/`, `\`, `%` or control character.
_ESCAPED = r"%(?!2[EFef5]|5[Cc]|[01]|7[Ff])[0-9A-Fa-f]{2}"
_SAFE = re.compile(rf"(?:[A-Za-z0-9._-]|{_ESCAPED})+")


def safe(*segments: str) -> bool:
    return all(_SAFE.fullmatch(s) and ".." not in s for s in segments)


def _first(path: str) -> str:
    return path.strip("/").split("/")[0]


class Greenhouse(JobSystem):
    name = "Greenhouse"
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

    def read(self, posting, job_id, now):
        if past := _past_deadline(posting.get("application_deadline"), now):
            return past
        location = (posting.get("location") or {}).get("name")
        content = html.unescape(posting.get("content") or "")  # Greenhouse escapes its HTML once more
        return Read(posting["title"], posting.get("company_name"), html_to_text(content), {"Location": location},
                    posted=posted_day(posting.get("first_published")))

    def posting_url(self, at, job_id):
        return f"{at.link}/jobs/{job_id}" if re.fullmatch(r"[0-9]+", job_id) else None


def greenhouse_key(job_id: str) -> str:
    return f"greenhouse:{job_id}"


class Ashby(JobSystem):
    name = "Ashby"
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
            return NotOnBoard("The company's public Ashby board doesn't list this posting.")
        model = posting.get("workplaceType") or ("Remote" if posting.get("isRemote") is True else None)
        others = [place.get("location") for place in posting.get("secondaryLocations") or [] if isinstance(place, dict)]
        meta = {"Location": posting.get("location"), "Additional locations": _others(others, posting.get("location")),
                "Type": _words(posting.get("employmentType")), "Work model": model}
        return Read(posting["title"], None, clean(posting.get("descriptionPlain")), meta, posting.get("isListed") is not False,
                    posted_day(posting.get("publishedAt")))

    def listed(self, at, item, now):
        job_id = str(item["id"])
        found = self.read({"jobs": [item]}, job_id, now)  # the single-posting reader, given a board of one
        url = self.posting_url(at, job_id)
        return to_posting(url, found) if isinstance(found, Read) and found.listed and url else None


class Lever(JobSystem):
    name = "Lever"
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
        return Read(posting["text"], None, "\n\n".join(p for p in body if p), meta, posted=posted_day(posting.get("createdAt")))

    def items(self, data):
        return data  # Lever answers with the list itself


class Subdomain(JobSystem):
    """A job system that gives each company its own subdomain. Many companies also show the same jobs on a domain of their
    own (`careers.acme.com`), which names neither the system nor the company there, so only the subdomain is known."""

    domain = ""

    def owns(self, host):
        name, _, domain = host.partition(".")
        return domain == self.domain and name not in ("www", "app", "api") and bool(re.fullmatch(r"[a-z0-9-]+", name))

    def company(self, host: str) -> str:
        return host.partition(".")[0]


class Recruitee(Subdomain):
    name = "Recruitee"
    domain = "recruitee.com"

    def posting(self, host, path):
        m = re.fullmatch(r"(?:/l/[A-Za-z-]+)?/o/([^/]+)(?:/c/new)?/?", path)  # a link can name a language
        if m and safe(m[1]):
            return PostingAt(f"https://{host}/api/offers/{m[1]}", m[1], f"recruitee:{host}/{m[1]}".lower())
        return None

    def board(self, host, path, query):
        return BoardAt(f"https://{host}", f"https://{host}/api/offers/", self.company(host))

    def read(self, data, job_id, now):
        offer = data["offer"]
        if offer.get("status", "published") != "published":
            return Unreadable("Recruitee doesn't mark this posting as published.")
        first = offer.get("location") or _place(offer.get("city"), offer.get("country"))
        others = [_place(p.get("city") or p.get("name"), p.get("country")) for p in offer.get("locations") or []
                  if isinstance(p, dict) and p.get("city") != offer.get("city")]
        model = next((WORK_MODELS[k] for k, flag in (("remote", "remote"), ("hybrid", "hybrid"), ("onsite", "on_site"))
                      if offer.get(flag) is True), None)
        meta = {"Location": first, "Additional locations": _others(others, first), "Team": offer.get("department"),
                "Type": _words(offer.get("employment_type_code")), "Work model": model}
        return Read(offer["title"], offer.get("company_name"), _sections(("", offer.get("description")), ("Requirements", offer.get("requirements"))), meta,
                    posted=posted_day(offer.get("published_at")))

    def items(self, data):
        return data["offers"]

    def listed(self, at, item, now):
        found = self.read({"offer": item}, "", now)
        url = f"{at.link}/o/{item['slug']}" if safe(item["slug"]) else None
        return to_posting(url, found) if isinstance(found, Read) and url else None


class Teamtailor(Subdomain):
    """Teamtailor has no public address for one posting: each company has a feed of all its postings."""

    name = "Teamtailor"
    domain = "teamtailor.com"
    board_word = "public feed"
    paged = True
    spaces = {"tt": "https://teamtailor.com/locations"}
    models = {"fully": "Remote", "hybrid": "Hybrid", "onsite": "On-site", "temporary": "Temporarily remote"}

    def posting(self, host, path):
        # A link can name a language before it, and the application form or one advert of the job after it.
        m = re.fullmatch(r"(?:/[a-z]{2}(?:-[A-Za-z]{2,4})?)?/jobs/([0-9]+)(?:-[^/]*)?(?:/applications/new|/[0-9a-f-]{36})?/?", path)
        if m is None:
            return None
        return PostingAt(self._feed(host, 0), m[1], f"teamtailor:{m[1]}", page_url=f"https://{host}/jobs/{m[1]}")

    def _feed(self, host: str, offset: int) -> str:
        return f"https://{host}/jobs.rss?per_page=100&offset={offset}"

    def board(self, host, path, query):
        return BoardAt(f"https://{host}", self._feed(host, 0), self.company(host))

    def page(self, at, offset):
        return self._feed(at.link.removeprefix("https://"), offset), None

    def next_posting_page(self, at, data, page):
        return at.api_url.replace("offset=0", f"offset={page * 100}") if len(data["jobs"]) >= 100 else None

    def refused(self, status, body):
        return Unreadable("This company has no public feed on Teamtailor at this address.") if status in (404, 410) else None

    def parse(self, body):
        text = body.decode("utf-8")
        # Nothing but the XML line may come first: a document type can define text that grows without end.
        if not re.match(r"\s*(?:<\?xml\s[^<>]*\?>\s*)?<rss[\s>]", text):
            raise ValueError("not a feed")
        try:
            channel = ET.fromstring(text).find("channel")
        except ET.ParseError as e:
            raise ValueError(str(e)) from e
        if channel is None:
            raise ValueError("not a feed")
        return {"company": channel.findtext("title"), "jobs": [self._job(item, channel.findtext("title")) for item in channel.iter("item")]}

    def _job(self, item, company: str | None) -> dict:
        link = re.search(r"/jobs/(([0-9]+)(?:-[^/?#]*)?)(?:[?#]|$)", item.findtext("link") or "")
        places = [_place(p.findtext("tt:city", None, self.spaces) or p.findtext("tt:name", None, self.spaces),
                         p.findtext("tt:country", None, self.spaces)) for p in item.iterfind("tt:locations/tt:location", self.spaces)]
        return {"id": link[2] if link else None, "slug": link[1] if link else "", "company": company, "places": [p for p in places if p],
                "title": item.findtext("title"), "description": item.findtext("description") or "",
                "team": item.findtext("tt:department", None, self.spaces), "model": self.models.get(item.findtext("remoteStatus") or ""),
                "posted": posted_day(item.findtext("pubDate"))}

    def read(self, data, job_id, now):
        job = next((j for j in data["jobs"] if j["id"] == job_id), None)
        if job is None:
            return NotOnBoard("The company's Teamtailor feed doesn't list this posting.")
        first = next(iter(job["places"]), None)
        meta = {"Location": first, "Additional locations": _others(job["places"], first), "Team": job["team"], "Work model": job["model"]}
        return Read(job["title"], job["company"], html_to_text(job["description"]), meta, posted=job["posted"])

    def listed(self, at, item, now):
        found = self.read({"jobs": [item]}, item["id"], now)
        # A title's letters can be in any alphabet: then the id alone is the link.
        slug = item["slug"] if safe(item["slug"]) else item["id"]
        return to_posting(f"{at.link}/jobs/{slug}", found) if item["id"] and isinstance(found, Read) else None


class Workable(JobSystem):
    name = "Workable"
    models = {"on_site": "On-site", "hybrid": "Hybrid", "remote": "Remote"}
    types = {"full": "Full-time", "part": "Part-time"}

    def owns(self, host):
        return host == "apply.workable.com"

    def posting(self, host, path):
        m = re.fullmatch(r"(?:/([^/]+))?/j/([A-Za-z0-9]+)(?:/apply)?/?", path)
        if m is None or m[1] and not safe(m[1]):
            return None
        api, problem = f"https://{host}/api/v2/accounts/{m[1]}/jobs/{m[2]}", None
        if not m[1]:
            problem = "This short Workable link doesn't name the company. Open it in a browser and use the address it leads to; otherwise:"
        return PostingAt(api, m[2], f"workable:{m[2]}".lower(), problem=problem)

    def board(self, host, path, query):
        name = "" if _first(path) == "j" else _first(path)
        return BoardAt(f"https://{host}/{name}", f"https://{host}/api/v1/widget/accounts/{name}?details=true", name)

    def read(self, posting, job_id, now):
        if posting["state"] != "published":
            return Unreadable("Workable doesn't mark this posting as published.")
        places = [_place(p.get("city"), p.get("region"), p.get("country"))
                  for p in [posting.get("location"), *(posting.get("locations") or [])] if isinstance(p, dict)]
        first = next(iter(places), None)
        meta = {"Location": first, "Additional locations": _others(places, first), "Team": _joined(posting.get("department")),
                "Type": self.types.get(posting.get("type")) or _words(posting.get("type")),
                "Work model": self.models.get(posting.get("workplace"))}
        text = _sections(("", posting.get("description")), ("Requirements", posting.get("requirements")), ("Benefits", posting.get("benefits")))
        return Read(posting["title"], None, text, meta)

    def items(self, data):
        """Workable lists a job once for each of its places: here each job is listed once, with all its places."""
        if not isinstance(data["jobs"], list):
            raise TypeError("not a list of postings")
        jobs: dict[str, dict] = {}
        for item in data["jobs"]:
            if isinstance(item, dict) and isinstance(item.get("shortcode"), str):
                job = jobs.setdefault(item["shortcode"], {**item, "company": data.get("name"), "places": []})
                job["places"].append(_place(item.get("city"), item.get("state"), item.get("country")))
        return list(jobs.values())

    def listed(self, at, item, now):
        first = item["places"][0]
        meta = {"Location": first, "Additional locations": _others(item["places"], first), "Team": item.get("department"),
                "Type": item.get("employment_type"), "Work model": "Remote" if item.get("telecommuting") is True else None}
        url = f"{at.link}/j/{item['shortcode']}" if safe(item["shortcode"]) else None
        found = Read(item["title"], item["company"], _sections(("", item.get("description"))), meta,
                     posted=posted_day(item.get("published_on") or item.get("created_at")))
        return to_posting(url, found) if url else None


class SmartRecruiters(JobSystem):
    """Its board gives no descriptions, and answers "no postings" for a company it doesn't have."""

    name = "SmartRecruiters"
    paged = True
    empty_is_unknown = True
    api = "https://api.smartrecruiters.com/v1/companies"
    sections = ("companyDescription", "jobDescription", "qualifications", "additionalInformation")

    def owns(self, host):
        return host in ("jobs.smartrecruiters.com", "careers.smartrecruiters.com")

    def posting(self, host, path):
        m = re.fullmatch(r"/([^/]+)/([0-9]+)(?:-[^/]*)?/?", path)
        if m and safe(m[1]):
            return PostingAt(f"{self.api}/{m[1]}/postings/{m[2]}", m[2], f"smartrecruiters:{m[2]}")
        return None

    def board(self, host, path, query):
        name = _first(path)
        return BoardAt(f"https://jobs.smartrecruiters.com/{name}", f"{self.api}/{name}/postings", name)

    def page(self, at, offset):
        return f"{at.api_url}?limit=100&offset={offset}", None

    def refused(self, status, body):
        if status in (400, 404, 410):  # not proof that the posting is closed
            return Unreadable("SmartRecruiters' API doesn't have this posting: it may have been taken down, or the link is wrong.")
        return None

    def read(self, posting, job_id, now):
        if str(posting["id"]) != job_id or not isinstance(posting.get("active"), bool):
            return Unreadable("SmartRecruiters doesn't say whether this posting is open.")
        if not posting["active"]:
            return Closed("SmartRecruiters marks this posting as no longer active.")
        parts = [posting["jobAd"]["sections"].get(key) or {} for key in self.sections]
        return self._found(posting, _sections(*((clean(part.get("title")), part.get("text")) for part in parts)))

    def _found(self, posting, text: str) -> Read:
        place = posting.get("location") or {}
        full = place.get("fullLocation") or _place(place.get("city"), place.get("region"))
        meta = {"Location": re.sub(r"(?:\s*,)+", ",", full) if full else None,  # a missing region leaves `Lisbon, , Portugal`
                "Team": (posting.get("department") or {}).get("label"), "Type": (posting.get("typeOfEmployment") or {}).get("label"),
                "Work model": next((WORK_MODELS[k] for k in ("remote", "hybrid") if place.get(k) is True), None)}
        return Read(posting["name"], (posting.get("company") or {}).get("name"), text, meta, posted=posted_day(posting.get("releasedDate")))

    def items(self, data):
        return data["content"]

    def total(self, data):
        return data.get("totalFound")

    def listed(self, at, item, now):
        job_id = str(item["id"])
        return to_posting(f"{at.link}/{job_id}", self._found(item, "")) if re.fullmatch(r"[0-9]+", job_id) else None


class Workday(JobSystem):
    """Each company has its own site under its own host. A board comes 20 postings at a time, newest first, without their
    descriptions, and Workday stops counting at 2,000. It refuses a robot that asks more than about three times a minute
    (measured on 2026-12-18), so only the newest 100 are read: jobfarming never poses as a browser to get more."""

    name = "Workday"
    paged = True
    max_pages = 5
    seconds_between = 20.0
    _host = re.compile(r"([a-z0-9_-]+)\.wd[a-z0-9-]*\.myworkdayjobs\.com")
    _site = re.compile(r"/(?:[a-z]{2}-[A-Z]{2}(?:/|$))?([^/]*)(.*)")  # an optional language, the site, the rest
    _segment = re.compile(rf"(?:[A-Za-z0-9._~,()'&+-]|{_ESCAPED})+")  # a place or title can hold punctuation

    def owns(self, host):
        return bool(self._host.fullmatch(host))

    def _board(self, host: str, path: str) -> tuple[str, str, str, str]:
        tenant = self._host.fullmatch(host)[1]
        site, rest = self._site.fullmatch(path or "/").groups()
        return tenant, site, f"https://{host}/wday/cxs/{tenant}/{site}", rest

    def posting(self, host, path):
        if "\n" in path:
            return None
        tenant, site, api, rest = self._board(host, path)
        m = re.fullmatch(r"/(?:job|details)/(.+?)(?:/apply(?:/.*)?)?/?", rest)
        if m is None or site == "wday" or not safe(site) or not self._safe_path(m[1]):
            return None
        last = m[1].rsplit("/", 1)[-1]  # the place before it can be left out of a link
        return PostingAt(f"{api}/job/{m[1]}", last, f"workday:{tenant}/{site}/{last}".lower())

    def _safe_path(self, path: str) -> bool:
        return all(self._segment.fullmatch(part) and ".." not in part for part in path.split("/"))

    def board(self, host, path, query):
        tenant, site, api, _ = self._board(host, path)
        if site and (site == "wday" or not safe(site)):
            return None
        return BoardAt(f"https://{host}/{site}", f"{api}/jobs", tenant if site else "")

    def page(self, at, offset):
        return at.api_url, json.dumps({"appliedFacets": {}, "limit": 20, "offset": offset, "searchText": ""}).encode()

    def refused(self, status, body):
        try:
            error = json.loads(body)
            code, message = error["errorCode"], str(error.get("message"))
        except (ValueError, KeyError, TypeError, AttributeError):  # a page that blocks robots, say: no verdict
            return None
        if status == 404 and code == "S21" and "Job_Posting_Anchor_ID" in message:  # not the site, which can be renamed
            return self.gone(status)
        if status == 403 and code == "S22":
            return Closed("Workday says this posting was withdrawn.")
        return None

    def read(self, data, job_id, now):
        job = data["jobPostingInfo"]
        if job.get("posted") is False or job.get("canApply") is False:
            return Unreadable("Workday doesn't mark this posting as open for applications.")
        meta = {"Location": job.get("location"), "Additional locations": _others(job.get("additionalLocations"), job.get("location")),
                "Type": job.get("timeType"), "Work model": job.get("remoteType")}
        return Read(job["title"], None, html_to_text(job.get("jobDescription") or ""), meta)  # it names only a legal entity

    def items(self, data):
        return data["jobPostings"]

    def total(self, data):
        return data.get("total")

    def listed(self, at, item, now):
        path = item["externalPath"]
        if not path.startswith("/job/") or not self._safe_path(path.removeprefix("/job/")):
            return None
        return to_posting(at.link + path, Read(item["title"], None, "", {"Location": item.get("locationsText")},
                                               posted=self._posted(item.get("postedOn"), now)))

    def _posted(self, label, now: datetime) -> str | None:
        """Workday says only how long ago: "Posted Today", "Posted 5 Days Ago", or "Posted 30+ Days Ago", which could be any time."""
        days = re.fullmatch(r"posted\s+(?:(today)|(yesterday)|(\d+)\s+days?\s+ago)", str(label or "").strip(), re.I)
        if days is None:
            return None
        return (now - timedelta(days=0 if days[1] else 1 if days[2] else int(days[3]))).astimezone(UTC).date().isoformat()


def _past_deadline(value, now: datetime) -> Closed | None:
    """Closed when a posting's deadline, as its job system writes it, has passed. ValueError, so Unreadable, when it isn't a time."""
    if not value:
        return None
    deadline = datetime.fromisoformat(value)
    if len(value) == len("2026-12-29"):  # a day alone: open until it is over everywhere
        over = deadline.date() < (now.astimezone(UTC) - timedelta(hours=12)).date()
        return Closed(f"Its application deadline, {value}, has passed.") if over else None
    if deadline.tzinfo is None:
        deadline = deadline.replace(tzinfo=UTC)
    return Closed(f"Its application deadline, {deadline:%Y-%m-%d %H:%M} ({deadline:%Z}), has passed.") if deadline < now else None


def _joined(value) -> str | None:
    return ", ".join(v for v in value if isinstance(v, str)) if isinstance(value, list) else value


def _place(*parts) -> str | None:
    return ", ".join(p.strip() for p in parts if isinstance(p, str) and p.strip()) or None


def _sections(*parts: tuple[str, object]) -> str:
    """The parts of a description, each with its heading and a fragment of HTML (or nothing), as one text. The heading keeps
    a part from reading as more of the one before it: the years filter goes by headings."""
    texts = [(heading, html_to_text(markup)) for heading, markup in parts if isinstance(markup, str)]
    return "\n\n".join(f"{heading}\n{text}".strip() for heading, text in texts if text)


WORK_MODELS = {"onsite": "On-site", "hybrid": "Hybrid", "remote": "Remote"}


class _BreezyPage(HTMLParser):
    """The parts of a Breezy HR posting's page that hold the posting: its title, the facts under it (each a list of the
    texts in its item, such as a location and its work model) and its description, kept as markup for html_to_text.
    Scripts, styles and hidden markup are skipped; text is read with its entities decoded, and escaped again in the
    description's markup."""

    _HIDDEN = {"script", "style", "noscript", "template"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.title, self.og_title, self.facts, self.description = None, None, {}, None
        self._skip, self._in_banner, self._in_h1 = 0, 0, False
        self._fact, self._span = None, None  # the fact item being read, and the text of its current part
        self._depth, self._parts = 0, []  # inside the description: open divs, and its markup so far

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        classes = (attrs.get("class") or "").split()
        if tag in self._HIDDEN:
            self._skip += 1
        if self._skip:
            return
        if tag == "meta" and attrs.get("property") == "og:title":
            self.og_title = attrs.get("content")
        if self._depth:
            self._parts.append(self.get_starttag_text())
            self._depth += tag == "div"
            return
        if tag == "div" and "description" in classes and self.description is None:
            self._depth = 1
        elif tag == "div" and "banner" in classes:
            self._in_banner = 1
        elif self._in_banner:
            self._in_banner += tag == "div"
            if tag == "h1" and self.title is None:
                self._in_h1, self.title = True, ""
            elif tag == "li":
                self._fact = next((name for name in ("location", "department", "type") if name in classes), None)
            elif tag == "span" and self._fact and "spacer" not in classes:
                self._span = ""

    def handle_endtag(self, tag):
        if tag in self._HIDDEN and self._skip:
            self._skip -= 1
            return
        if self._skip:
            return
        if self._depth:
            self._depth -= tag == "div"
            if self._depth:
                self._parts.append(f"</{tag}>")
            else:
                self.description = "".join(self._parts)
            return
        if self._in_banner:
            if tag == "h1":
                self._in_h1 = False
            elif tag == "span" and self._span is not None:
                if text := " ".join(self._span.split()):
                    self.facts.setdefault(self._fact, []).append(text)
                self._span = None
            elif tag == "li":
                self._fact = None
            elif tag == "div":
                self._in_banner -= 1

    def handle_data(self, data):
        if self._skip:
            return
        if self._depth:
            self._parts.append(html.escape(data, quote=False))
        elif self._in_h1:
            self.title += data
        elif self._span is not None:
            self._span += data


class Breezy(Subdomain):
    name = "Breezy HR"
    domain = "breezy.hr"

    def posting(self, host, path):
        m = re.fullmatch(r"/p/([0-9a-f]{6,32})(?:-[^/]*)?(?:/apply)?/?", path, re.IGNORECASE)
        if m and safe(path.strip("/").replace("/", "")):
            job_id = m[1].lower()
            return PostingAt(f"https://{host}/p/{job_id}", job_id, f"breezy:{self.company(host)}/{job_id}")
        return None

    def board(self, host, path, query):
        return BoardAt(f"https://{host}", f"https://{host}/json", self.company(host))

    def parse(self, body):
        text = body.decode("utf-8")
        return json.loads(text) if text.lstrip().startswith("[") else text  # a board is JSON, a posting its page

    def read(self, data, job_id, now):
        page = _BreezyPage()
        page.feed(data)
        title = " ".join((page.title or "").split())
        if not title or page.description is None:
            return Unreadable("This page isn't a Breezy HR posting.")
        company = None
        if page.og_title and page.og_title.startswith(f"{title} at "):
            company = page.og_title[len(title) + 4:]
        facts = page.facts
        location = facts.get("location") or []
        meta = {"Location": location[0] if location else None, "Team": (facts.get("department") or [None])[0],
                "Type": (facts.get("type") or [None])[0], "Work model": location[1] if len(location) > 1 else None}
        return Read(title, company, html_to_text(page.description), meta)

    def items(self, data):
        return data

    def listed(self, at, item, now):
        job_id, friendly = str(item["id"]), str(item.get("friendly_id") or "")
        if not re.fullmatch(r"[0-9a-f]{6,32}", job_id):
            return None
        url = f"{at.link}/p/{friendly}" if safe(friendly) and friendly.startswith(f"{job_id}-") else f"{at.link}/p/{job_id}"
        place = item.get("location") or {}
        meta = {"Location": place.get("name"), "Work model": "Remote" if place.get("is_remote") is True else None}
        return to_posting(url, Read(item["name"], (item.get("company") or {}).get("name"), "", meta, posted=posted_day(item.get("published_date"))))


class Gem(JobSystem):
    name = "Gem"
    api = "https://api.gem.com/job_board/v0"

    def owns(self, host):
        return host == "jobs.gem.com"

    def posting(self, host, path):
        m = re.fullmatch(r"/([^/]+)/([A-Za-z0-9_-]+)/?", path)  # an id is a number, or letters whose case matters
        if m and safe(m[1]):
            return PostingAt(f"{self.api}/{m[1]}/job_posts/{m[2]}", m[2], f"gem:{m[1].lower()}/{m[2]}")
        return None

    def board(self, host, path, query):
        name = _first(path)
        return BoardAt(f"https://{host}/{name}", f"{self.api}/{name}/job_posts/", name)

    def refused(self, status, body):
        """Gone only when Gem says the posting is: a 404 for the board means it was renamed, which says nothing of the job."""
        try:
            message = str(json.loads(body.decode("utf-8")).get("message") or "")
        except (ValueError, AttributeError):
            return None
        return self.gone(status) if status in (404, 410) and message.startswith("Job post ") else None

    def read(self, posting, job_id, now):
        teams = [d.get("name") for d in posting.get("departments") or [] if isinstance(d, dict) and d.get("name")]
        model = {"remote": WORK_MODELS["remote"], "hybrid": WORK_MODELS["hybrid"], "in_office": WORK_MODELS["onsite"]}.get(posting.get("location_type"))
        meta = {"Location": (posting.get("location") or {}).get("name"), "Team": ", ".join(teams), "Work model": model}
        return Read(posting["title"], None, html_to_text(posting.get("content") or ""), meta, posted=posted_day(posting.get("first_published_at")))

    def items(self, data):
        return data

    def posting_url(self, at, job_id):
        return f"{at.link}/{job_id}" if re.fullmatch(r"[A-Za-z0-9_-]+", job_id) else None


class BambooHR(Subdomain):
    """Its answers never name the company, and its board gives no descriptions."""

    name = "BambooHR"
    domain = "bamboohr.com"
    models = {"0": "On-site", "1": "Remote", "2": "Hybrid"}
    no_board = (302, 404)  # it sends a company it doesn't have to its own website

    def posting(self, host, path):
        m = re.fullmatch(r"/careers/([0-9]+)(?:/detail)?/?", path)
        if m is None:
            return None
        return PostingAt(f"https://{host}/careers/{m[1]}/detail", m[1], f"bamboohr:{self.company(host)}/{m[1]}")

    def board(self, host, path, query):
        return BoardAt(f"https://{host}/careers", f"https://{host}/careers/list", self.company(host))

    def read(self, data, job_id, now):
        job = data["result"]["jobOpening"]
        if job["jobOpeningStatus"] != "Open":
            return Unreadable("BambooHR doesn't say this posting is open.")
        return self._found(job, html_to_text(job.get("description") or ""))

    def _found(self, job, text: str) -> Read:
        own, listed = job.get("location") or {}, job.get("atsLocation") or {}
        places = [listed.get("city") or own.get("city"), listed.get("state") or listed.get("province") or own.get("state"),
                  listed.get("country") or own.get("addressCountry")]
        # A remote job can say "Remote" for its city and its state too: once is enough.
        meta = {"Location": _place(*dict.fromkeys(places)), "Team": job.get("departmentLabel"), "Type": job.get("employmentStatusLabel"),
                "Work model": self.models.get(str(job.get("locationType"))), "Pay": job.get("compensation")}
        return Read(job["jobOpeningName"], None, text, meta, posted=posted_day(job.get("datePosted")))

    def items(self, data):
        return data["result"]

    def listed(self, at, item, now):
        url = self.posting_url(at, str(item["id"]))
        return to_posting(url, self._found(item, "")) if url else None


class Personio(Subdomain):
    """Each company has a feed of all its postings, with the text only of those written in the language asked for, or in the
    company's own when none is. Its .com and .de addresses serve the same companies."""

    name = "Personio"
    domain = "jobs.personio.com"
    board_word = "public feed"

    def owns(self, host):
        name, _, domain = host.partition(".")
        return domain in ("jobs.personio.com", "jobs.personio.de") and bool(re.fullmatch(r"[a-z0-9-]+", name))

    def posting(self, host, path):
        m = re.fullmatch(r"/job/([0-9]+)(?:/apply)?/?", path)
        if m is None:
            return None
        link = self._link(host)  # in English first: the years filter reads no other language
        return PostingAt(f"{link}/xml?language=en", m[1], f"personio:{self.company(host)}/{m[1]}", page_url=f"{link}/job/{m[1]}")

    def _link(self, host: str) -> str:
        return f"https://{self.company(host)}.{self.domain}"

    def next_posting_page(self, at, data, page):
        return at.api_url.partition("?")[0] if page == 1 else None  # then in the company's own language

    def board(self, host, path, query):
        return BoardAt(self._link(host), f"{self._link(host)}/xml", self.company(host))

    def refused(self, status, body):
        return Unreadable("This company has no public feed on Personio at this address.") if status in (404, 410) else None

    def parse(self, body):
        text = body.decode("utf-8-sig")
        # Nothing but the XML line may come first, as for Teamtailor: a document type can define text that grows without end.
        if not re.match(r"\s*(?:<\?xml\s[^<>]*\?>\s*)?<workzag-jobs[\s/>]", text):
            raise ValueError("not a feed")
        try:
            return {"jobs": [self._job(position) for position in ET.fromstring(text).iterfind("position")]}
        except ET.ParseError as e:
            raise ValueError(str(e)) from e

    def _job(self, position) -> dict:
        offices = [position.findtext("office"), *(office.text for office in position.iterfind("additionalOffices/office"))]
        kind = [value for value in (position.findtext("employmentType"), position.findtext("schedule")) if value]
        return {"id": position.findtext("id"), "title": position.findtext("name"), "company": position.findtext("subcompany"),
                "places": [place.strip() for place in offices if place and place.strip()], "team": position.findtext("department"),
                "type": ", ".join(kind).capitalize(), "posted": posted_day(position.findtext("createdAt")),
                "text": _sections(*((clean(part.findtext("name")), part.findtext("value")) for part in position.iterfind("jobDescriptions/jobDescription")))}

    def read(self, data, job_id, now):
        job = next((j for j in data["jobs"] if j["id"] == job_id), None)
        if job is None:
            return NotOnBoard("The company's Personio feed doesn't list this posting.")
        if not job["text"]:
            return NoText("The company's Personio feed gives no text for this posting in its own language or English.")
        first = next(iter(job["places"]), None)
        meta = {"Location": first, "Additional locations": _others(job["places"], first), "Team": job["team"], "Type": job["type"]}
        return Read(job["title"], job["company"], job["text"], meta, posted=job["posted"])

    def listed(self, at, item, now):
        if not re.fullmatch(r"[0-9]+", item["id"]):
            return None
        meta = {"Location": "; ".join(dict.fromkeys(item["places"])), "Team": item["team"], "Type": item["type"]}
        return to_posting(f"{at.link}/job/{item['id']}", Read(item["title"], item["company"], item["text"], meta, posted=item["posted"]))


_UUID = r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}"


class Rippling(JobSystem):
    """Its board gives no descriptions, and lists a job once for each of its places."""

    name = "Rippling"
    api = "https://api.rippling.com/platform/api/ats/v1/board"
    language = r"(?:/[a-z]{2}(?:-[A-Za-z]{2,4})?(?=/[^/]+/jobs(?:/|$)))?"  # a link can name a language first

    def owns(self, host):
        return host == "ats.rippling.com"

    def posting(self, host, path):
        m = re.fullmatch(rf"{self.language}/([^/]+)/jobs/({_UUID})(?:/apply)?/?", path)
        if m and safe(m[1]):
            job_id = m[2].lower()
            return PostingAt(f"{self.api}/{m[1]}/jobs/{job_id}", job_id, f"rippling:{job_id}")
        return None

    def board(self, host, path, query):
        name = _first(re.sub(rf"^{self.language}", "", path))
        return BoardAt(f"https://{host}/{name}/jobs", f"{self.api}/{name}/jobs", name)

    def refused(self, status, body):
        if status in (404, 410) and b"Job Board not found" in body:  # renamed, which says nothing of the job
            return Unreadable("Rippling has no job board under the name in this link.")
        return super().refused(status, body)

    def read(self, job, job_id, now):
        if str(job["uuid"]).lower() != job_id:
            return Unreadable("Rippling answered with another posting.")
        places, about = [p for p in job.get("workLocations") or [] if isinstance(p, str)], job.get("description") or {}
        first = next(iter(places), None)
        meta = {"Location": first, "Additional locations": _others(places, first), "Team": (job.get("department") or {}).get("name"),
                "Type": (job.get("employmentType") or {}).get("id"), "Pay": self._pay(job.get("payRangeDetails") or [])}
        text = "\n\n".join(filter(None, (html_to_text(about.get(part) or "") for part in ("company", "role"))))
        return Read(job["name"], job.get("companyName"), text, meta, posted=posted_day(job.get("createdOn")))

    def _pay(self, ranges: list) -> str:
        """What the job pays, a range for each place: "60,000 to 80,000 EUR a year (Lisbon)"."""
        said = []
        for pay in ranges:
            low, high = pay.get("rangeStart"), pay.get("rangeEnd")
            amounts = list(dict.fromkeys(f"{amount:,.2f}".removesuffix(".00") for amount in (low, high) if is_number(amount)))
            if amounts and pay.get("currency"):
                only = "" if is_number(low) and is_number(high) else "from " if is_number(low) else "up to "
                per = str(pay.get("frequency") or "").lower()
                said.append(f"{only}{' to '.join(amounts)} {pay['currency']}" + (f" {'an' if per == 'hour' else 'a'} {per}" if per else "")
                            + (f" ({pay['location']})" if pay.get("location") else ""))
        return "; ".join(dict.fromkeys(said))

    def items(self, data):
        if not isinstance(data, list):
            raise TypeError("not a list of postings")
        jobs: dict = {}
        for item in data:
            if not isinstance(item, dict) or not isinstance(item.get("uuid"), str):
                continue
            jobs.setdefault(item["uuid"], {**item, "places": []})["places"].append((item.get("workLocation") or {}).get("label"))
        return list(jobs.values())

    def listed(self, at, item, now):
        if not re.fullmatch(_UUID, item["uuid"]):
            return None
        meta = {"Location": "; ".join(dict.fromkeys(p for p in item["places"] if isinstance(p, str))),
                "Team": (item.get("department") or {}).get("label")}
        return to_posting(f"{at.link}/{item['uuid'].lower()}", Read(item["name"], None, "", meta))


class Pinpoint(Subdomain):
    """Pinpoint has no public address for one posting: each company has one list of all its postings, with their text."""

    name = "Pinpoint"
    domain = "pinpointhq.com"
    parts = (("", "description"), ("key_responsibilities_header", "key_responsibilities"),
             ("skills_knowledge_expertise_header", "skills_knowledge_expertise"), ("benefits_header", "benefits"))

    def posting(self, host, path):
        m = re.fullmatch(rf"(?:/[a-z]{{2}}(?:-[A-Za-z]{{2,4}})?)?/postings/({_UUID})(?:/applications/new)?/?", path)
        if m is None:
            return None
        job_id = m[1].lower()
        return PostingAt(f"https://{host}/postings.json", job_id, f"pinpoint:{job_id}", page_url=f"https://{host}/en/postings/{job_id}")

    def board(self, host, path, query):
        return BoardAt(f"https://{host}", f"https://{host}/postings.json", self.company(host))

    def refused(self, status, body):
        return Unreadable("This company has no public job board on Pinpoint at this address.") if status in (404, 410) else None

    def items(self, data):
        return data["data"]

    def _id(self, item) -> str | None:
        """A posting's id in its link: its `id` is another number."""
        m = re.search(rf"/postings/({_UUID})$", str(item.get("path") or ""))
        return m[1].lower() if m else None

    def read(self, data, job_id, now):
        job = next((j for j in data["data"] if self._id(j) == job_id), None)
        if job is None:
            return NotOnBoard("The company's Pinpoint board doesn't list this posting.")
        deadline = job.get("deadline_at")
        if past := _past_deadline(deadline, now):
            return past
        place = job.get("location") or {}
        meta = {"Location": _place(place.get("city"), place.get("province")) or place.get("name"),
                "Team": ((job.get("job") or {}).get("department") or {}).get("name"), "Type": job.get("employment_type_text"),
                "Work model": job.get("workplace_type_text"), "Pay": job.get("compensation") if job.get("compensation_visible") is True else None,
                "Closing date": datetime.fromisoformat(deadline).date().isoformat() if deadline else None}  # the day where the employer is
        return Read(job["title"], None, _sections(*((clean(job.get(heading)), job.get(text)) for heading, text in self.parts)), meta)

    def listed(self, at, item, now):
        job_id = self._id(item)
        found = self.read({"data": [item]}, job_id, now) if job_id else None
        return to_posting(f"{at.link}/en/postings/{job_id}", found) if isinstance(found, Read) else None


SYSTEMS: list[JobSystem] = [Greenhouse(), Ashby(), Lever(), Recruitee(), Teamtailor(), Workable(), SmartRecruiters(), Workday(), Breezy(), Gem(),
                            BambooHR(), Personio(), Rippling(), Pinpoint()]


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
    """A system's code as words: Ashby's `FullTime` is `Full time`, Recruitee's `fulltime_permanent` is `Fulltime permanent`."""
    if not isinstance(value, str):
        return None
    words = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", value.strip()).replace("_", " ")
    return words[:1].upper() + words[1:].lower()


def clean(value) -> str:
    """Plain text from the API, with runs of spaces (and non-breaking spaces) made single and blank lines emptied."""
    if not isinstance(value, str):
        return ""
    text = re.sub(r" *\n *", "\n", re.sub(r"[ \t\u00a0]+", " ", value))
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def with_meta(text: str, fields: dict) -> str:
    """The posting's text under a few `Name: value` lines the description itself may not state (location, team)."""
    meta = "\n".join(f"{name}: {line}" for name, value in fields.items() if (line := one_line(value)))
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

