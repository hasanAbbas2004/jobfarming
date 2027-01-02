"""What the whole search shows, read from every job's state and fit report:
how far applications get, whether the verdicts predict the answers, which sources answer, how long the first
answer takes, and the gaps that come up most. It only reads; Claude turns it into advice."""

import json
import re
from collections import Counter
from datetime import date
from pathlib import Path
from statistics import median
from urllib.parse import urlsplit

from jobfarming.documents.fit import gaps
from jobfarming.jobs import saved_jobs, shown_status

AFTER_APPLYING = ("Applied", "Responded", "Assessment", "Interview", "Offer", "Hired", "Rejected")
ANSWERED = ("Responded", "Assessment", "Interview", "Offer", "Hired", "Rejected")
INTERVIEWED = ("Interview", "Offer", "Hired")
# A source is named only when the link's host is its domain or a subdomain of it.
SOURCES = {
    "greenhouse.io": "Greenhouse", "ashbyhq.com": "Ashby", "lever.co": "Lever",
    "recruitee.com": "Recruitee", "teamtailor.com": "Teamtailor", "workable.com": "Workable",
    "smartrecruiters.com": "SmartRecruiters", "myworkdayjobs.com": "Workday",
    "breezy.hr": "Breezy", "gem.com": "Gem", "bamboohr.com": "BambooHR",
    "personio.com": "Personio", "personio.de": "Personio", "rippling.com": "Rippling",
    "pinpointhq.com": "Pinpoint", "remotive.com": "Remotive", "himalayas.app": "Himalayas",
    "remoteok.com": "RemoteOK", "jobicy.com": "Jobicy", "weworkremotely.com": "We Work Remotely",
    "workingnomads.com": "Working Nomads", "ycombinator.com": "Hacker News",
}


def _source(state: dict) -> str:
    url = state.get("url")
    if not isinstance(url, str) or not url.strip():
        return "Pasted"
    host = (urlsplit(url).hostname or "").lower()
    return next((name for domain, name in SOURCES.items() if host == domain or host.endswith("." + domain)), host.removeprefix("www.") or "Pasted")


def _statuses(state: dict) -> list[tuple[str, date | None]]:
    history = []
    for entry in state.get("history") or []:
        try:
            day = date.fromisoformat(str(entry.get("date"))[:10])
        except ValueError:
            day = None
        history.append((str(entry.get("status", "")).capitalize(), day))
    current = shown_status(state)
    if current and not any(s == current for s, _ in history):
        history.append((current, None))
    return history


def _pct(n: int, of: int) -> str:
    return f"{n} of {of} ({round(100 * n / of)}%)" if of else f"{n} of {of}"


def _count(n: int, word: str) -> str:
    return f"{n} {word}" if n == 1 else f"{n} {word}s"


def insight_lines(root: Path) -> list[str]:
    jobs = saved_jobs(root)
    if not jobs:
        return ["No jobs saved yet, so there is nothing to read across the search. Add a job first."]
    rows = []
    for folder, state in jobs:
        statuses = _statuses(state)
        reached = {s for s, _ in statuses}
        applied_on = next((d for s, d in statuses if s in AFTER_APPLYING), None)
        answer_on = next((d for s, d in statuses if s in ANSWERED), None)
        try:
            report = json.loads((folder / "fit.json").read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            report = {}
        rows.append({
            "applied": bool(reached & set(AFTER_APPLYING)),
            "answered": bool(reached & set(ANSWERED)),
            "interviewed": bool(reached & set(INTERVIEWED)),
            "verdict": state.get("verdict") if isinstance(state.get("verdict"), str) else None,
            "source": _source(state),
            "wait": (answer_on - applied_on).days if applied_on and answer_on and answer_on >= applied_on else None,
            "gaps": gaps(report) if isinstance(report, dict) else [],
            "status": shown_status(state) or "Saved",
        })
    applied = [r for r in rows if r["applied"]]
    lines = [f"{len(rows)} jobs saved, {len(applied)} applied to."]
    by_status = Counter(r["status"] for r in rows)
    lines.append("Where they stand: " + ", ".join(f"{s} {n}" for s, n in by_status.most_common()))
    if applied:
        lines.append(f"Answered: {_pct(sum(r['answered'] for r in applied), len(applied))}")
        lines.append(f"Interviews: {_pct(sum(r['interviewed'] for r in applied), len(applied))}")
    lines += _grouped("By verdict (does the fit report predict the answers?)", applied, "verdict", interviews=True)
    lines += _grouped("By source", applied, "source")
    waits = [r["wait"] for r in applied if r["wait"] is not None]
    if waits:
        lines.append(f"First answer after {median(waits):g} days on the median ({_count(len(waits), 'answer')}; "
                     f"the slowest took {max(waits)}).")
    lines += _top_gaps(rows)
    return lines


def _grouped(title: str, applied: list[dict], key: str, interviews: bool = False) -> list[str]:
    groups: dict[str, list[dict]] = {}
    for r in applied:
        groups.setdefault(r[key] or "No verdict", []).append(r)
    if not groups:
        return []
    lines = [f"{title}:"]
    for name, group in sorted(groups.items(), key=lambda g: -len(g[1])):
        said = f"  {name}: {len(group)} applied, {sum(r['answered'] for r in group)} answered"
        if interviews:
            said += f", {_count(sum(r['interviewed'] for r in group), 'interview')}"
        lines.append(said)
    return lines


def _gap_key(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().casefold()


def _top_gaps(rows: list[dict], top: int = 15) -> list[str]:
    counted: Counter = Counter()
    shown: dict[str, str] = {}
    for r in rows:
        keys = {}
        for gap in r["gaps"]:
            keys.setdefault(_gap_key(gap), gap.strip())
        for key, wording in keys.items():
            counted[key] += 1
            shown.setdefault(key, wording)
    if not counted:
        return []
    return ["Gaps that come up most (requirements with no evidence in your profile):",
            *(f"  {shown[k]} ({_count(n, 'job')})" for k, n in counted.most_common(top))]


def _insights(root: Path) -> int:
    for line in insight_lines(root):
        print(line)
    return 0


COMMANDS = {"insights": lambda root, args: _insights(root)}
