"""The app's pages, made on the server. Every piece of text goes through `_text`, which escapes it: nothing from a file,
a CV or a posting is ever put in a page as HTML."""

import html
import re
from pathlib import Path

from jobfarming.health import Check, claude_code, health_check

SCREENS = (
    ("today", "Today", "/"),
    ("find", "Find jobs", "/find"),
    ("jobs", "My jobs", "/jobs"),
    ("interviews", "Interviews", "/interviews"),
    ("profile", "My profile", "/profile"),
    ("settings", "Settings", "/settings"),
)


def _text(value: str) -> str:
    """Escaped text, with `backticked` commands shown as code."""
    return re.sub(r"`([^`]+)`", r"<code>\1</code>", html.escape(value))


def frame(current: str, title: str, main: str) -> str:
    links = "".join(
        f'<a href="{href}"{" aria-current=page" if key == current else ""}>{_text(name)}</a>' for key, name, href in SCREENS
    )
    return (
        "<!doctype html><html lang=en><head><meta charset=utf-8>"
        '<meta name=viewport content="width=device-width, initial-scale=1">'
        f"<title>{_text(title)} · jobfarming</title><link rel=stylesheet href=/static/app.css></head>"
        f'<body><nav aria-label=Main><p class=brand>jobfarming</p>{links}</nav><main>{main}</main></body></html>'
    )


def _box(heading: str, inner: str) -> str:
    return f"<section class=box><h2>{_text(heading)}</h2>{inner}</section>"


def _failures(checks: list[Check]) -> str:
    rows = "".join(
        f'<li><strong>{_text(c.name)}</strong><span class=muted>{_text(c.fix)}</span></li>' for c in checks if not c.ok
    )
    return f"<ul class=checks>{rows}</ul>"


COMING = {
    "find": ("Find jobs", "What scans of your tracked job boards and feeds found, filtered by your search filters, "
             "and adding a job by its link or its text.", "/jobfarming scan"),
    "jobs": ("My jobs", "Every job you saved, with its verdict, where the application stands, and its documents.",
             "uv run jobfarming jobs"),
    "interviews": ("Interviews", "Prep for each interview, and mock interviews to practise.", "/jobfarming prep"),
    "profile": ("My profile", "Everything about you that your CVs and letters are made from: roles, projects, education, "
                "skills, stories and preferences, with forms to change them.", "/jobfarming import"),
}

SETTINGS = (
    ("Connect AI", None),
    ("Search filters", None),
    ("Writing rules", None),
    ("Companies and feeds", None),
    ("Health check", "/settings/health"),
)


def coming(key: str) -> str:
    name, what, chat = COMING[key]
    inner = (
        f"<p>{_text(what)}</p><p class=muted>This screen isn't ready yet. Until it is, do this in the chat: "
        f"in Claude Code, type {_text(f'`{chat}`')}.</p>"
    )
    return frame(key, name, f"<h1>{_text(name)}</h1>{_box('Coming soon', inner)}")


def settings() -> str:
    items = "".join(
        f'<li><a href="{href}">{_text(name)}</a></li>' if href else f"<li>{_text(name)} <span class=muted>· isn't ready yet</span></li>"
        for name, href in SETTINGS
    )
    return frame("settings", "Settings", f"<h1>Settings</h1><p class=muted>Saved in your data folder on this computer.</p>"
                 f"{_box('Sections', f'<ul class=plain>{items}</ul>')}")


def not_found() -> str:
    return frame("", "Not found", '<h1>Not found</h1><p>There is no page at this address. <a href="/">Back to Today</a></p>')


def health(root: Path) -> str:
    checks = [*health_check(root), claude_code()]
    rows = "".join(
        f"<li><strong>{_text(c.name)}</strong><span class={'ok' if c.ok else 'fail'}>{'OK' if c.ok else 'Failed'}</span>"
        + (f"<span class=muted>{_text(c.fix)}</span>" if not c.ok else "")
        + (f"<span class=muted>{_text(c.note)}</span>" if c.ok and c.note else "")
        + "</li>"
        for c in checks
    )
    failed = sum(not c.ok for c in checks)
    summary = "All checks passed." if not failed else f"{failed} check{'' if failed == 1 else 's'} failed."
    inner = (
        f"<p>{summary}</p><ul class='checks health'>{rows}</ul>"
        "<form method=post action=/settings/health><button class=btn>Run again</button></form>"
    )
    return frame("settings", "Health check", f"<h1>Settings</h1>{_box('Health check', inner)}")


def today(root: Path) -> str:
    checks = health_check(root)
    failed = [c for c in checks if not c.ok]
    if failed:
        state = _box("Finish setting up", "<p class=muted>jobfarming isn't ready yet. Fix these, then reload this page.</p>"
                     + _failures(checks))
    else:
        notes = [c.note for c in checks if c.note]
        state = _box("Setup", "".join(f"<p>{_text(n)}</p>" for n in notes) or "<p>Everything is ready.</p>")
    return frame("today", "Today", f"<h1>Today</h1>{state}")
