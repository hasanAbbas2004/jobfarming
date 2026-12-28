"""Renderer: turn a checked document into what the user delivers: a self-contained, ATS-safe HTML page, or plain text."""

import re
from html import escape
from pathlib import Path

from jobfarming.profile import Contact
from jobfarming.search import web_address

TEMPLATES = Path(__file__).parents[1] / "templates"
CV_TEMPLATES = {"standard": "cv.css", "classic": "cv-classic.css"}  # by the name `cv_template` in preferences gives


def _text(line) -> str:
    """The escaped text of a line (`{"text": ..., "cites": [...]}`), or of a plain string such as a heading."""
    if isinstance(line, dict):
        line = line.get("text", "")
    return escape(str(line or ""))


BARE_DOMAIN = re.compile(r"^(www\.)?[a-z0-9-]+(\.[a-z0-9-]+)*\.[a-z]{2,}(/\S*)?$", re.IGNORECASE)


def _link(label: str, url: str) -> str:
    if BARE_DOMAIN.match(url):  # printed on the CV as linkedin.com/in/maya: still a web address
        url = f"https://{url}"
    if url.startswith(("https://", "http://", "mailto:")):
        return f'<a href="{escape(url)}">{escape(label)}</a>'
    return escape(label)  # anything else (javascript:, file:) is shown, never linked


def _contact(contact: Contact | None, template: str = "standard") -> str:
    if contact is None:
        return ""
    email = _link(contact.email, f"mailto:{contact.email}") if contact.email else ""
    phone, location = escape(contact.phone or ""), escape(contact.location or "")
    links = [_link(link.url.removeprefix("https://").removeprefix("http://"), link.url) for link in contact.links]
    rows = [[location], [phone, email, *links]] if template == "classic" else [[email, phone, location, *links]]
    return "\n".join(f'<p class="contact">{" · ".join(filter(None, row))}</p>' for row in rows if any(row) or template == "standard")


def _item(item: dict) -> str:
    if set(item) == {"title", "text"}:  # a label and its text, like a skill group: one line
        return f'<div class="item"><p><strong>{_text(item["title"])}:</strong> {_text(item["text"])}</p></div>'
    html = []
    if item.get("title") or item.get("dates"):
        # The space keeps "Acme Corp" and "Mar 2021" apart for an ATS that reads the text without the layout.
        dates = f' <span class="dates">{_text(item.get("dates"))}</span>' if item.get("dates") else ""
        html.append(f"<h3>{_text(item.get('title'))}{dates}</h3>")
    if item.get("meta"):
        html.append(f'<p class="meta">{_text(item["meta"])}</p>')
    if item.get("text"):
        html.append(f"<p>{_text(item['text'])}</p>")
    if item.get("bullets"):
        html.append("<ul>\n" + "\n".join(f"<li>{_text(b)}</li>" for b in item["bullets"]) + "\n</ul>")
    return '<div class="item">\n' + "\n".join(html) + "\n</div>"


def _employer(item: dict, employers: dict[str, str]) -> tuple[str, str] | None:
    """The job title and employer of an item titled `Job title, Employer` (or joined by "at", a dash or a bar), or None
    if its title doesn't end with the employer. That is the one its cited role has in the profile, since either part may
    hold a comma itself."""
    title = item.get("title")
    if not isinstance(title, dict):
        return None
    for cite in title.get("cites", []):
        name = r"\s+".join(re.escape(word) for word in employers.get(cite, "").split())
        if name and (found := re.fullmatch(rf"(.*\S)(?:\s*,|\s+(?:at|[-–—|]))\s+{name}", title["text"].strip(), re.IGNORECASE)):
            return found[1], employers[cite]
    return None


def _classic_items(items: list[dict], employers: dict[str, str]) -> str:
    """Items with each employer and its place on one row, and the job titles held there, one after another, under it."""
    html, above = [], None
    for item in items:
        found = _employer(item, employers)
        if found is None:
            html.append(_item(item))
            above = None
            continue
        title, employer = found
        place = _text(item.get("meta"))
        if above is None or employer != above[0] or place not in ("", above[1]):  # a role with no place of its own stays under the row
            html.append(f"<h3>{escape(employer)}" + (f' <span class="place">{place}</span>' if place else "") + "</h3>")
            above = (employer, place)
        dates = f' <span class="dates">{_text(item["dates"])}</span>' if item.get("dates") else ""
        rest = _item({k: v for k, v in item.items() if k in ("text", "bullets")})
        html.append(f"<h4>{escape(title)}{dates}</h4>\n{rest}")
    return "\n".join(html)


def render_cv_text(document: dict, contact: Contact | None) -> str:
    """The CV as plain text, for a form's "paste your resume" box: the same lines in the same order, headings in capitals."""
    def plain(line) -> str:
        return str(line.get("text", "") if isinstance(line, dict) else line or "")

    head = [contact.name, *(p for p in (contact.email, contact.phone, contact.location) if p), *(link.url for link in contact.links)] if contact else []
    blocks = ["\n".join(head)] if head else []
    if document.get("headline"):
        blocks.append(plain(document["headline"]))
    for section in document.get("sections", []):
        blocks.append(plain(section.get("heading")).upper())
        for item in section.get("items", []):
            if set(item) == {"title", "text"}:
                blocks.append(f"{plain(item['title'])}: {plain(item['text'])}")
                continue
            lines = [" | ".join(p for p in (plain(item.get("title")), plain(item.get("dates"))) if p)] if item.get("title") or item.get("dates") else []
            lines += [plain(item[k]) for k in ("meta", "text") if item.get(k)]
            lines += [f"- {plain(b)}" for b in item.get("bullets") or []]
            blocks.append("\n".join(lines))
    return "\n\n".join(b for b in blocks if b) + "\n"


def render_cv(document: dict, contact: Contact | None, template: str = "standard", employers: dict[str, str] | None = None) -> str:
    """The CV as one HTML page: single column, standard headings, no tables or images. `template` is one of
    `CV_TEMPLATES`; `employers` gives the employer of each role in the profile by its ID and its bullets' IDs, for a template that groups by it."""
    name = escape(contact.name) if contact else "CV"
    headline = f'<p class="headline">{_text(document["headline"])}</p>' if document.get("headline") else ""

    def items(found: list[dict]) -> str:
        return _classic_items(found, employers or {}) if template == "classic" else "\n".join(_item(i) for i in found)

    sections = "\n".join(
        f"<section>\n<h2>{_text(section.get('heading'))}</h2>\n" + items(section.get("items", [])) + "\n</section>"
        for section in document.get("sections", [])
    )
    css = (TEMPLATES / CV_TEMPLATES[template]).read_text(encoding="utf-8")
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>{name} – CV</title>
<style>
{css}</style>
</head>
<body>
<main>
<div class="header">
<h1>{name}</h1>
{headline}
{_contact(contact, template)}
</div>
{sections}
</main>
</body>
</html>
"""


def render_cover_letter(letter: dict, contact: Contact | None, company: str, role: str, template: str = "standard") -> str:
    """A cover letter as one HTML page in the style of the CV `template`: the user's contact details, then the letter."""
    name = escape(contact.name) if contact else ""
    body = "\n".join(f"<p>{_text(p)}</p>" for p in letter.get("paragraphs", []))
    css = (TEMPLATES / CV_TEMPLATES[template]).read_text(encoding="utf-8")
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>{name} – Cover letter – {escape(role)} at {escape(company)}</title>
<style>
{css}</style>
</head>
<body>
<main class="letter">
<div class="header">
<h1>{name}</h1>
{_contact(contact, template)}
</div>
<p class="meta">{escape(role)} at {escape(company)}</p>
<p>Dear {escape(company)} hiring team,</p>
{body}
<p>Sincerely,<br>{name}</p>
</main>
</body>
</html>
"""


def render_answers(document: dict) -> str:
    """Application answers as plain text to copy into a form: each question word for word, its answer under it."""
    blocks = ["\n\n".join([item["question"].strip(), *(line["text"] for line in item["answer"])]) for item in document["answers"]]
    return f"\n\n{'-' * 40}\n\n".join(blocks) + "\n"


def render_message(document: dict, contact) -> str:
    """A message as plain text to paste into an email or a message box: its subject, its paragraphs, the user's name."""
    subject = [f"Subject: {document['subject']['text']}"] if document.get("subject") else []
    name = [contact.name] if contact is not None and getattr(contact, "name", None) else []
    return "\n\n".join([*subject, *(line["text"] for line in document["paragraphs"]), *name]) + "\n"


PREFERENCE_NAMES = {
    "target_roles": "Target roles",
    "locations": "Location",
    "min_salary": "Minimum pay",
    "work_authorization": "Work authorization",
    "deal_breakers": "Your deal-breakers",
    "blocked_companies": "Blocked company",
    "max_years_required": "Years of experience",
    "title_keywords": "Title keywords",
    "remote_regions": "Remote regions",
    "blocked_locations": "Blocked location",
    "blocked_location_phrases": "Location phrase",
    "blocked_title_words": "Blocked title word",
    "max_posting_age_days": "Posting age",
}


def render_fit_report(report: dict, company: str, role: str, url: str | None = None, reasons: dict | None = None) -> str:
    """A checked fit report as one HTML page to read in a browser: verdict first, then each requirement. Links to the
    posting when `url` is a web address (never a `javascript:` or other link from a hand-edited state file). `reasons`
    gives, by preference, why a search filter failed, shown with its deal-breaker."""
    link = web_address(url) if isinstance(url, str) else None
    posting = f'<p class="posting"><a href="{escape(link, quote=True)}">Open the job</a></p>\n' if link else ""
    verdict = escape(str(report.get("verdict", "")))
    title = f"{escape(role)} at {escape(company)}"
    hits = "\n".join(
        f'<li><strong>{escape(PREFERENCE_NAMES.get(h["preference"], h["preference"]))}</strong>: the job says “{escape(h["job_says"])}”'
        + (f' — {escape((reasons or {})[h["preference"]])}' if h["preference"] in (reasons or {}) else "") + "</li>"
        for h in report.get("deal_breakers", [])
    )
    hit_list = f"<ul>\n{hits}\n</ul>" if hits else '<p class="none">The job breaks none of your preferences.</p>'
    breakers = f'<section class="deal-breakers">\n<h2>Deal-breakers</h2>\n{hit_list}\n</section>'
    requirements = report.get("requirements", [])
    summary = f'<p class="summary">Evidence for {sum(1 for r in requirements if r.get("evidence"))} of {len(requirements)} requirements.</p>'
    rows = []
    for item in requirements:
        evidence = item.get("evidence")
        if evidence:
            cites = ", ".join(escape(c) for c in evidence.get("cites", []))
            evidence_html = f'<p class="evidence">{_text(evidence)} <span class="cites">({cites})</span></p>'
            mark = '<span class="mark met">Evidence</span>'
        else:
            evidence_html, mark = "", '<span class="mark gap">Gap</span>'
        rows.append(f'<li class="requirement">{mark} <strong>{escape(item.get("requirement", ""))}</strong>\n{evidence_html}</li>')
    css = (TEMPLATES / "fit.css").read_text(encoding="utf-8")
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>Fit report – {title}</title>
<style>
{css}</style>
</head>
<body>
<main>
<header>
<p class="kicker">Fit report</p>
<h1>{title}</h1>
{posting}<p class="verdict verdict-{verdict.lower()}"><strong>{verdict}</strong> {_text(report.get("reason"))}</p>
</header>
{breakers}
<section>
<h2>Requirements</h2>
{summary}
<ul class="requirements">
{chr(10).join(rows)}
</ul>
</section>
</main>
</body>
</html>
"""


def _advice(texts: list) -> str:
    return '<ul class="advice">\n' + "\n".join(f"<li>{escape(t)}</li>" for t in texts) + "\n</ul>"


def _from_profile(line: dict, mark: str = "From your profile") -> str:
    cites = ", ".join(escape(c) for c in line["cites"])
    return f'<p class="evidence"><span class="mark met">{mark}</span> {_text(line)} <span class="cites">({cites})</span></p>'


def _cards(blocks: list[str]) -> str:
    return '<ul class="requirements">\n' + "\n".join(f'<li class="requirement">{block}</li>' for block in blocks) + "\n</ul>"


def _coaching_page(name: str, kicker: str, title: str, summary: list[str], sections: list[tuple[str, str]]) -> str:
    """One HTML page to read in a browser: a prep document or a mock summary. Everything given is already escaped."""
    css = (TEMPLATES / "fit.css").read_text(encoding="utf-8")
    intro = "\n".join(f'<p class="summary">{text}</p>' for text in summary)
    body = "\n".join(f"<section>\n<h2>{heading}</h2>\n{content}\n</section>" for heading, content in sections)
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>{name} – {title}</title>
<style>
{css}</style>
</head>
<body>
<main>
<header>
<p class="kicker">{kicker}</p>
<h1>{title}</h1>
{intro}
</header>
{body}
</main>
</body>
</html>
"""


def render_prep(document: dict, company: str, role: str, stage: str = "technical stage") -> str:
    """A checked prep document as one HTML page to read in a browser. Lines from the profile are marked; the rest is
    advice nothing was checked against, and the page says so."""
    revise = _cards([f'{_from_profile(i["evidence"])}\n<p><strong>Expect:</strong> {escape(i["expect"])}</p>' for i in document["revise"]])
    learn = _cards([f'<span class="mark gap">Gap</span> <strong>{escape(i["gap"])}</strong>\n<p>{escape(i["advice"])}</p>'
                    for i in document["learn"]]) if document["learn"] else '<p class="none">The fit report has no gaps.</p>'
    questions = _cards([
        f'<strong>{escape(q["question"])}</strong>\n<p>A good answer covers:</p>\n{_advice(q["good_answer"])}'
        + "".join(f"\n{_from_profile(line)}" for line in q.get("evidence", []))
        for q in document["questions"]
    ])
    return _coaching_page("Interview prep", f"Interview prep: {escape(stage)}", f"{escape(role)} at {escape(company)}", [
        "Lines marked “From your profile” are about you, but only their numbers, dates and names were checked against it.\n"
        "A claim in ordinary words can still be wrong. Read those lines yourself, and drop any you couldn’t defend.",
        "The rest is general advice that nothing was checked against: look up anything you would repeat as a fact.",
    ], [
        ("Guidelines", _advice(document["guidelines"])),
        ("Prepare beforehand", _advice(document["prepare"])),
        ("Revise from your profile", revise),
        ("Learn", learn),
        ("Likely questions", questions),
    ])


def render_mock(document: dict, company: str, role: str, day: str) -> str:
    """A checked mock summary as one HTML page: what to fix first, then each question with the user's answer and feedback."""
    def notes(label: str, texts: list) -> str:
        return f"\n<p><strong>{label}</strong></p>\n{_advice(texts)}" if texts else ""

    questions = _cards([
        f'<strong>{escape(q["question"])}</strong>\n<p><strong>Your answer:</strong> {escape(q["answer"])}</p>'
        + notes("Went well", q["went_well"]) + notes("To fix", q["to_fix"])
        + "".join(f"\n{_from_profile(line, 'Better answer')}" for line in q.get("better_answer", []))
        for q in document["questions"]
    ])
    overall = [(heading, _advice(document[key])) for key, heading in (("to_fix", "What to fix"), ("went_well", "What went well")) if document.get(key)]
    return _coaching_page("Mock interview", f"Mock interview: technical stage, {escape(day)}", f"{escape(role)} at {escape(company)}", [
        "Better answers use only your profile, but only their numbers, dates and names were checked against it.\n"
        "Say only what you could defend. The feedback is advice that nothing was checked against.",
    ], [*overall, ("Questions", questions)])
