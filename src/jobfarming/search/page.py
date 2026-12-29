"""One posting's own web page, for a job system or careers site jobfarming has no reader for. Most sites describe a posting in
the page itself for search engines, as schema.org's JobPosting (JSON in a script, or marks on the page's text): that text is
the employer's, whole and word for word. A page without it gives its plain text, for Claude to take the description from.

The link can come from anyone's list of jobs, so only a public web address is opened, each redirect checked again."""

import http.client
import ipaddress
import json
import re
import socket
import time
import urllib.error
import urllib.request
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit

from jobfarming.basics import one_line
from jobfarming.search.job_systems import _place, _sections, closed_to_tools, html_to_text, web_address

USER_AGENT = "jobfarming (job description fetcher)"
TIMEOUT_SECONDS = 25  # with nothing sent
LONGEST_SECONDS = 60  # for a whole page
MAX_BYTES = 5_000_000
MOST_REDIRECTS = 4
LEAST_TEXT = 300  # characters: a shorter description is a summary, or an empty shell's
MOST_TEXT = 60_000  # of a page's plain text


class _NoRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None  # open_page follows each itself, once it is checked


def _get(url: str) -> tuple[int, bytes, str | None]:
    """One page request: its status, its body, and where a redirect leads. TimeoutError when the page takes too long in all."""
    until = time.monotonic() + LONGEST_SECONDS
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "text/html"})
    try:
        with urllib.request.build_opener(_NoRedirects).open(request, timeout=TIMEOUT_SECONDS) as answer:
            pieces, size = [], 0
            while size < MAX_BYTES and (piece := answer.read1(65536)):
                pieces.append(piece)
                size += len(piece)
                if time.monotonic() > until:
                    raise TimeoutError("the page is sent too slowly")
            return answer.status, b"".join(pieces), None
    except urllib.error.HTTPError as e:
        return e.code, b"", e.headers.get("Location")


def _public(url: str) -> bool:
    """Whether a link leads to the public internet, not to this computer or its network."""
    parts = urlsplit(url)
    if parts.username is not None or parts.port not in (None, 80, 443):
        return False
    found = socket.getaddrinfo(parts.hostname, parts.port or 443, type=socket.SOCK_STREAM)
    return bool(found) and all(_global(ipaddress.ip_address(at[4][0].split("%")[0])) for at in found)


_WRAPS_IPV4 = [ipaddress.ip_network(wide) for wide in ("64:ff9b::/96", "::/96", "::ffff:0:0/96")]  # an IPv4 address in an IPv6 one


def _global(at) -> bool:
    if at.version == 6:
        inside = at.sixtofour or next((ipaddress.ip_address(int(at) & 0xFFFFFFFF) for wide in _WRAPS_IPV4 if at in wide), None)
        if inside:
            return inside.is_global
    return at.is_global and not at.is_multicast and not getattr(at, "is_site_local", False)


def open_page(url: str) -> tuple[str, str] | None:
    """A posting's page as text, and the address it was read at, after any redirects; None when it can't be read, or leads to the
    front page of a site, as many do once a job is gone."""
    asked = url
    try:
        for _ in range(MOST_REDIRECTS + 1):
            if web_address(url) is None or closed_to_tools(url) or not _public(url):
                return None
            status, body, moved = _get(url)
            if status in (301, 302, 303, 307, 308) and moved:
                url = urljoin(url, moved)
                continue
            if status != 200 or url != asked and urlsplit(url).path in ("", "/") and not urlsplit(url).query:
                return None
            return _decoded(body), url
    except (OSError, http.client.HTTPException, ValueError):  # ValueError: a host name or port that isn't one
        return None
    return None


def leads_to(url: str) -> str | None:
    """Where a short link redirects, without opening that page; None when it doesn't."""
    try:
        status, _, moved = _get(url) if _public(url) else (0, b"", None)
    except (OSError, http.client.HTTPException, ValueError):
        return None
    return urljoin(url, moved) if status in (301, 302, 303, 307, 308) and moved else None


def _decoded(body: bytes) -> str:
    try:
        return body.decode("utf-8")
    except UnicodeDecodeError:
        said = re.search(rb"charset=[\"']?([\w-]+)", body[:5000], re.I)
        try:
            return body.decode(said[1].decode("ascii") if said else "cp1252", errors="replace")
        except LookupError:
            return body.decode("utf-8", errors="replace")


def posting_on(page: str) -> tuple[str, str | None, str, dict] | None:
    """The posting a page describes: its title, company, text, and the facts to put above it. None when the page describes none, or
    several (a list of jobs)."""
    found = _in_scripts(page) or _in_marks(page)
    if len(found) != 1:
        return None
    title, company, text, meta = found[0]
    title, company, text, meta = _whole(title), _whole(company), _whole(text), {name: _whole(value) for name, value in meta.items()}
    return (title, company, text, meta) if title and len(text) >= LEAST_TEXT else None


def _whole(text: str | None) -> str | None:
    """The text without half a character, which a site that cuts its text short can leave and no file can hold."""
    return text.encode("utf-8", "replace").decode("utf-8") if text else text


def plain_text(page: str) -> str | None:
    """All the words of a page, or None for one with too few to hold a posting (it is drawn by scripts)."""
    body = re.search(r"<body", page, re.I)
    text = _whole(html_to_text(page[body.start() if body else 0:]))
    return text[:MOST_TEXT] if len(text) >= LEAST_TEXT else None


_SCRIPT = re.compile(r"<script\b[^<>]{0,300}\bapplication/ld\+json\b[^<>]{0,300}>", re.I)
_SCRIPT_END = re.compile(r"</script", re.I)
_MORE_TEXT = (("Responsibilities", "responsibilities"), ("Requirements", "qualifications"), ("Skills", "skills"),
              ("Experience", "experienceRequirements"), ("Education", "educationRequirements"), ("Benefits", "jobBenefits"))


def _in_scripts(page: str) -> list[tuple]:
    postings = {}
    for start in _SCRIPT.finditer(page if "JobPosting" in page else ""):
        end = _SCRIPT_END.search(page, start.end())
        if end is None:
            break
        try:
            data = json.loads(page[start.end():end.start()].strip().removeprefix("<!--").removesuffix("-->"), strict=False)  # some hold bare line breaks
        except (ValueError, RecursionError):
            continue
        for item in _postings_in(data):
            title, company, text, meta = _of_item(item)
            if (title, text) not in postings:
                postings[title, text] = (title, company, text, meta)
                continue
            same = postings[title, text][3]
            if meta["Location"] and meta["Location"] not in (same["Location"] or "").split("; "):  # one posting for each of its places
                same["Location"] = "; ".join(filter(None, (same["Location"], meta["Location"])))
    return list(postings.values())


def _postings_in(data) -> list[dict]:
    items, found = [data], []
    while items and len(items) < 1000:
        item = items.pop()
        if isinstance(item, list):
            items += item
        elif isinstance(item, dict):
            kind = item.get("@type")
            if "JobPosting" in (kind if isinstance(kind, list) else [kind]):
                found.append(item)
            else:
                items += [item[key] for key in ("@graph", "mainEntity", "itemListElement", "item") if key in item]
    return found


def _of_item(item: dict) -> tuple[str, str | None, str, dict]:
    text = _sections(("", _markup(item.get("description"))))
    for heading, key in _MORE_TEXT:  # some sites split the text: each part is added unless the description holds it already
        part = _sections((heading, _markup(item.get(key))))
        if part and " ".join(part.split("\n", 1)[-1].split())[:80] not in " ".join(text.split()):
            text = f"{text}\n\n{part}"
    employer = item.get("hiringOrganization")
    company = employer.get("name") if isinstance(employer, dict) else employer
    remote = item.get("jobLocationType") == "TELECOMMUTE"
    places = _listed(item.get("jobLocation"))
    open_to = [name for area in _listed(item.get("applicantLocationRequirements")) if (name := _name(area))]
    if remote:
        location = "Remote" + (f", {'; '.join(open_to)}" if open_to else "")
    else:
        location = None
    offices = "; ".join(dict.fromkeys(place for at in places if (place := _address(at))))
    if remote and not open_to and offices:
        location = f"Remote; office: {offices}"
    until = item.get("validThrough")
    return (_text(item.get("title")), _text(company) or None, text,
            {"Location": location or offices or None, "Closing date": until[:10] if isinstance(until, str) and re.match(r"\d{4}-\d\d-\d\d", until) else None})


def _markup(value) -> str | None:
    """A description's HTML. Some sites escape it once more: with no tag of its own, it is what the escaped one says."""
    if isinstance(value, list):
        value = "".join(f"<li>{part}</li>" for part in value if isinstance(part, str))
    if not isinstance(value, str):
        return None
    if not re.search(r"<\w", value):
        if re.search(r"&lt;/?\w+", value):
            import html
            return html.unescape(value)
        return value.replace("\r\n", "\n").replace("\n", "<br>")  # plain text: its lines are lines
    return value


def _text(value) -> str:
    return one_line(html_to_text(value)) if isinstance(value, str) else ""


def _listed(value) -> list:
    return value if isinstance(value, list) else [] if value is None else [value]


def _name(value) -> str | None:
    return _text(value.get("name") if isinstance(value, dict) else value) or None


def _address(place) -> str | None:
    at = place.get("address", place) if isinstance(place, dict) else place
    if not isinstance(at, dict):
        return _text(at) or None
    parts = [_name(at.get(key)) for key in ("addressLocality", "addressRegion", "addressCountry")]
    return _place(*dict.fromkeys(part for part in parts if part)) or _name(at.get("streetAddress"))


_VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}
_DEEPEST = 100  # tags open at once: a page nested deeper is no posting's, and slow to read
_KEPT = {"title", "description", "hiringOrganization", "name", "addressLocality", "addressRegion", "addressCountry", "streetAddress"}


class _Marks(HTMLParser):
    """The JobPosting a page marks on its own text (`itemprop="description"`): the markup of each part."""

    def __init__(self):
        super().__init__(convert_charrefs=False)
        self.postings, self.parts, self.open = 0, {}, []  # open: (tag, the part it holds, if any)

    def _keep(self, markup: str):
        for _, name in self.open:
            if name:
                self.parts[name][-1].append(markup)

    def handle_starttag(self, tag, attrs):
        given = {key: value or "" for key, value in attrs}
        self.postings += given.get("itemtype", "").rstrip("/").endswith("schema.org/JobPosting")
        self._keep(self.get_starttag_text())
        name = given.get("itemprop") if self.postings and given.get("itemprop") in _KEPT else None
        if name and "content" in given:
            self.parts.setdefault(name, []).append([given["content"]])
            name = None
        elif name and (tag in _VOID or any(held == name for _, held in self.open)):
            name = None
        elif name:
            self.parts.setdefault(name, []).append([])
        if tag not in _VOID and len(self.open) < _DEEPEST:
            self.open.append((tag, name))

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in _VOID:
            self.handle_endtag(tag)

    def handle_endtag(self, tag):
        at = next((n for n in range(len(self.open) - 1, -1, -1) if self.open[n][0] == tag), None)
        if at is None:
            return
        del self.open[at:]
        self._keep(f"</{tag}>")

    def handle_data(self, data):
        self._keep(data)

    def handle_entityref(self, name):
        self._keep(f"&{name};")

    def handle_charref(self, name):
        self._keep(f"&#{name};")


def _in_marks(page: str) -> list[tuple]:
    if "schema.org/JobPosting" not in page:
        return []
    marks = _Marks()
    try:
        marks.feed(page)
    except AssertionError:  # html.parser's answer to a mark it can't make out, such as <![foo bar]>
        return []
    marks.parts = {name: ["".join(pieces) for pieces in parts] for name, parts in marks.parts.items()}
    if marks.postings != 1 or not marks.parts.get("description"):
        return []
    first = {name: next((text for part in parts if (text := _text(part))), None) for name, parts in marks.parts.items()}
    address = _place(first.get("addressLocality"), first.get("addressRegion"), first.get("addressCountry")) or first.get("streetAddress")
    text = "\n\n".join(text for part in marks.parts["description"] if (text := html_to_text(part)))
    return [(first.get("title") or "", first.get("hiringOrganization") or None, text, {"Location": address})]
