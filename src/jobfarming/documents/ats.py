"""Will an applicant tracking system read a CV page as it is meant (eight weighted checks,
out of 100, graded A to F), and does the CV carry the job's own words for each requirement the profile backs. It reads
the page only; a requirement with no evidence is a gap, never a keyword to add."""

import re
from dataclasses import dataclass
from html.parser import HTMLParser

PASS_SCORE = 70
HEADINGS = {"Experience": ("experience", "employment", "work history", "career"), "Education": ("education",),
            "Skills": ("skills", "competencies", "expertise", "tools")}
SAFE_FONTS = {"arial", "helvetica", "calibri", "carlito", "cambria", "georgia", "times", "times new roman", "garamond", "verdana",
              "tahoma", "segoe ui", "system-ui", "-apple-system", "sans-serif", "serif", "liberation sans", "liberation serif",
              "dejavu sans", "roboto", "open sans", "lato", "inter", "noto sans", "source sans pro", "trebuchet ms", "book antiqua"}
DATE_RANGE = re.compile(r"\b(?:19|20)\d\d\s*[-–]\s*(?:(?:19|20)\d\d|present|now)\b", re.I)
HIDDEN = re.compile(r"display\s*:\s*none|visibility\s*:\s*hidden|font-size\s*:\s*0(?![.\d])|opacity\s*:\s*0(?![.\d])", re.I)
COLUMNS = re.compile(r"column-count\s*:\s*[2-9]|columns\s*:\s*[2-9]|grid-template-columns\s*:[^;}]*\s\S", re.I)


class _Page(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.text, self.headings, self.css, self.tags, self.attrs_css = [], [], [], set(), []
        self.skip = 0
        self.heading = None
        self.region = []  # open <header>/<footer>
        self.in_region = []  # text inside them

    def handle_starttag(self, tag, attrs):
        self.tags.add(tag)
        attrs = dict(attrs)
        if attrs.get("style"):
            self.attrs_css.append(attrs["style"])
        if tag in ("style", "script"):
            self.skip += 1
        if tag in ("h1", "h2", "h3", "h4"):
            self.heading = []
        if tag in ("header", "footer"):
            self.region.append(tag)
        if tag == "meta" and (attrs.get("charset", "").lower() == "utf-8" or "utf-8" in attrs.get("content", "").lower()):
            self.tags.add("utf-8")

    def handle_endtag(self, tag):
        if tag in ("style", "script"):
            self.skip = max(0, self.skip - 1)
        if tag in ("h1", "h2", "h3", "h4") and self.heading is not None:
            self.headings.append(" ".join(self.heading).strip())
            self.heading = None
        if tag in ("header", "footer") and self.region:
            self.region.pop()

    def handle_data(self, data):
        if self.skip:
            if self.lasttag == "style":
                self.css.append(data)
            return
        self.text.append(data)
        if self.heading is not None:
            self.heading.append(data)
        if self.region:
            self.in_region.append(data)


@dataclass(frozen=True)
class AtsResult:
    score: int
    grade: str
    issues: list[tuple[str, str]]  # (FAIL or WARN, what is wrong and the fix)
    text: str


def check_page(html: str, email: str | None = None) -> AtsResult:
    page = _Page()
    page.feed(html)
    text = re.sub(r"\s+", " ", " ".join(page.text)).strip()
    css = "\n".join(page.css + page.attrs_css)
    score, issues = 0, []

    def lose(level: str, why: str):
        issues.append((level, why))

    if len(text) >= 300:
        score += 15
    else:
        lose("FAIL", f"Too little text ({len(text)} characters): an ATS reads only the text, and a CV needs at least 300 characters of it.")
    headings = " | ".join(page.headings).lower()
    missing = [name for name, words in HEADINGS.items() if not any(w in headings for w in words)]
    score += 20 - 6 * len(missing) if len(missing) < 3 else 0
    if missing:
        lose("WARN", f"No {', '.join(missing)} heading: an ATS finds each part of a CV by these usual headings. Add the section, or name it so.")
    in_body = email and email.lower() in text.lower() and email.lower() not in " ".join(page.in_region).lower()
    if not email or in_body:
        score += 15
    else:
        lose("FAIL", "The email address isn't in the page's body (or only in a <header> or <footer>, which an ATS often drops).")
    if "table" in page.tags or COLUMNS.search(css):
        lose("FAIL", "It is laid out with a table or in columns: an ATS reads across them and mixes the lines up. Use one column.")
    else:
        score += 20
    if "img" in page.tags or "svg" in page.tags:
        lose("WARN", "It has an image: an ATS can't read any text in it, so keep every word as text.")
    else:
        score += 10
    fonts = {f.strip(" '\"").lower() for decl in re.findall(r"font-family\s*:\s*([^;}]+)", css, re.I) for f in decl.split(",")}
    odd = sorted(f for f in fonts if f and f not in SAFE_FONTS)
    if odd:
        lose("WARN", f"It uses fonts an ATS may not have ({', '.join(odd)}): their letters can come out garbled. Use a usual font.")
    else:
        score += 10
    if "utf-8" in page.tags:
        score += 5
    else:
        lose("WARN", 'It doesn\'t declare UTF-8 (<meta charset="utf-8">), so accented letters may come out wrong.')
    if HIDDEN.search(css):
        lose("FAIL", "It has hidden text (display:none, hidden, or size or opacity 0): an ATS reads it as keyword stuffing.")
    else:
        score += 5
    if any(len(DATE_RANGE.findall(heading)) > 1 for heading in page.headings):
        lose("WARN", "A title line has two date ranges: an ATS reads them as one job. Give each stint its own entry.")
    grade = next(g for limit, g in ((90, "A"), (80, "B"), (70, "C"), (60, "D"), (0, "F")) if score >= limit)
    return AtsResult(score, grade, issues, text)


def _plain(text: str) -> str:
    """Lowercase words, keeping the signs inside a name (`c#`, `node.js`) and dropping a sentence's full stops."""
    return re.sub(r"[^a-z0-9+#.]+|\.(?![a-z0-9])", " ", text.lower()).strip()


# Words a requirement opens with, or links its terms by, that name no skill or tool.
PLAIN_WORDS = set("""a an and or of in on with for to the at by as is are be from using via plus including
    experience experienced strong solid proven good excellent deep working hands-on knowledge understanding familiarity
    proficiency proficient ability skills skill background track record expertise exposure years year building building
    nice have must should will would plus degree""".split())


def _terms(requirement: str) -> list[str]:
    """The skills and tools a requirement names: its words written with a capital letter or a sign (`Python`, `C#`,
    `Node.js`), apart from words like Experience or Strong that open a sentence and name nothing."""
    words = re.findall(r"[A-Za-z][A-Za-z0-9+#.\-]*[A-Za-z0-9+#]|[A-Za-z]", re.sub(r"\(\s*nice\s+to\s+have\s*\)", "", requirement, flags=re.I))
    return list(dict.fromkeys(w for w in words if (any(c.isupper() for c in w) or re.search(r"[+#.]", w)) and w.lower() not in PLAIN_WORDS))


def missing_backed(report: dict, text: str, cited_text) -> list[str]:
    """Each skill or tool that a requirement of the fit report names and the profile backs, which the CV never mentions.
    A term is backed only if the profile entries its evidence cites name it (`cited_text(cites)` gives their text): the
    requirement is the job's wording, so a term it adds is a gap, never a word to put on the CV. A requirement that names
    no skill or tool (`Excellent communication`) is not checked."""
    requirements = report.get("requirements") if isinstance(report, dict) else None
    words = f" {_plain(text)} "
    found = []
    for r in requirements if isinstance(requirements, list) else []:
        if not (isinstance(r, dict) and isinstance(r.get("evidence"), dict) and isinstance(r.get("requirement"), str)):
            continue
        cites = r["evidence"].get("cites")
        backing = f" {_plain(cited_text([c for c in cites if isinstance(c, str)] if isinstance(cites, list) else []))} "
        found += [t for t in _terms(r["requirement"])
                  if f" {_plain(t)} " in backing and f" {_plain(t)} " not in words and t not in found]
    return found
