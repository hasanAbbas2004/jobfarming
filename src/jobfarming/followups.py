"""After an application goes out: a copy of what was sent, the follow-up timing of each application still going (a
week after applying, three days after a reply, a thank-you note the day after an interview), the follow-ups the
user sent, and the interviews booked, read from an invite's .ics file or given by hand. Nothing is ever sent from here."""

import re
import shutil
from datetime import date, datetime, timedelta
from pathlib import Path

from jobfarming.contacts import contacts_of
from jobfarming.jobs import JobError, find_job, load_job, saved_jobs, set_status, shown_status, write_yaml
from jobfarming.output import cant, fail, user_path

# Days to wait after the last word, by status, before following up.
WAIT = {"Applied": 7, "Responded": 3, "Assessment": 3, "Interview": 7}
COLD_AFTER = 2  # follow-ups with no answer, after which the application has likely gone quiet
THANK_WITHIN = 7  # days after an interview in which a thank-you note is still worth sending
BEFORE_INTERVIEW = ("Evaluated", "Applied", "Responded", "Assessment")


# --- What was sent ------------------------------------------------------------------------------------------------

SENT_FILES = ("cv", "cover")  # printed to PDF: the PDF is what goes out, or the page if there is no PDF


def keep_sent(folder: Path, today: date | None = None) -> tuple[Path, list[str]]:
    """Copy the documents rendered for a job into `sent/<day>/`, as they are when the user applies, so a later change to
    the profile or the documents never changes the record of what went out. A file already there is never replaced.
    Returns the folder and the names of the files copied."""
    folder = Path(folder)
    out = folder / "sent" / (today or date.today()).isoformat()
    chosen = []
    for name in SENT_FILES:
        chosen += [p for p in (folder / f"{name}.pdf", folder / f"{name}.html") if p.is_file()][:1]
        chosen += sorted(folder.glob(f"{name}-edited*.pdf"))
    chosen += [p for p in [folder / "answers.txt", *sorted(folder.glob("answers-edited*.txt"))] if p.is_file()]
    chosen += sorted(folder.glob("message-application*.txt"))  # the email sent with the application; other drafts may never go out
    copied = []
    for source in chosen:
        target = out / source.name
        if target.exists():
            continue
        out.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
        copied.append(source.name)
    return out, copied


# --- Follow-ups ---------------------------------------------------------------------------------------------------

def _day(value) -> date | None:
    try:
        return value if isinstance(value, date) and not isinstance(value, datetime) else date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def _ago(day: date, today: date) -> str:
    n = (today - day).days
    return "today" if n == 0 else "1 day ago" if n == 1 else f"{n} days ago"


def _in(day: date, today: date) -> str:
    n = (day - today).days
    return "today" if n == 0 else "tomorrow" if n == 1 else f"in {n} days"


def _status_since(state: dict, status: str) -> date | None:
    days = [_day(e.get("date")) for e in state.get("history") or [] if str(e.get("status", "")).lower() == status.lower()]
    days = [d for d in days if d]
    return days[-1] if days else _day(state.get("added"))


def _follow_ups(state: dict) -> list[date]:
    entries = state.get("follow_ups")
    days = [_day(e.get("date")) for e in entries if isinstance(e, dict)] if isinstance(entries, list) else []
    return sorted(d for d in days if d)


def _interviews(state: dict) -> list[dict]:
    entries = state.get("interviews")
    return [e for e in entries if isinstance(e, dict) and _day(e.get("start"))] if isinstance(entries, list) else []


def _who(state: dict) -> str:
    people = [c["name"] + (f" ({c['title']})" if c.get("title") else "") for c in contacts_of(state) if c.get("name")]
    return f" Contact: {', '.join(people)}." if people else ""


ORDER = ("INTERVIEW", "REPLY", "THANK", "CLOSING", "OVERDUE", "DUE", "COLD", "WAITING")
CLOSING_SOON = 14  # days: a stated closing date within this is listed
MONTHS = {m: n for n, m in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), 1)}
_MARKER = (
    r"(?:closes|closing\s+date|closing|deadline|apply\s+(?:by|before)|applications?\s+close|last\s+day\s+to\s+apply)"
    r"\s*(?::|on|by|is)?\s*"
    r"(?:(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday),?\s+)?"
)
_MONTH = r"(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\.?"
CLOSING = [
    re.compile(_MARKER + r"(\d{4})-(\d\d)-(\d\d)", re.I),
    re.compile(_MARKER + r"(\d{1,2})(?:st|nd|rd|th)?\s+" + _MONTH + r"(?:,?\s+(\d{4}))?", re.I),
    re.compile(_MARKER + _MONTH + r"\s+(\d{1,2})(?:st|nd|rd|th)?(?:,?\s+(\d{4}))?", re.I),
]


def closing_date(text: str, added: date) -> date | None:
    """The closing date a posting states ("Apply by 4 November 2026", "Closing date: 2026-11-04", "deadline Nov 4"),
    or None. A date with no year is its next one on or after the day the job was saved."""
    for n, pattern in enumerate(CLOSING):
        m = pattern.search(text)
        if not m:
            continue
        try:
            if n == 0:
                return date(int(m[1]), int(m[2]), int(m[3]))
            day, month, year = (m[1], m[2], m[3]) if n == 1 else (m[2], m[1], m[3])
            month = MONTHS[month.lower()[:3]]
            if year:
                return date(int(year), month, int(day))
            found = date(added.year, month, int(day))
            return found if found >= added else date(added.year + 1, month, int(day))
        except (ValueError, KeyError):
            continue
    return None


def follow_up_lines(root: Path, today: date | None = None) -> list[str]:
    """One line for each application still going that needs something, or is waiting, most pressing first."""
    today = today or date.today()
    found = []
    for folder, state in saved_jobs(root):
        slug, status = folder.name, shown_status(state)
        for interview in _interviews(state) if status in (None, *BEFORE_INTERVIEW, "Interview") else []:
            day = _day(interview["start"])
            if day >= today:
                when = str(interview["start"]).replace("T", " ") + (f" ({interview['zone']})" if interview.get("zone") else "")
                link = f" {interview['link']}" if interview.get("link") else ""
                found.append(("INTERVIEW", day, f"[INTERVIEW] {slug}: {when}, {_in(day, today)}.{link}"))
        if status in (None, "Evaluated"):
            closes = _closes(folder, state)
            if closes and today <= closes <= today + timedelta(days=CLOSING_SOON):
                found.append(("CLOSING", closes, f"[CLOSING] {slug}: the posting says it closes {closes.isoformat()}, "
                                                 f"{_in(closes, today)}, and you haven't applied yet."))
        if status not in WAIT:
            continue
        since = _status_since(state, status) or today
        sent = [d for d in _follow_ups(state) if d >= since]
        who = _who(state)
        if status == "Responded" and not sent:
            found.append(("REPLY", since, f"[REPLY] {slug}: Responded {_ago(since, today)}: answer them within a day.{who}"))
            continue
        days = sorted(_day(i["start"]) for i in _interviews(state))
        past = [d for d in days if d < today]
        recent = past and past[-1] >= today - timedelta(days=THANK_WITHIN)
        if status == "Interview" and recent and not [d for d in sent if d >= past[-1]]:
            found.append(("THANK", past[-1], f"[THANK] {slug}: interviewed {_ago(past[-1], today)}: send a thank-you note today.{who}"))
            continue
        if status == "Interview" and days and not past:
            continue  # the interview is still to come, and listed above
        # An interview with no day recorded waits from the day the status was set, like any other.
        last = max([since, *sent])
        due = last + timedelta(days=WAIT[status])
        counted = ("no follow-up yet" if not sent else
                   f"{len(sent)} follow-up{'s' if len(sent) > 1 else ''}, the last {_ago(sent[-1], today)}")
        if status == "Interview" and not days:
            counted += f", no interview day saved: give it with `interview {slug} --when`"
        if len(sent) >= COLD_AFTER and due <= today:
            found.append(("COLD", since, f"[COLD] {slug}: {status} {_ago(since, today)}, {len(sent)} follow-ups with no answer. "
                                         "Set it aside (Discarded) unless you want to try once more."))
        elif due < today:
            found.append(("OVERDUE", due, f"[OVERDUE] {slug}: {status} {_ago(since, today)}, {counted}. Follow up now "
                                          f"(it was due {due.isoformat()}).{who}"))
        elif due == today:
            found.append(("DUE", due, f"[DUE] {slug}: {status} {_ago(since, today)}, {counted}. Follow up today.{who}"))
        else:
            found.append(("WAITING", due, f"[WAITING] {slug}: {status} {_ago(since, today)}, {counted}. Next follow-up "
                                          f"{due.isoformat()}.{who}"))
    found.sort(key=lambda f: (ORDER.index(f[0]), f[1]))
    return [line for *_, line in found]


def _closes(folder: Path, state: dict) -> date | None:
    try:
        text = (folder / "description.txt").read_text(encoding="utf-8-sig", errors="replace")
    except OSError:
        return None
    return closing_date(text, _day(state.get("added")) or date.today())


def _followups(root: Path) -> int:
    lines = follow_up_lines(root)
    if not lines:
        print("Nothing to follow up: no application is waiting on an answer.")
    for line in lines:
        print(line)
    return 0


def _followed_up(root: Path, job: str, note_file: str | None) -> int:
    note = None
    if note_file is not None:
        try:
            note = user_path(root, note_file).read_text(encoding="utf-8-sig").strip()
        except (OSError, UnicodeDecodeError) as e:
            return fail(cant("read", e, note_file))
    try:
        folder = find_job(root, job)
        state = load_job(folder)
        entries = state.get("follow_ups")
        if not isinstance(entries, list):
            entries = state["follow_ups"] = []
        entry = {"date": date.today().isoformat()}
        if note:
            entry["note"] = note
        same_day = next((e for e in entries if isinstance(e, dict) and str(e.get("date")) == entry["date"]), None)
        if same_day is not None and not note:
            print(f"A follow-up to {state['company']} today was already noted; nothing was changed.")
            return 0
        if same_day is not None:
            same_day["note"] = f"{same_day['note']}\n{note}" if same_day.get("note") else note
        else:
            entries.append(entry)
        write_yaml(folder / "state.yaml", state)
    except JobError as e:
        return fail(f"[FAIL] {e}")
    except OSError as e:
        return fail(cant("write", e, job))
    print(f"[OK] Noted a follow-up to {state['company']}, {state['role']} today.")
    return 0


# --- Interviews ---------------------------------------------------------------------------------------------------

WHEN = re.compile(r"(\d{4}-\d\d-\d\d)(?:[T ](\d\d:\d\d)(Z|[+-]\d\d:\d\d)?)?")
WHEN_EXAMPLE = "2026-12-30T15:00 (or just 2026-12-30)"


def read_invite(text: str) -> dict | None:
    """The first event in an .ics file: start, end and time zone as written (`2026-12-30T15:00`), its title, and the
    meeting link (its location, if a link, or the first link in its description). None if it has no event."""
    text = re.sub(r"\r?\n[ \t]", "", text)  # lines folded onto the next one
    event = re.search(r"^BEGIN:VEVENT\s*$(.*?)^END:VEVENT\s*$", text, re.M | re.S)
    if not event:
        return None
    props = {}
    for line in event.group(1).splitlines():
        name, _, value = line.partition(":")
        key, *params = name.split(";")
        props.setdefault(key.upper(), (params, value.strip()))

    def unescape(value: str) -> str:
        return re.sub(r"\\([nN,;\\])", lambda m: "\n" if m[1] in "nN" else m[1], value)

    def moment(key: str) -> tuple[str | None, str | None]:
        if key not in props:
            return None, None
        params, value = props[key]
        m = re.fullmatch(r"(\d{4})(\d\d)(\d\d)(?:T(\d\d)(\d\d)\d\d(Z?))?", value)
        if not m:
            return None, None
        day = f"{m[1]}-{m[2]}-{m[3]}"
        zone = next((p.split("=", 1)[1] for p in params if p.upper().startswith("TZID=")), None) or ("UTC" if m[6] else None)
        return (f"{day}T{m[4]}:{m[5]}" if m[4] else day), zone

    start, zone = moment("DTSTART")
    if start is None:
        return None
    end, _ = moment("DTEND")
    found = {"start": start}
    if end:
        found["end"] = end
    if zone:
        found["zone"] = zone
    if "SUMMARY" in props:
        found["title"] = unescape(props["SUMMARY"][1])
    places = [unescape(props[k][1]) for k in ("LOCATION", "URL", "DESCRIPTION") if k in props]
    link = next((m[0] for p in places if (m := re.search(r"https?://[^\s<>\"]+", p))), None)
    if link:
        found["link"] = link
    return found


def record_interview(folder: Path, interview: dict, today: date | None = None) -> bool:
    """Save an interview with the job (the same start again changes nothing), and move an application not yet at the
    interview stage to Interview. Returns whether it was new."""
    state = load_job(folder)
    entries = state.get("interviews")
    if not isinstance(entries, list):
        entries = state["interviews"] = []
    if any(isinstance(e, dict) and e.get("start") == interview["start"] for e in entries):
        return False
    entries.append(interview)
    write_yaml(Path(folder) / "state.yaml", state)
    if shown_status(state) in (None, *BEFORE_INTERVIEW):
        set_status(folder, "Interview", today=today)
    return True


def _interview(root: Path, job: str, file: str | None, when: str | None, zone: str | None = None,
               stage: str | None = None) -> int:
    from jobfarming.documents.commands import STAGES

    if stage is not None and stage not in STAGES:
        return fail(f"[FAIL] `{stage}` isn't an interview stage. Use one of: {', '.join(STAGES)}.")
    if file is not None:
        path = user_path(root, file)
        try:
            interview = read_invite(path.read_bytes().decode("utf-8-sig", errors="replace"))
        except OSError as e:
            return fail(cant("read", e, path))
        if interview is None:
            return fail(f"[FAIL] {path} has no event with a start time in it. Save the invite's .ics attachment itself, or give "
                        f"the day and time instead, as {WHEN_EXAMPLE}.")
    else:
        m = WHEN.fullmatch((when or "").strip())
        try:
            if not m:
                raise ValueError
            date.fromisoformat(m[1])
            if m[2]:
                datetime.strptime(m[2], "%H:%M")
            interview = {"start": f"{m[1]}T{m[2]}" if m[2] else m[1]}
            if m[3]:
                interview["zone"] = "UTC" if m[3] == "Z" else f"UTC{m[3]}"
        except ValueError:
            return fail(f"[FAIL] `{when}` isn't a day and time. Give it as {WHEN_EXAMPLE}, in the time zone of the invite.")
    if zone and zone.strip():
        interview["zone"] = " ".join(zone.split())
    if stage:
        interview["stage"] = stage
    try:
        folder = find_job(root, job)
        state = load_job(folder)
        new = record_interview(folder, interview)
    except JobError as e:
        return fail(f"[FAIL] {e}")
    except OSError as e:
        return fail(cant("write", e, job))
    day, _, time = interview["start"].partition("T")
    span = f" {time}" + (f"-{interview['end'].partition('T')[2]}" if time and interview.get("end", "").startswith(day) else "") if time else ""
    zone = f" ({interview['zone']})" if interview.get("zone") else ""
    link = f" Link: {interview['link']}" if interview.get("link") else ""
    said = "" if new else " It was already saved; nothing was changed."
    named = f", the {STAGES[stage]}" if stage else ""
    print(f"[OK] Interview with {state['company']} on {day}{span}{zone}{named}.{link}{said}")
    if _day(day) < date.today():
        print(f"[NOTE] {day} has passed: it is saved as an interview already held.")
    return 0


COMMANDS = {
    "followups": lambda root, args: _followups(root),
    "followed-up": lambda root, args: _followed_up(root, args.job, args.note_file),
    "interview": lambda root, args: _interview(root, args.job, args.file, args.when, args.zone, args.stage),
}
