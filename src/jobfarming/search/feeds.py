"""Job feeds: sites that list postings from many companies (Remotive, We Work Remotely), each through its public API or RSS
feed. A scan reads the tracked feeds after the tracked companies' boards. Every posting keeps the feed's own link, as the
feeds ask, and says that its location is the feed's, since feeds often give a broader one than the employer does."""

import http.client
import json
import re
import xml.etree.ElementTree as ET
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import unquote_plus, urlsplit

from ruamel.yaml import YAML, YAMLError
from ruamel.yaml.comments import CommentedSeq

from jobfarming.basics import one_line
from jobfarming.jobs import posting_key, tells_jobs_apart, write_yaml
from jobfarming.search.fetch import CHECK_BY_HAND, Board, BoardFailure, Fetched, NotSupported, Open, Opener, TooLarge, open_board
from jobfarming.search.job_systems import Closed, Posting, Unreadable, html_to_text


class FeedError(Exception):
    """A feed that can't be tracked: the message says why and how to fix it."""


@dataclass(frozen=True)
class Item:
    """One posting as a feed gives it, before its link is checked."""
    link: object
    company: object
    role: object
    location: object
    text: object


@dataclass(frozen=True)
class Feed:
    name: str
    home: str  # the feed's site, shown to the user
    host: str  # every posting link must be on this host
    first: str  # the first request
    items: Callable[[object], list[Item]]
    next_page: Callable[[object], str | None] = lambda data: None
    rss: bool = False
    complete: bool = False  # one answer lists every posting it has: one missing from it was taken down
    lookup: Callable[[str], str | None] | None = None  # the API address of one posting, from its link's path
    holds: Callable[[object, str], bool] = lambda data, link: False  # whether a lookup's answer is that posting (link): open
    not_checked: str | None = None  # why check-open doesn't ask it about a posting, nor add-job read one from it
    open_unknown: str | None = None  # why check-open can't tell from it whether a posting is open (add-job still reads the page)
    aliases: tuple[str, ...] = ()  # other names the user may call it by


def _jobicy_lookup(path: str) -> str | None:
    found = re.fullmatch(r"/jobs/(\d+)(?:-[\w-]*)?/?", path)
    return f"https://jobicy.com/api/jobs?jobId={found[1]}" if found else None


def _himalayas_lookup(path: str) -> str | None:
    found = re.fullmatch(r"/companies/([\w-]+)/jobs/([\w-]+)/?", path)
    return f"https://himalayas.app/jobs/api/companies/{found[1]}/jobs/{found[2]}" if found else None


def _jobicy_holds(data, link: str) -> bool:
    found = re.fullmatch(r"/jobs/(\d+)(?:-[\w-]*)?/?", urlsplit(link).path)
    jobs = data.get("jobs") if isinstance(data, dict) else None
    return bool(found) and isinstance(jobs, list) and any(isinstance(j, dict) and str(j.get("id")) == found[1] for j in jobs)


def _himalayas_holds(data, link: str) -> bool:
    jobs = data.get("jobs") if isinstance(data, dict) and isinstance(data.get("jobs"), list) else [data]
    return any(isinstance(j, dict) and posting_key(link) in (posting_key(j.get("guid")), posting_key(j.get("applicationLink")))
               for j in jobs)


def _remotive(data) -> list[Item]:
    return [Item(j.get("url"), j.get("company_name"), j.get("title"), j.get("candidate_required_location"), j.get("description"))
            for j in data["jobs"]]


def _himalayas(data) -> list[Item]:
    def place(job):
        where = [str(p) for p in job.get("locationRestrictions") or [] if isinstance(p, str)]
        return ", ".join(where) or "Anywhere"
    return [Item(j.get("guid"), j.get("companyName"), j.get("title"), place(j), j.get("description")) for j in data["jobs"]]


def _himalayas_next(data) -> str | None:
    cursor = data.get("nextCursor")
    return f"https://himalayas.app/jobs/api?limit=20&cursor={cursor}" if isinstance(cursor, str) and re.fullmatch(r"[A-Za-z0-9_=-]+", cursor) else None


def _remoteok(data) -> list[Item]:
    return [Item(j.get("url"), j.get("company"), j.get("position"), j.get("location"), j.get("description"))
            for j in data if isinstance(j, dict) and "position" in j]  # the first entry is its terms of use


def _jobicy(data) -> list[Item]:
    return [Item(j.get("url"), j.get("companyName"), j.get("jobTitle"), j.get("jobGeo"), j.get("jobDescription")) for j in data["jobs"]]


def _weworkremotely(channel) -> list[Item]:
    items = []
    for item in channel.iter("item"):
        company, _, role = (item.findtext("title") or "").partition(": ")  # "Company: Role"
        items.append(Item(item.findtext("link"), company, role, item.findtext("region"), item.findtext("description")))
    return items


def _workingnomads(data) -> list[Item]:
    return [Item(j.get("url"), j.get("company_name"), j.get("title"), j.get("location"), j.get("description")) for j in data]


HN_SEARCH = "https://hn.algolia.com/api/v1/search_by_date?tags=story,author_whoishiring&hitsPerPage=10"


def _hn_next(data) -> str | None:
    """From the whoishiring account's newest stories, the newest "Who is hiring?" thread; nothing after the thread."""
    hits = data.get("hits") if isinstance(data, dict) else None
    if not isinstance(hits, list):
        return None
    thread = next((h for h in hits if isinstance(h, dict) and str(h.get("title", "")).lower().startswith("ask hn: who is hiring")), None)
    found = str(thread.get("objectID", "")) if thread else ""
    return f"https://hn.algolia.com/api/v1/items/{found}" if found.isdigit() else None


def _hackernews(data) -> list[Item]:
    """Each top comment of the thread that opens with the usual `Company | Role | Location | ...` line (replies and
    other comments are not postings)."""
    if not isinstance(data, dict) or "children" not in data:
        return []  # the search for the thread
    items = []
    for c in data["children"]:
        if not isinstance(c, dict) or not isinstance(c.get("text"), str):
            continue
        first = re.split(r"<p>|\n", c["text"], maxsplit=1)[0]
        parts = [p.strip() for p in html_to_text(first).split("|")]
        if len(parts) < 3 or not parts[0] or not parts[1]:
            continue
        items.append(Item(f"https://news.ycombinator.com/item?id={c.get('id')}", parts[0], parts[1], parts[2], c["text"]))
    return items


FEEDS: dict[str, Feed] = {
    "remotive": Feed("Remotive", "https://remotive.com", "remotive.com", "https://remotive.com/api/remote-jobs", _remotive,
                     complete=True,  # "all active remote job listings", its API says; the others list a window or their newest
                     not_checked="Remotive asks that its listing be read only a few times a day, which scans use"),
    "himalayas": Feed("Himalayas", "https://himalayas.app", "himalayas.app", "https://himalayas.app/jobs/api?limit=20", _himalayas,
                      _himalayas_next, lookup=_himalayas_lookup, holds=_himalayas_holds),
    "remoteok": Feed("RemoteOK", "https://remoteok.com", "remoteok.com", "https://remoteok.com/api", _remoteok),
    "jobicy": Feed("Jobicy", "https://jobicy.com", "jobicy.com", "https://jobicy.com/api/jobs?count=100", _jobicy,
                   lookup=_jobicy_lookup, holds=_jobicy_holds),
    "weworkremotely": Feed("We Work Remotely", "https://weworkremotely.com", "weworkremotely.com",
                           "https://weworkremotely.com/remote-jobs.rss", _weworkremotely, rss=True),
    "workingnomads": Feed("Working Nomads", "https://www.workingnomads.com", "workingnomads.com",
                          "https://www.workingnomads.com/api/exposed_jobs/", _workingnomads),
    "hackernews": Feed("Hacker News", "https://news.ycombinator.com", "news.ycombinator.com", HN_SEARCH, _hackernews, _hn_next,
                       open_unknown="A Hacker News posting is a comment in a monthly thread, which says nothing about whether the "
                                   "job is still open",
                       aliases=("hn", "hnwhoishiring", "whoishiring", "askhnwhoishiring", "hackernewswhoishiring", "ycombinator")),
}
MAX_PAGES = 5  # of a feed that comes in pages: its newest postings, since it may list a hundred thousand


def feed_id(name: str) -> str | None:
    """The feed a name means, in any spelling: `We Work Remotely`, `weworkremotely`, `REMOTIVE`."""
    key = re.sub(r"[^a-z0-9]", "", str(name).lower())
    return next((fid for fid, feed in FEEDS.items() if key in (fid, re.sub(r"[^a-z0-9]", "", feed.name.lower()), *feed.aliases)), None)


def feed_names() -> str:
    return ", ".join(feed.name for feed in FEEDS.values())


def _link(feed: Feed, link) -> str | None:
    """A posting's link, only if it is a plain https or http address on the feed's own site: a feed can't put a link to
    anywhere else in the pipeline. Its tracking parameters (`utm_source`, `ref=rss`) are left out, the rest kept as written."""
    if not isinstance(link, str) or link != link.strip() or any(c.isspace() for c in link):
        return None
    try:
        parts = urlsplit(link)
        host, port = (parts.hostname or "").lower(), parts.port
    except ValueError:  # "https://[bad", a port of 99999: no link at all
        return None
    if parts.scheme.lower() not in ("https", "http") or parts.username or parts.password or port or \
            host not in (feed.host, f"www.{feed.host}") or one_line(link) != link:
        return None
    kept = [piece for piece in parts.query.split("&") if piece and tells_jobs_apart(*unquote_plus(piece).partition("=")[::2])]
    return parts._replace(scheme="https", netloc=host, query="&".join(kept)).geturl()  # without tracking, such as utm_source


def _parse(feed: Feed, body: bytes):
    text = body.decode("utf-8")
    if not feed.rss:
        return json.loads(text)
    # Nothing but the XML line may come first: a document type can define text that grows without end.
    if not re.match(r"\s*(?:<\?xml\s[^<>]*\?>\s*)?<rss[\s>]", text):
        raise ValueError("not a feed")
    try:
        channel = ET.fromstring(text).find("channel")
    except ET.ParseError as e:
        raise ValueError(str(e)) from e
    if channel is None:
        raise ValueError("not a feed")
    return channel


def _ask(feed: Feed, url: str, opener: Opener):
    """One answer of a feed, parsed into its items, or why there is none."""
    name = feed.name
    try:
        status, body = opener(url)
    except (OSError, http.client.HTTPException) as e:
        if isinstance(e, TooLarge):
            return BoardFailure(f"{name}'s answer is larger than jobfarming reads at once ({e}). Run this again later.")
        return BoardFailure(f"Couldn't reach {name} ({e or type(e).__name__}). Check the internet connection, then run this again.")
    if status != 200:
        return BoardFailure(f"{name} answered HTTP {status} instead of its postings. Run this again later.")
    try:
        data = _parse(feed, body)
        items = feed.items(data)
        return data, items
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
        return BoardFailure(f"{name}'s answer isn't a list of postings jobfarming can read. Its format may have changed: open "
                            f"{feed.home} to look through it.")


def read_feed(fid: str, opener: Opener | None = None) -> Board | BoardFailure:
    """The postings on a job feed, each with its company's name, or why it can't be read."""
    feed = FEEDS[fid]
    postings: dict[str, Posting] = {}
    url, partial = feed.first, None
    for page in range(MAX_PAGES):
        answer = _ask(feed, url, opener or open_board)
        if isinstance(answer, BoardFailure):
            if page == 0:
                return answer
            partial = f"Read the newest {len(postings)} postings, then: {answer.message}"
            break
        data, items = answer
        for item in items:
            if posting := _posting(feed, item):
                postings.setdefault(posting.url, posting)
        url = feed.next_page(data)
        if url is None:
            break
    else:
        partial = f"Read the newest {MAX_PAGES * 20} postings; {feed.name} lists more."
    return Board(feed.home, list(postings.values()), feed.name, partial, len(postings))


def _posting(feed: Feed, item: Item) -> Posting | None:
    link, company, role = _link(feed, item.link), one_line(item.company), one_line(item.role)
    if not (link and company and role):
        return None
    location = one_line(item.location) or None
    text = html_to_text(item.text) if isinstance(item.text, str) else ""
    where = f"Location (as {feed.name} gives it, often too broad): {location}\n\n" if location else ""
    return Posting(link, role, company, location, where + text)


PASTE = "Paste the posting's text instead."


def gives_postings(url: str) -> bool:
    """Whether fetch_posting can ask this link's feed about the one posting it names."""
    feed = next((feed for feed in FEEDS.values() if _link(feed, url)), None)
    return bool(feed and feed.lookup and not feed.not_checked and feed.lookup(urlsplit(_link(feed, url)).path))


def fetch_posting(url: str, opener: Opener) -> Fetched | Closed | NotSupported | Unreadable | None:
    """Read one posting on a job feed whose API gives one posting (Himalayas, whose pages a browser check guards, and
    Jobicy), for add-job; None for a link on no feed jobfarming reads, or on a feed whose API can't (its page is read).
    Remotive isn't asked: scans use its few reads a day."""
    feed = next((feed for feed in FEEDS.values() if _link(feed, url)), None)
    if feed is None:
        return None
    link, name = _link(feed, url), feed.name
    if feed.not_checked:
        return NotSupported(f"{feed.not_checked}. {PASTE}")
    address = feed.lookup(urlsplit(link).path) if feed.lookup else None
    if address is None:
        return None if not feed.lookup else Unreadable(f"This isn't a link to one {name} posting. {PASTE}")
    try:
        status, body = opener(address)
    except (OSError, http.client.HTTPException) as e:
        return Unreadable(f"Couldn't reach {name} ({e or type(e).__name__}). If the internet connection is down, connect and run "
                          f"this again; otherwise: {PASTE}")
    if status == 410:
        return Closed(f"{name} no longer lists this posting: it expired or was taken down. Check the link; if the posting is "
                      f"still open, paste its text instead.")
    if status != 200:
        return Unreadable(f"{name} answered HTTP {status} instead of the posting. {PASTE}")
    try:
        data = json.loads(body.decode("utf-8"))
        jobs = data["jobs"] if isinstance(data, dict) and isinstance(data.get("jobs"), list) else [data]
        posting = next((p for job in jobs if isinstance(job, dict) and feed.holds({"jobs": [job]}, link)
                        for item in feed.items({"jobs": [job]}) if (p := _posting(feed, item))), None)
    except (ValueError, UnicodeDecodeError, RecursionError, KeyError, TypeError, AttributeError):
        posting = None
    text = posting.description.partition("\n\n")[2] if posting and posting.description.startswith("Location (as ") else \
        posting.description if posting else ""
    if posting is None or not text.strip():  # the feed's location line alone is no posting
        return Unreadable(f"{name}'s answer doesn't hold this posting: it may have expired, or the link is wrong. {PASTE}")
    return Fetched(posting.role, posting.company, posting.description, name)


def check_posting(url: str, opener: Opener) -> Open | Closed | Unreadable | None:
    """Whether a posting on a job feed is still open, for check-open; None for a link on no feed jobfarming reads. Jobicy
    and Himalayas are asked about the posting itself: open only when their answer holds it. RemoteOK, We Work Remotely and Working Nomads list only their newest
    postings, so one listed is open and one missing has no verdict. Remotive isn't asked: scans use its few reads a day."""
    feed = next((feed for feed in FEEDS.values() if _link(feed, url)), None)
    if feed is None:
        return None
    link, name = _link(feed, url), feed.name
    if feed.not_checked or feed.open_unknown:
        return Unreadable(f"{feed.not_checked or feed.open_unknown}. {CHECK_BY_HAND}")
    if feed.lookup:
        address = feed.lookup(urlsplit(link).path)
        if address is None:
            return Unreadable(f"This isn't a link to one {name} posting. {CHECK_BY_HAND}")
        try:
            status, body = opener(address)
        except (OSError, http.client.HTTPException) as e:
            return Unreadable(f"Couldn't reach {name} ({e or type(e).__name__}). If the internet connection is down, connect and run this "
                              f"again; otherwise: {CHECK_BY_HAND}")
        if status == 200:
            try:
                if feed.holds(json.loads(body.decode("utf-8")), link):
                    return Open()
            except (ValueError, UnicodeDecodeError, RecursionError):
                pass
            return Unreadable(f"{name}'s answer doesn't hold this posting: it may have expired, or the link is wrong. {CHECK_BY_HAND}")
        if status == 410:
            return Closed(f"{name} no longer lists this posting: it expired or was taken down.")
        return Unreadable(f"{name} answered HTTP {status} instead of the posting. {CHECK_BY_HAND}")
    answer = _ask(feed, feed.first, opener)
    if isinstance(answer, BoardFailure):
        return Unreadable(f"{answer.message} Or: {CHECK_BY_HAND}")
    listed = {posting_key(posting.url) for item in answer[1] if (posting := _posting(feed, item))}
    if posting_key(link) in listed:
        return Open()
    return Unreadable(f"{name} lists only its newest postings, and this one isn't among them: it may be older and still open, or "
                      f"taken down. {CHECK_BY_HAND}")


# Tracking feeds: data/feeds.yaml, a list of feed names.

FEEDS_HEADER = ("Job feeds `jobfarming scan` reads after the companies' boards: sites that list postings from many companies. "
                "Add one with `jobfarming add-feed <name>`; to stop reading one, delete its line.")


def feeds_file(root: Path) -> Path:
    return Path(root) / "data" / "feeds.yaml"


def load_feeds(root: Path) -> list:
    """The tracked feeds' entries, as written: a scan names any it doesn't know."""
    path = feeds_file(root)
    if not path.exists():
        return []
    try:
        entries = YAML().load(path.read_text(encoding="utf-8-sig"))
    except (YAMLError, ValueError, UnicodeDecodeError) as e:
        raise FeedError(f"data/feeds.yaml can't be read ({one_line(str(e))[:200]}). Write one feed name per line, like `- remotive`.") from e
    if entries is None:
        return []
    if not isinstance(entries, list):
        raise FeedError("data/feeds.yaml should be a list of feed names, one per line, like `- remotive`.")
    return entries


def add_feed(root: Path, name: str) -> tuple[str, bool]:
    """Track a feed by its name, in any spelling. Returns its id, and whether it was added (False: already tracked)."""
    fid = feed_id(name)
    if fid is None:
        raise FeedError(f"`{one_line(name)}` isn't a job feed jobfarming reads. It reads {feed_names()}.")
    entries = load_feeds(root)
    if any(feed_id(e) == fid for e in entries if isinstance(e, str)):
        return fid, False
    if not entries:
        entries = CommentedSeq()
        entries.yaml_set_start_comment(FEEDS_HEADER)
    entries.append(fid)
    write_yaml(feeds_file(root), entries)
    return fid, True
