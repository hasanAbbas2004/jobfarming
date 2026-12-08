"""Renderer: turn a checked CV document into one self-contained, ATS-safe HTML page."""

import re
from html import escape
from pathlib import Path

from jobfarming.profile import Contact

TEMPLATES = Path(__file__).parent / "templates"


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


def _contact(contact: Contact | None) -> str:
    if contact is None:
        return ""
    parts = [escape(p) for p in (contact.email, contact.phone, contact.location) if p]
    if contact.email:
        parts[0] = _link(contact.email, f"mailto:{contact.email}")
    parts += [_link(link.url.removeprefix("https://").removeprefix("http://"), link.url) for link in contact.links]
    return f'<p class="contact">{" · ".join(parts)}</p>'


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


def render_cv(document: dict, contact: Contact | None) -> str:
    """The CV as one HTML page: single column, standard headings, no tables or images."""
    name = escape(contact.name) if contact else "CV"
    headline = f'<p class="headline">{_text(document["headline"])}</p>' if document.get("headline") else ""
    sections = "\n".join(
        f"<section>\n<h2>{_text(section.get('heading'))}</h2>\n" + "\n".join(_item(i) for i in section.get("items", [])) + "\n</section>"
        for section in document.get("sections", [])
    )
    css = (TEMPLATES / "cv.css").read_text(encoding="utf-8")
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
<header>
<h1>{name}</h1>
{headline}
{_contact(contact)}
</header>
{sections}
</main>
</body>
</html>
"""
