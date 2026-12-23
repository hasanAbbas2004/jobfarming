"""A one-time import of a search kept in career-ops (github.com/santifer/career-ops): each row of its application
tracker becomes a job, with its status; the companies it scans are tracked, and the postings waiting in its inbox go
to the pipeline. Profile facts and search settings are never taken from career-ops' files."""

import re
import shutil
import time
from collections import Counter
from collections.abc import Callable
from contextlib import contextmanager, suppress
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path, PureWindowsPath
from urllib.parse import urlsplit

from ruamel.yaml import YAML, YAMLError

from jobfarming.basics import file_trouble, is_number, iso_day, not_utf8, one_line, write_atomic
from jobfarming.jobs import (
    CAREER_OPS_SCORE,
    JobError,
    add_job,
    fill_description,
    fill_state,
    jobs_folder,
    link_index,
    list_jobs,
    load_job,
    posting_key,
    set_status,
    shown_status,
    slug_for,
)
from jobfarming.output import cant, fail, passed_and_skipped, plural, verb
from jobfarming.profile import ProfileInvalid, load_profile
from jobfarming.search import (
    FEEDS,
    FeedError,
    Found,
    ScanError,
    add_feed,
    add_seen,
    add_to_pipeline,
    feed_id,
    filter_result,
    find_board,
    passes_filters,
    same_job,
    track_companies,
)
from jobfarming.search.fetch import BoardFailure, Opener, open_board, patient, read_board
from jobfarming.search.scan import SEEN_HEADER, load_companies, seen_file


class CareerOpsError(Exception):
    """A career-ops tracker that can't be read. The message says how to fix it."""


# Header words career-ops accepts for each column it reads (its tracker-aliases.json), lowercased.
_HEADERS = {
    "#": "num", "num": "num",
    "date": "date", "fecha": "date", "datum": "date", "data": "date", "dato": "date", "tanggal": "date", "tarih": "date",
    "company": "company", "empresa": "company", "firma": "company", "virksomhed": "company", "virksomhet": "company",
    "perusahaan": "company", "entreprise": "company", "azienda": "company", "şirket": "company",
    "role": "role", "puesto": "role", "rolle": "role", "rola": "role", "vaga": "role", "ruolo": "role", "rol": "role",
    "status": "status", "statut": "status", "stato": "status", "durum": "status",
    "score": "score", "punteggio": "score", "puan": "score",
    "report": "report", "rapor": "report",
    "notes": "notes", "notlar": "notes",
    "url": "url",
}

# career-ops' states (its templates/states.yml), each with its aliases, as jobfarming's statuses. SKIP, a job the
# user decided not to apply for, is Discarded.
_STATUSES = {
    "Evaluated": ["evaluated", "evaluada", "condicional", "hold", "evaluar", "verificar", "değerlendirildi",
                  "degerlendirildi", "已评估", "已評估"],
    "Applied": ["applied", "aplicado", "enviada", "aplicada", "sent", "başvuruldu", "basvuruldu", "已投递", "已申请",
                "已投遞", "已申請"],
    "Responded": ["responded", "respondido", "yanıt verildi", "yanıt_verildi", "yanit verildi", "yanit_verildi",
                  "已回复", "已回覆"],
    "Assessment": ["assessment", "screening", "online assessment", "online_assessment", "online screening", "笔试",
                   "测评", "筆試", "測評"],
    "Interview": ["interview", "entrevista", "mülakat", "mulakat", "面试", "面試"],
    "Offer": ["offer", "oferta", "teklif", "录用", "錄用"],
    "Rejected": ["rejected", "rechazado", "rechazada", "reddedildi", "已拒绝", "被拒", "已拒絕"],
    "Discarded": ["discarded", "descartado", "descartada", "cerrada", "cancelada", "iptal edildi", "iptal_edildi",
                  "ıptal edildi", "ıptal_edildi", "lapsed", "已放弃", "放弃", "已关闭", "已放棄", "放棄", "已關閉",
                  "skip", "no_aplicar", "no aplicar", "monitor", "geo blocker", "geo_blocker", "uygun değil",
                  "uygun_değil", "uygun degil", "uygun_degil", "不投", "跳过", "跳過"],
    "Hired": ["hired", "contratado", "contratada", "accepted", "accept", "kabul edildi", "kabul_edildi", "işe alındı",
              "ise alindi", "işe alindi", "已入职", "已入職"],
}
_STATUS_OF = {alias: status for status, aliases in _STATUSES.items() for alias in aliases}


def _status(text: str) -> str | None:
    return _STATUS_OF.get(text.replace("**", "").strip().lower())


def _text(path: Path) -> str | None:
    """A file's text, or None if it isn't text (a PDF, or text saved in another encoding than UTF-8)."""
    try:
        return path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError:
        return None


def _optional(path: Path | None) -> str | None:
    """A file's text if there is such a file: '' when there is none, None when it isn't text."""
    return _text(path) if path and path.is_file() else ""


def _must_read(path: Path) -> str:
    text = _text(path)
    if text is None:
        raise CareerOpsError(not_utf8(path))
    return text


def _tracker(folder: Path) -> Path:
    """career-ops' tracker in its folder: data/applications.md, or applications.md in an older install."""
    for tracker in (folder / "data" / "applications.md", folder / "applications.md"):
        if tracker.is_file():
            return tracker
    raise CareerOpsError(f"There's no career-ops tracker in {folder}: it would be data/applications.md there. "
                         "Give the folder career-ops is installed in, the one with its data/ folder.")


_CELL_EDGE = re.compile(r"(?<!\\)\|")  # a pipe in a cell is written \|


def _rows(text: str) -> list[dict]:
    """The tracker's rows, each as {field: cell}, its columns found by their headers."""
    columns, rows = None, []
    for line in text.splitlines():
        if not line.startswith("|"):
            continue
        cells = [one_line(cell.replace("**", "").replace("\\|", "|")) for cell in _CELL_EDGE.split(line.strip().strip("|"))]
        if columns is None:
            found = {_HEADERS[c.lower()]: i for i, c in enumerate(cells) if c.lower() in _HEADERS}
            if {"company", "role", "status"} <= found.keys():
                columns = found
            continue
        if all(set(cell) <= set("-: ") for cell in cells):
            continue
        rows.append({field: cells[i] if i < len(cells) else "" for field, i in columns.items()})
    if columns is None:
        raise CareerOpsError("The career-ops tracker has no header row naming its Company, Role and Status columns, "
                             "so its rows can't be read. Put back the header row career-ops writes: "
                             "| # | Date | Company | Role | Score | Status | PDF | Report | Notes |")
    return rows


_LINK = re.compile(r"\]\(([^)\s]+)\)")
_URL = re.compile(r"^\*\*URL:\*\*\s*(https?://\S+)", re.MULTILINE)
_POSTED = re.compile(r"\APosted:[^\n]*\n\s*")  # career-ops may note the day it was posted before a pointer
_POINTER = re.compile(r"See (jds/[^\s/\\]+) for the full archive\b.*")


def _inside(folder: Path, base: Path, link: str) -> Path | None:
    """The file `link` names from `base`, if it is inside the career-ops folder: a link in the tracker never reads
    anything else. A link with a drive, a root or a network share is refused before any lookup, which on Windows would
    reach out to that share."""
    if PureWindowsPath(link).anchor or link.startswith(("/", "\\")):
        return None
    path = (base / link).resolve()
    return path if path.is_relative_to(folder.resolve()) and path.is_file() else None


def _report(folder: Path, tracker: Path, report_cell: str) -> Path | None:
    """The row's report file, if it has one."""
    link = _LINK.search(report_cell)
    return (link and _inside(folder, tracker.parent, link.group(1))) or None


def _description(folder: Path, report: str) -> str:
    """The posting's text, as career-ops archived it in the row's report, or in the jds/ file the report points to.
    Empty if there is none. The section runs to the report's Machine Summary, since the posting may have headings."""
    section = None
    for line in report.splitlines():
        if section is None:
            if line.startswith("## Job Description"):
                section = []
        elif line.startswith("## Machine Summary"):
            break
        else:
            section.append(line)
    body = "\n".join(section or []).strip()
    pointer = _POINTER.fullmatch(_POSTED.sub("", body, count=1))
    if pointer:
        saved = pointer.group(1).lower().endswith((".md", ".txt")) and _inside(folder, folder, pointer.group(1))  # not a PDF
        body = (_optional(saved) or "").strip()
    return body + "\n" if body else ""


_NOTES_JD = re.compile(r"(?<![\w/])jds/[^\s;|,]+", re.IGNORECASE)  # `JD in jds/acme-pm.txt;` in the tracker's notes


def _notes_description(folder: Path, notes: str) -> str:
    """The posting's text from the one jds/ file the row's notes name (career-ops writes `JD in jds/<file>.txt` there for a
    posting it kept without a report). Empty if they name none, several, a file that isn't text, or one outside the folder."""
    names = {name.rstrip(".)") for name in _NOTES_JD.findall(notes)}
    if len(names) != 1 or not (name := names.pop()).lower().endswith((".md", ".txt")):
        return ""
    body = (_optional(_inside(folder, folder, name)) or "").strip()
    return body + "\n" if body else ""


def _link(row: dict, report: str) -> str | None:
    """The posting's link: the tracker's URL column, or the report's URL line (career-ops writes `(pasted)` there for
    a posting pasted as text)."""
    cell = row.get("url", "").strip()
    if cell.startswith(("https://", "http://")):
        return cell
    found = _URL.search(report)
    return found.group(1) if found else None


_SCORE = re.compile(r"(\d(?:\.\d+)?)\s*/\s*5\b")
_REPORT_SCORE = re.compile(r"^\*\*Score:\*\*\s*(\d(?:\.\d+)?)\s*/\s*5\b", re.MULTILINE)


def _score(row: dict, report: str) -> float | None:
    """career-ops' score out of 5 for the row (`4.2/5`): the tracker's Score column, or its report's Score line."""
    found = _SCORE.match(row.get("score", "").replace("**", "").strip()) or _REPORT_SCORE.search(report)
    return float(found[1]) if found and float(found[1]) <= 5 else None


def _number(text: str) -> int | None:
    text = text.replace("**", "").strip()
    return int(text) if text.isdigit() else None


def _ledger(tracker: Path) -> dict[int, list[tuple[date, str | None, str | None, str]]]:
    """career-ops' status changes (status-log.tsv, next to the tracker), by row number, oldest first: each
    (day, from, to, note), with the statuses as jobfarming's (from is None for `-`, no status before). Replayed as career-ops does, in the file's order:
    a change to `-` takes back the row's last one, and a `correction` replaces the last change to the same status.
    A line that can't be read is left out."""
    path = tracker.parent / "status-log.tsv"
    changes = {}
    if not path.is_file():
        return changes
    for line in _must_read(path).splitlines():
        cells = line.split("\t") + [""] * 6
        num, day, left, to = _number(cells[0]), iso_day(cells[1].strip()), cells[2].strip(), cells[3].strip()
        if num is None or day is None or any(cell != "-" and not _status(cell) for cell in (left, to)):
            continue  # career-ops leaves out a line it can't read, before its undo and corrections
        timeline = changes.setdefault(num, [])
        if to == "-":
            if timeline:
                timeline.pop()
            continue
        change = [day, _status(left), _status(to), one_line(cells[5])]
        same = [c for c in timeline if c[2] == change[2]]
        if cells[4].strip() == "correction" and same:
            same[-1][0] = day
            same[-1][3] = change[3] or same[-1][3]
            continue
        timeline.append(change)
    return {num: [tuple(c) for c in sorted(timeline, key=lambda c: c[0])] for num, timeline in changes.items()}


_UNDATED = "As in career-ops' tracker, whose log doesn't say when: this is the last day it records."


def _history(row: dict, changes: list, status: str | None, today: date) -> list[tuple[date, str, str]]:
    """The job's history as (day, status, note): one entry for each status change in the ledger, from the status it
    left first, dated the tracker's day; or, with none, the tracker's status on its day. The tracker's status has the
    last word, dated the last day career-ops records; one career-ops doesn't have (None) keeps the ledger's last one,
    or is Evaluated."""
    day = iso_day(row.get("date", "").strip()) or today
    steps = []
    if changes and changes[0][1]:
        steps.append((day, changes[0][1], ""))
    steps += [(when, to, note) for when, _, to, note in changes if to]
    if not steps:
        return [(day, status or "Evaluated", "")]
    if status and steps[-1][1] != status:
        steps.append((max(day, steps[-1][0]), status, _UNDATED))
    return steps


def _import_note(row: dict, no_text: bool, unknown_status: str | None, status: str) -> str:
    num, score = row.get("num", "").strip(), row.get("score", "").strip()
    where = ", ".join(([f"row {num}"] if num else []) + ([f"score {score}"] if score[:1].isdigit() else []))
    parts = [f"Imported from career-ops ({where})." if where else "Imported from career-ops."]
    notes = row.get("notes", "").strip()
    if notes:
        parts.append(f"Its notes there: {notes}" + ("" if notes[-1] in ".!?" else "."))
    if unknown_status:
        parts.append(f"Its status there was `{unknown_status}`, so it was imported as {status}"
                     + (", the last one its log records." if status != "Evaluated" else "."))
    if no_text:
        parts.append("No posting text was found there: paste it into description.txt before a fit report.")
    return " ".join(parts)


def _remove_new(folder: Path, had: set) -> None:
    """Remove what the import wrote in a job's folder, and the folder if the import made it. Nothing else is touched."""
    for path in folder.iterdir():
        if f"{folder.name}/{path.name}" not in had:
            path.unlink(missing_ok=True)
    with suppress(OSError):
        folder.rmdir()  # only if it is now empty


def _already_saved(job, status: str) -> tuple[str, bool]:
    """Why a row was skipped: its job is already saved. If the saved job's status isn't career-ops', how to match it.
    Also whether there is nothing more to say than that it is saved."""
    reason = f"already saved as {job.slug}"
    try:
        here = shown_status(load_job(job.folder))
    except JobError:
        return reason, True
    if here == status:
        return reason, True
    here = f"is {here} here" if here else "has no status here"
    return f"{reason}, which {here} but is {status} in career-ops: run `uv run jobfarming status {job.slug} {status}` to match", False


@dataclass(frozen=True)
class Imported:
    row: str  # its number in the career-ops tracker
    slug: str
    company: str
    role: str
    status: str
    no_text: bool  # no posting text was found, so its description is empty
    unknown_status: str | None  # the tracker's status, when it isn't one career-ops has: the ledger's last, or Evaluated


@dataclass(frozen=True)
class Skipped:
    row: str
    company: str
    role: str
    reason: str
    plain: bool = False  # already saved, and nothing to say about it: counted, not listed


@dataclass
class ImportReport:
    imported: list[Imported] = field(default_factory=list)
    skipped: list[Skipped] = field(default_factory=list)  # each with why: a job already saved is never changed
    companies_tracked: list[str] = field(default_factory=list)
    companies_left: list[tuple[str, str]] = field(default_factory=list)  # (company, why it isn't tracked)
    companies_unreadable: list[tuple[str, str]] = field(default_factory=list)  # (company, the site its jobs are on, which
    # jobfarming can't read): many, and the same each run, so said in one line
    companies_disabled: int = 0  # turned off in career-ops, so left out
    companies_already_tracked: int = 0  # tracked already under the same name, as by an earlier import
    inbox: list = field(default_factory=list)  # postings from career-ops' inbox added to the pipeline (scan.Found)
    inbox_left: list[str] = field(default_factory=list)  # links of waiting postings without a company or role, to add by hand
    career_ops_filters: list[tuple[str, str, list[str]]] = field(default_factory=list)  # (what, preference, words): for the
    # user to set, never copied
    notes: list[str] = field(default_factory=list)  # a part that couldn't be brought over, with the fix
    feeds_tracked: list[str] = field(default_factory=list)  # job feeds career-ops reads, now read by each scan
    feeds_left: list[str] = field(default_factory=list)  # job feeds career-ops reads that jobfarming can't read yet
    kept: list[tuple[str, str]] = field(default_factory=list)  # (job, file in its folder) copied from career-ops
    kept_left: list[tuple[str, str]] = field(default_factory=list)  # (file or folder in career-ops, why it wasn't copied)
    links_added: list[str] = field(default_factory=list)  # jobs saved earlier without a link, which now have one
    texts_added: list[str] = field(default_factory=list)  # jobs saved earlier with no posting text, which now have it
    seen: int = 0  # postings career-ops' scans had found, now in data/seen.txt
    seen_dropped: int = 0  # postings an earlier import put in data/seen.txt that only career-ops' own filters had dropped


def import_career_ops(root: Path, path: Path, today: date | None = None, opener: Opener | None = None,
                      wait: Callable[[float], None] | None = None, reading: Callable[[str], None] | None = None) -> ImportReport:
    """Make a job of each row in the career-ops tracker at `path` (its folder), with the posting text from the row's
    report, and a history from its status changes. Each board career-ops scans that isn't tracked yet is read first,
    through `opener`, and `reading` is told whose ("the Acme board"), since reading many takes a while."""
    today = today or date.today()
    folder = Path(path)
    if folder.name.lower() == "data" and (folder.parent / "data" / "applications.md").is_file():
        folder = folder.parent  # its data/ folder, given for the install: its reports are beside it, not in it
    tracker = _tracker(folder)
    ledger = _ledger(tracker)
    report, imported_rows, reports, report_of = ImportReport(), {}, [], {}  # each job imported now, with its row; each
    # (report, job) to copy; the row each job's report comes from
    rows = _rows(_must_read(tracker))
    # career-ops' scan history (link, ..., title, company) and its inbox (`- [ ] link | company | role | location`)
    history, inbox = (_optional(folder / "data" / name) for name in ("scan-history.tsv", "pipeline.md"))
    inbox_links = _inbox_links(inbox or "", history or "", rows)
    links = link_index(root)
    for row in rows:
        num = row.get("num", "").strip()
        report_file = _report(folder, tracker, row.get("report", ""))
        not_imported = (str(report_file), f"its row ({num}) wasn't imported, so it is kept only here") if report_file else None
        blank = next((what for what in ("company", "role") if not row[what].strip()), None)
        if blank:
            report.skipped.append(Skipped(num, row["company"], row["role"],
                                          f"it has no {blank}, and a job needs one: add it in the tracker, then import again"))
            report.kept_left += [not_imported] if not_imported else []
            continue
        report_text = _optional(report_file) or ""
        text, url, score = _description(folder, report_text), _link(row, report_text), _score(row, report_text)
        text = text or _notes_description(folder, row.get("notes", ""))
        guessed = not url and _name_key(row) in inbox_links  # it only fills a job with none: see add_job
        url = url or inbox_links.get(_name_key(row))
        status = _status(row["status"])
        unknown = None if status else row["status"]
        steps = _history(row, ledger.get(_number(row.get("num", "")), []), status, today)
        status = steps[-1][1]
        # What is there already is never removed: a job saved now is in a folder named after its company and role.
        had = {f"{path.parent.name}/{path.name}" for path in jobs_folder(root).glob(f"{slug_for(row['company'], row['role'])}*/*")}
        try:  # a job already saved is never changed, except that one without a link gains it
            job = add_job(root, row["company"], row["role"], text, today=steps[0][0], url=url, links=links, link_guessed=guessed)
        except JobError as e:
            report.skipped.append(Skipped(num, row["company"], row["role"], str(e)))
            report.kept_left += [not_imported] if not_imported else []
            continue
        if job.link_added:
            report.links_added.append(job.slug)
        if report_file and job.slug in report_of:
            report.kept_left.append((str(report_file), f"its row ({num}) is the same job as row {report_of[job.slug]}, whose report "
                                                       f"{job.slug} keeps, so it is kept only here"))
        elif report_file:
            reports.append((report_file, job))
            report_of[job.slug] = num
        if job.slug in imported_rows:
            saved = load_job(job.folder)
            why = "the same company and role" if same_job(saved["company"], saved["role"]) == _name_key(row) else "the same posting"
            same = f"the same job as row {imported_rows[job.slug]} ({why}), imported as {job.slug}"
            report.skipped.append(Skipped(num, row["company"], row["role"], same if saved.get("status") == status
                                          else f"{same}. It is {status} in this row: if that is where it stands now, run "
                                               f"`uv run jobfarming status {job.slug} {status}`"))
            continue
        if not job.created:
            if score is not None:  # a job imported before scores were kept gains its own
                with suppress(JobError):
                    fill_state(job.folder, CAREER_OPS_SCORE, score)
            if text and fill_description(job.folder, text):  # one imported with no posting text gains it, never replaced
                report.texts_added.append(job.slug)
            why, plain = _already_saved(job, status)
            report.skipped.append(Skipped(num, row["company"], row["role"], why, plain=plain))
            continue
        try:
            for i, (day, name, note) in enumerate(steps):
                if i == 0:
                    note = " ".join(part for part in (_import_note(row, not text, unknown, status), note) if part)
                set_status(job.folder, name, note or None, today=day)
            if score is not None:
                fill_state(job.folder, CAREER_OPS_SCORE, score)
        except BaseException:  # a job saved without its history would be skipped by the next import, never completed
            _remove_new(job.folder, had)
            raise
        imported_rows[job.slug] = num
        report.imported.append(Imported(num, job.slug, row["company"], row["role"], status,
                                        not text, unknown))
    _keep_files(root, folder, reports, report)
    _seen(root, history, report)
    _import_search(root, folder, inbox, report, today, _BoardReader(opener, wait, reading))  # after the jobs, so a posting already imported as one isn't in the pipeline too
    return report


@contextmanager
def _noted(report: ImportReport, failed: str, file: str, error: type[Exception]):
    """Note in the report, with the fix, a part of the import that failed with `error` or because `file` can't be written."""
    try:
        yield
    except error as e:
        report.notes.append(f"{failed}: {e}")
    except OSError as e:
        report.notes.append(f"{failed}: {_unwritable(e, file)}")


def _import_search(root: Path, folder: Path, inbox: str | None, report: ImportReport, today: date, boards: "_BoardReader") -> None:
    """The companies career-ops scans, its search filters (reported only) and the postings waiting in its inbox."""
    portals = _portals(folder, report)
    wanted = _readable(root, _companies(portals.get("tracked_companies"), report), boards, report)
    with _noted(report, "No company was brought over", "data/companies.yaml", ScanError):
        report.companies_tracked, left, already = track_companies(root, wanted)
        report.companies_already_tracked = len(already)  # from an earlier import: only counted
        report.companies_left = left + report.companies_left
    _feeds(root, portals.get("job_boards"), report)
    report.career_ops_filters = _unset(root, _search_filters(folder, portals))
    postings = _inbox(inbox, root, today, report)
    with _noted(report, "The postings in career-ops' inbox weren't brought over", "data/pipeline.yaml", ScanError):
        report.inbox = add_to_pipeline(root, postings) if postings else []


# Each of career-ops' search filters the import reports, and the preference in preferences.yaml it would set. Never copied:
# search settings are the user's (docs/DECISIONS.md), so the skill offers each and adds only what the user agrees to.
FILTER_FIELDS = {
    "title keywords": "title_keywords",
    "titles to leave out": "blocked_title_words",
    "locations always allowed": "remote_regions",
    "your country": "remote_regions",
    "locations allowed": "locations",
    "locations blocked": "blocked_locations",
    "eligibility phrases that rule a posting out": "blocked_location_phrases",
    "eligibility phrases that keep one": "remote_regions",
    "oldest posting, in days": "max_posting_age_days",
    "years of experience": "max_years_required",
}


def _search_filters(folder: Path, portals: dict) -> list[tuple[str, str, list[str]]]:
    """career-ops' search filters, each as (what it is, the preference it would set, its own words). Only for the user to read."""
    def block(value) -> dict:
        return value if isinstance(value, dict) else {}

    def words(value) -> list[str]:
        return [str(w) for w in value if isinstance(w, str) or is_number(w)] if isinstance(value, list) else []

    title, where, eligible = (block(portals.get(key)) for key in ("title_filter", "location_filter", "country_eligibility_filter"))
    profile = _career_profile(folder)
    country = block(profile.get("location")).get("country")
    found = {
        "title keywords": words(title.get("positive")),
        "titles to leave out": words(title.get("negative")),
        "locations always allowed": words(where.get("always_allow")),
        "your country": [str(country)] if isinstance(country, str) and country.strip() and (where or eligible) else [],
        "locations allowed": words(where.get("allow")),
        "locations blocked": words(where.get("block")) + words(where.get("block_hard")),
        "eligibility phrases that rule a posting out": words(eligible.get("exclusionary")),
        "eligibility phrases that keep one": words(eligible.get("inclusive")),
    }
    age = portals.get("max_posting_age_days")
    if is_number(age) and age > 0:
        found["oldest posting, in days"] = [str(age)]
    experience = block(portals.get("experience_filter"))
    if experience.get("enabled") is True:
        years = experience.get("years", block(profile.get("candidate")).get("years_of_experience"))
        stretch = experience.get("stretch_years", 1)  # career-ops' default
        mine = years if is_number(years) else "your years (not found in config/profile.yml)"
        found["years of experience"] = [f"{mine}, plus {stretch} to stretch"]
    return [(name, FILTER_FIELDS[name], value) for name, value in found.items() if value]


def _unset(root: Path, filters: list) -> list:
    """career-ops' filters whose preference the user hasn't set yet (all of them while the profile can't be read): one
    already set was offered before, or is the user's own, and a re-run needn't list it again."""
    try:
        preferences = load_profile(root).preferences
    except ProfileInvalid:
        return filters
    return [f for f in filters if preferences is None or getattr(preferences, f[1]) in (None, [])]


def _career_profile(folder: Path) -> dict:
    """career-ops' config/profile.yml, read only for the user's years of experience and country; {} when it can't be read."""
    path = folder / "config" / "profile.yml"
    return (_yaml_dict(path) if path.is_file() else None) or {}


def _yaml_dict(path: Path) -> dict | None:
    """A career-ops YAML file's fields, or None when it can't be read as fields (not UTF-8, not YAML, or a list)."""
    text = _text(path)
    try:
        data = YAML(typ="safe").load(text) if text is not None else None
    except (YAMLError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _feeds(root: Path, entries, report: ImportReport) -> None:
    """Read each job feed career-ops has turned on, if jobfarming reads it; the rest go in the report, with why."""
    with _noted(report, "No job feed was brought over", "data/feeds.yaml", FeedError):  # and none after it
        for entry in entries if isinstance(entries, list) else []:
            if not isinstance(entry, dict) or entry.get("enabled") is False or not isinstance(entry.get("name"), str):
                continue
            name = one_line(entry["name"])
            fid = feed_id(entry.get("provider") or "") or feed_id(name)
            if fid is None or entry.get("provider") is not None and feed_id(entry["provider"]) != fid:  # a provider with settings of its own, such as startup.jobs
                report.feeds_left.append(name)
                continue
            if add_feed(root, fid)[1]:
                report.feeds_tracked.append(FEEDS[fid].name)


def _unwritable(error: OSError, file: str) -> str:
    return f"{file_trouble('write', file, error)} What is already saved is skipped."


@dataclass
class _BoardReader:
    """Reads boards before the import tracks them, as add-company does: one request a board, pausing between two to the same
    job system."""
    opener: Opener | None
    wait: Callable[[float], None] | None
    reading: Callable[[str], None] | None
    asked: set = field(default_factory=set)

    def problem(self, name: str, link: str) -> str | None:
        """Why the board can't be tracked, with the fix, or None when its jobs can be read."""
        system, _ = find_board(link)
        wait = self.wait or time.sleep
        if system.name in self.asked:
            wait(system.seconds_between)
        self.asked.add(system.name)
        if self.reading:
            self.reading(f"the {name} board")
        board = read_board(link, patient(self.opener or open_board, wait), whole=False)
        if isinstance(board, BoardFailure):  # its fix for a board already tracked doesn't apply: this one isn't
            message, cut, _ = board.message.partition(" If it's a board you track")
            return message.replace("use that link.", "track it with `uv run jobfarming add-company <that link>`.") if cut else message
        if not board.count and system.empty_is_unknown:
            return (f"{system.name} lists no jobs for `{board.name}`, and answers the same for a company it doesn't have. Check the "
                    "name in the link; if it is right, track the company once it has a job open.")
        return None


def _readable(root: Path, wanted: list[tuple[str, str]], boards: _BoardReader, report: ImportReport) -> list[tuple[str, str]]:
    """The wanted companies whose boards are tracked already or can be read now; each of the rest goes in the report with
    why. A board already tracked isn't read again, so a re-import stays quick; one wanted twice is read once."""
    try:
        companies = load_companies(root, feeds=[None])  # none tracked is no problem here
    except ScanError:
        return wanted  # tracking them says why data/companies.yaml can't be read
    tracked = {found[1].link.lower() for c in companies
               if isinstance(c, dict) and isinstance(c.get("board"), str) and (found := find_board(c["board"]))}
    problems: dict[str, str | None] = {}
    readable = []
    for name, link in wanted:
        board = find_board(link)[1].link.lower()
        if board not in tracked and board not in problems:
            problems[board] = boards.problem(name, link)
        if problems.get(board):
            report.companies_left.append((name, f"its board couldn't be read, so it isn't tracked: {problems[board]}"))
        else:
            readable.append((name, link))
    return readable


# The addresses of job systems' APIs career-ops keeps in `api:`, each as the board jobfarming reads.
_API_BOARDS = [
    (re.compile(r"https?://boards-api(\.eu)?\.greenhouse\.io/v1/boards/([^/?#]+)", re.I), "https://job-boards{0}.greenhouse.io/{1}"),
    (re.compile(r"https?://api\.ashbyhq\.com/posting-api/job-board/([^/?#]+)", re.I), "https://jobs.ashbyhq.com/{0}"),
    (re.compile(r"https?://api(\.eu)?\.lever\.co/v0/postings/([^/?#]+)", re.I), "https://jobs{0}.lever.co/{1}"),
    (re.compile(r"https?://api\.gem\.com/job_board/v0/([^/?#]+)", re.I), "https://jobs.gem.com/{0}"),
]


def _as_board(link: str) -> str:
    for api, board in _API_BOARDS:
        if found := api.match(link):
            return board.format(*(part or "" for part in found.groups()))
    return link


def _portals(folder: Path, report: ImportReport) -> dict:
    path = folder / "portals.yml"
    if not path.is_file():
        return {}
    portals = _yaml_dict(path)
    if portals is None:
        report.notes.append("career-ops' portals.yml isn't valid YAML, so no company was brought over: fix it, then import again.")
        return {}
    return portals


def _companies(entries, report: ImportReport) -> list[tuple[str, str]]:
    """Each enabled company with a board on a job system jobfarming reads, as (name, link). The rest go in the report, with why."""
    wanted = []
    for entry in entries if isinstance(entries, list) else []:
        if not isinstance(entry, dict) or not isinstance(entry.get("name"), (str, int)):
            continue
        name = one_line(str(entry["name"]))
        if entry.get("enabled") is False:
            report.companies_disabled += 1
            continue
        links = [_as_board(str(entry[key]).strip()) for key in ("careers_url", "api") if isinstance(entry.get(key), str)]
        link = next((link for link in links if find_board(link)), None)
        if link and find_board(link)[1].name:
            wanted.append((name, link))
        elif link:
            report.companies_left.append((name, f"its link, {link}, doesn't name a company's board: track it with "
                                                "`uv run jobfarming add-company <board link>`"))
        elif links:
            host = urlsplit(links[0]).hostname or links[0]
            report.companies_unreadable.append((name, host))
        else:
            report.companies_left.append((name, "career-ops has no link to its jobs"))
    return wanted


# A posting in career-ops' inbox: waiting (`- [ ]`), or evaluated (`- [x]`), when a waiting one may be another posting.
_INBOX_LINE = re.compile(r"^- \[([ xX])\] (https?://\S+)(.*)$")


def _inbox_lines(inbox: str, waiting: bool) -> list[re.Match]:
    """The inbox's lines still waiting, or with `waiting` False, those evaluated: each its box, link and the rest."""
    return [m for line in inbox.splitlines() if (m := _INBOX_LINE.match(line.strip())) and (m[1] == " ") == waiting]


def _name_key(row: dict):
    return same_job(row.get("company"), row.get("role"))


def _inbox_links(inbox: str, history: str, rows: list[dict]) -> dict:
    """The link career-ops gives each company and role, in its inbox (`- [x] link | company | role`) or its scan history
    (data/scan-history.tsv: link, ..., title, company), when it gives one posting only and the tracker has one row for
    it: a link that might be another posting's is never guessed."""
    found_at = []  # (link, company, role)
    for found in _inbox_lines(inbox, waiting=False):
        cells = [one_line(cell) for cell in found[3].split("|")[1:]] + ["", ""]
        found_at.append((found[2], cells[0], cells[1]))
    found_at += [(cells[0].strip(), cells[4], cells[3]) for line in history.splitlines() if len(cells := line.split("\t")) > 4]
    links: dict = {}
    for link, company, role in found_at:
        key = _name_key({"company": one_line(company), "role": one_line(role)})
        if key is not None and link.startswith(("https://", "http://")) and (posting := posting_key(link)):
            links.setdefault(key, {}).setdefault(posting, link)
    in_rows = Counter(_name_key(row) for row in rows)
    return {key: next(iter(found.values())) for key, found in links.items() if len(found) == 1 and in_rows[key] == 1}


# The statuses career-ops' scan history gives a posting only its own search filters dropped (its
# OBSERVATIONAL_SCAN_HISTORY_STATUSES, plus skipped_experience): career-ops itself offers them again when a setting changes,
# so they aren't seen here either, and jobfarming's own filters check them.
_FILTERED_OUT = {"skipped_title", "skipped_location", "skipped_age", "skipped_no_apply_control", "skipped_content", "skipped_visa",
                 "skipped_country_eligibility", "skipped_experience"}


def _scan_history(text: str) -> tuple[list[str], list[str]]:
    """The links in career-ops' scan history: those it found (added, or skipped for what the posting is, such as expired),
    and those only its own filters dropped. Its status is the column its header names, or the sixth in a file with none."""
    lines = text.splitlines()
    header = lines[0].split("\t") if lines and lines[0].startswith("url\t") else None
    at = header.index("status") if header and "status" in header else 5
    found, filtered = [], []
    for line in lines[1 if header else 0:]:
        cells = [cell.strip() for cell in line.split("\t")]
        if cells[0].startswith(("https://", "http://")):
            (filtered if len(cells) > at and cells[at] in _FILTERED_OUT else found).append(cells[0])
    return found, filtered


def _unsee(root: Path, filtered: list[str], found: list[str]) -> int:
    """Take out of data/seen.txt the lines an earlier import added for postings only career-ops' filters dropped: only in
    a seen.txt the import wrote (it starts with the import's header), and only a line written exactly as the import writes
    such a posting's link. Every other line stays as written, the user's own included, even one naming the same posting
    another way. Returns how many were taken out."""
    path = seen_file(root)
    if not path.is_file():
        return 0
    try:
        text = path.read_bytes().decode("utf-8")
    except UnicodeDecodeError as e:
        raise ScanError(not_utf8("data/seen.txt")) from e
    if not text.startswith(SEEN_HEADER.splitlines()[0]):
        return 0
    still_found = {posting_key(link) for link in found}
    drop = {one_line(link) for link in filtered if posting_key(link) not in still_found}  # as add_seen wrote them
    lines = text.splitlines(keepends=True)
    kept = [line for line in lines if line.strip() not in drop]
    if len(kept) < len(lines):
        write_atomic(path, "".join(kept).encode("utf-8"))
    return len(lines) - len(kept)


def _seen(root: Path, text: str | None, report: ImportReport) -> None:
    """Keep the postings career-ops' scans had found (`text`, its data/scan-history.tsv) as seen, so a scan never lists them
    as new; not those only its own filters dropped, which jobfarming's filters check (and a seen.txt an earlier import
    wrote loses them)."""
    if text == "":
        return
    if text is None:
        report.notes.append("career-ops' data/scan-history.tsv isn't saved as UTF-8, so the postings its scans had found may come "
                            "back as new: save it as UTF-8, then import again.")
        return
    found, filtered = _scan_history(text)
    with _noted(report, "The postings career-ops' scans had found weren't brought over", "data/seen.txt", ScanError):
        report.seen_dropped = _unsee(root, filtered, found)
        report.seen = add_seen(root, found)


def _inbox(text: str | None, root: Path, today: date, report: ImportReport) -> list:
    """The postings still waiting in career-ops' inbox (`text`, its data/pipeline.md), checked by the search filters."""
    if text is None:
        report.notes.append("career-ops' data/pipeline.md isn't saved as UTF-8, so its postings weren't brought over: save it as UTF-8, "
                            "then import again.")
        return []
    waiting = _inbox_lines(text, waiting=True)
    if not waiting:
        return []
    try:
        preferences = load_profile(root).preferences
    except ProfileInvalid:
        report.notes.append("The profile has problems, so the postings in career-ops' inbox weren't checked or brought over: run "
                            "`uv run jobfarming validate`, fix them, then import again.")
        return []
    postings = []
    for found in waiting:
        cells = [one_line(cell) for cell in found[3].split("|")[1:]] + ["", "", ""]
        company, role = cells[0], cells[1]
        location = cells[2] if cells[2] and not cells[2].lower().startswith("posted:") else None
        if not company or not role:
            report.inbox_left.append(found[2])
            continue
        hits = passes_filters({"company": company, "role": role, "description": ""}, preferences)[1]
        postings.append(Found(found[2], company, role, location, today.isoformat(), *filter_result(hits)))
    return postings


# The statuses of a job the user applied to.
_APPLIED = {"Applied", "Responded", "Assessment", "Interview", "Offer", "Hired", "Rejected"}


def _words(name: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", name.casefold())


def _sent_to(folder_name: str, jobs: list) -> tuple[list, list]:
    """The saved jobs a folder in career-ops' output/applied/ is for: those of the company it is named after (its name,
    or at least the first two words of the company's), narrowed to the ones applied to when there are several. Also the
    jobs whose company's name only starts with the folder's one word, which it may be for (Scale, for Scale AI)."""
    words = _words(folder_name)
    starts = [job for job in jobs if job.company and words and _words(job.company)[:len(words)] == words]
    named = [job for job in starts if _words(job.company) == words] or (starts if len(words) > 1 else [])
    applied = [job for job in named if job.status in _APPLIED]
    return (applied if len(named) > 1 and applied else named), ([] if named else starts)


def _copy(source: Path, target: Path) -> bool | None:
    """Copy a file byte for byte, never over another: True if copied, None if the same file is already there, False if
    a different one is. A copy that fails partway is removed, so the next import makes it again."""
    if target.exists():
        return None if target.is_file() and target.read_bytes() == source.read_bytes() else False
    target.parent.mkdir(parents=True, exist_ok=True)
    with source.open("rb") as data, target.open("xb") as copy:
        try:
            shutil.copyfileobj(data, copy)
        except BaseException:
            copy.close()
            target.unlink(missing_ok=True)
            raise
    return True


def _keep(source: Path, job_folder: Path, name: str, report: ImportReport) -> None:
    """Copy one file into a job's folder, and say in the report what became of it. A file that can't be copied is
    listed with the fix, and the import goes on."""
    try:
        copied = _copy(source, job_folder / name)
    except OSError as e:
        report.kept_left.append((str(source), f"it couldn't be copied into {job_folder.name} ({e.strerror}): free some space or "
                                              "close the file, then import again"))
        return
    if copied:
        report.kept.append((job_folder.name, name))
    elif copied is False:
        report.kept_left.append((str(source), f"{job_folder.name} already has a different {name}, which is kept"))


def _keep_files(root: Path, folder: Path, reports: list, report: ImportReport) -> None:
    """Copy into each job's folder its report (career-ops-report.md) and what was sent for it, from career-ops'
    output/applied/<Company>/ (into sent/). A file already there is never replaced; what can't be matched to one job
    is listed with where it is."""
    for source, job in reports:
        _keep(source, job.folder, "career-ops-report.md", report)
    applied = folder / "output" / "applied"
    if not applied.is_dir():
        return
    jobs = list_jobs(root)
    for path in sorted(applied.iterdir()):
        if not path.is_dir():
            if path.is_file():
                report.kept_left.append((str(path), "it isn't in a company's folder, so it can't be matched to a job"))
            continue
        matches, maybe = _sent_to(path.name, jobs)
        if len(matches) != 1:
            if matches:
                why = f"it matches {len(matches)} jobs ({', '.join(job.slug for job in matches)}), so which one is left to you"
            elif maybe:
                why = (f"its name is only the first word of {', '.join(job.slug for job in maybe)}'s company, so whether it is "
                       f"for {'that job' if len(maybe) == 1 else 'one of them'} is left to you")
            else:
                why = "no saved job is for that company"
            report.kept_left.append((str(path), why))
            continue
        inside = folder.resolve()
        for file in sorted(f for f in path.rglob("*") if f.is_file()):
            if not file.resolve().is_relative_to(inside):
                report.kept_left.append((str(file), "it links outside the career-ops folder, so it wasn't read"))
                continue
            _keep(file, jobs_folder(root) / matches[0].slug, "sent/" + file.relative_to(path).as_posix(), report)


def _import_career_ops(root: Path, path: str) -> int:
    try:
        report = import_career_ops(root, Path(path), reading=lambda what: print(f"Reading {what}...", flush=True))
    except CareerOpsError as e:
        return fail(f"[FAIL] {e}")
    except OSError as e:
        return fail(cant("read or write", e, "a file")
                    + " The jobs imported so far are kept, and a second import skips them.")
    named = [(job, f"{one_line(job.company)}: {one_line(job.role)}") for job in report.imported]
    for job, name in named:
        print(f"[NEW] {name} ({job.status}) as {job.slug}")
    for job, name in named:
        if job.no_text:
            print(f"[NOTE] {name} has no posting text: paste it into data/jobs/{job.slug}/description.txt before its fit report.")
        if job.unknown_status:
            print(f"[NOTE] {name} was `{one_line(job.unknown_status)}` in career-ops, which jobfarming has no status for, so it "
                  f"is {job.status}: set it with `uv run jobfarming status {job.slug} <status>`.")
    for row in report.skipped:
        if not row.plain:
            print(f"[SKIP] Row {one_line(row.row)}, {one_line(row.company)}: {one_line(row.role)}: {one_line(row.reason)}")
    plain = sum(row.plain for row in report.skipped)
    if plain:
        print(f"[SKIP] {plural(plain, 'row')} {verb(plain, 'was', 'were')} already saved as jobs, by an earlier import or by you: "
              f"{verb(plain, 'it', 'each')} was left as it was.")
    if report.links_added:
        n = len(report.links_added)
        print(f"[LINK] {plural(n, 'job')} saved without a link now {verb(n, 'has its', 'have their')} posting's "
              f"link from career-ops: {', '.join(report.links_added)}.")
    if report.texts_added:
        n = len(report.texts_added)
        print(f"[TEXT] {plural(n, 'job')} saved with no posting text now {verb(n, 'has its', 'have their')} posting's text "
              f"from career-ops: {', '.join(report.texts_added)}.")
    if report.seen:
        print(f"[SEEN] {plural(report.seen, 'posting')} career-ops' scans had found {verb(report.seen, 'is', 'are')} "
              "in data/seen.txt: a scan won't list them as new.")
    if report.seen_dropped:
        n = report.seen_dropped
        print(f"[SEEN] {plural(n, 'posting')} only career-ops' own search filters had dropped {verb(n, 'was', 'were')} taken out "
              f"of data/seen.txt: a scan checks {verb(n, 'it', 'them')} against yours.")
    _print_kept(report)
    _print_search(report)
    summary = f"Imported {plural(len(report.imported), 'application')} from career-ops"
    if report.skipped:
        rows = len(report.skipped)
        summary += f"; {plural(rows, 'row')} {verb(rows, 'was', 'were')} skipped (above)"
    print(summary + ".")
    return 0


def _print_kept(report) -> None:
    """The files copied from career-ops into job folders (each job's report and what was sent), and those left where they are."""
    if report.kept:
        by_job = {}
        for slug, name in report.kept:
            by_job.setdefault(slug, []).append(one_line(name))
        jobs = ", ".join(f"{slug} ({', '.join(names)})" for slug, names in by_job.items())
        print(f"[KEPT] {plural(len(report.kept), 'file')} from career-ops copied into job folders: {jobs}.")
    for where, why in report.kept_left:
        print(f"[LEFT] {one_line(where)}: {one_line(why)}. Copy it into the job's folder by hand, or keep it somewhere else "
              "before career-ops is removed.")


def _print_search(report) -> None:
    """What the import brought over of career-ops' search: the companies it scans and the postings waiting in its inbox."""
    tracked = report.companies_tracked
    if tracked:
        names = ", ".join(one_line(name) for name in tracked)
        print(f"[TRACK] Now tracking {plural(len(tracked), 'company', 'companies')} career-ops scans: {names}. "
              "`uv run jobfarming scan` reads their boards.")
    if report.feeds_tracked:
        n, names = len(report.feeds_tracked), ", ".join(report.feeds_tracked)
        print(f"[TRACK] Now reading {plural(n, 'job feed')} career-ops reads: {names}. `uv run jobfarming scan` reads "
              f"{verb(n, 'it', 'them')} after the boards.")
    for name, why in report.companies_left:
        print(f"[LEFT] {one_line(name)}: {one_line(why)}")
    if report.companies_unreadable:
        n, names = len(report.companies_unreadable), ", ".join(f"{one_line(c)} ({one_line(h)})" for c, h in report.companies_unreadable)
        print(f"[LEFT] {plural(n, 'company', 'companies')} career-ops scans {verb(n, 'has its', 'have their')} jobs on a site "
              f"jobfarming can't read yet, so {verb(n, 'it isn', 'they aren')}'t tracked: {names}. Paste a posting from there to add it.")
    if report.feeds_left:
        n = len(report.feeds_left)
        print(f"[LEFT] {plural(n, 'job feed')} career-ops reads {verb(n, 'is one', 'are ones')} jobfarming can't read yet: "
              f"{', '.join(one_line(name) for name in report.feeds_left)}.")
    if report.companies_disabled:
        n = report.companies_disabled
        print(f"[NOTE] {plural(n, 'company', 'companies')} turned off in career-ops {verb(n, 'was', 'were')} left out.")
    if report.companies_already_tracked:
        n = report.companies_already_tracked
        print(f"[NOTE] {plural(n, 'company', 'companies')} career-ops scans {verb(n, 'was', 'were')} already tracked.")
    if report.inbox:
        n, (passed, _) = len(report.inbox), passed_and_skipped(report.inbox)
        print(f"[PIPELINE] {plural(n, 'posting')} waiting in career-ops' inbox {verb(n, 'was', 'were')} added to "
              f"data/pipeline.yaml; {passed} passed your search filters. `/jobfarming scan` shows them.")
    for link in report.inbox_left:
        print(f"[LEFT] {one_line(link)}: waiting in career-ops' inbox with no company or role, so it isn't in the pipeline. "
              "Add it with `/jobfarming add-job` and this link.")
    if report.career_ops_filters:
        print("[NOTE] career-ops' search filters weren't copied, since they're your settings. Set the ones you want in "
              "data/profile/preferences.yaml, in the preference after each:")
        for name, preference, words in report.career_ops_filters:
            print(f"[NOTE]   {name} ({preference}): {', '.join(one_line(w) for w in words)}")
    for note in report.notes:
        print(f"[NOTE] {one_line(note)}")


COMMANDS = {"import-career-ops": lambda root, args: _import_career_ops(root, args.path)}
