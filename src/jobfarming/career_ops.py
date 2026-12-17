"""A one-time import of a search kept in career-ops (github.com/santifer/career-ops): each row of its application
tracker becomes a job, with its status. Profile facts are never taken from career-ops' files."""

import re
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from jobfarming.jobs import JobError, add_job, find_by_link, load_job, set_status, write_yaml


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


def _tracker(folder: Path) -> Path:
    """career-ops' tracker in its folder: data/applications.md, or applications.md in an older install."""
    for tracker in (folder / "data" / "applications.md", folder / "applications.md"):
        if tracker.is_file():
            return tracker
    raise CareerOpsError(f"There's no career-ops tracker in {folder}: it would be data/applications.md there. "
                         "Give the folder career-ops is installed in, the one with its data/ folder.")


def _rows(text: str) -> list[dict]:
    """The tracker's rows, each as {field: cell}, its columns found by their headers."""
    columns, rows = None, []
    for line in text.splitlines():
        if not line.startswith("|"):
            continue
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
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
_POINTER = re.compile(r"See (jds/[^\s/\\]+) for the full archive\b.*")


def _inside(folder: Path, path: Path) -> Path | None:
    """The file at `path`, if it is inside the career-ops folder: a link in the tracker never reads anything else."""
    path = path.resolve()
    return path if path.is_relative_to(folder.resolve()) and path.is_file() else None


def _report(folder: Path, tracker: Path, report_cell: str) -> str:
    """The text of the row's report, or nothing if it has none."""
    link = _LINK.search(report_cell)
    report = link and _inside(folder, tracker.parent / link.group(1))
    return report.read_text(encoding="utf-8") if report else ""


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
    pointer = _POINTER.fullmatch(body)
    if pointer:
        saved = _inside(folder, folder / pointer.group(1))
        body = saved.read_text(encoding="utf-8").strip() if saved else ""
    return body + "\n" if body else ""


def _link(row: dict, report: str) -> str | None:
    """The posting's link: the tracker's URL column, or the report's URL line (career-ops writes `(pasted)` there for
    a posting pasted as text)."""
    cell = row.get("url", "").strip()
    if cell.startswith(("https://", "http://")):
        return cell
    found = _URL.search(report)
    return found.group(1) if found else None


def _day(text: str) -> date | None:
    try:
        return date.fromisoformat(text.strip())
    except ValueError:
        return None


def _number(text: str) -> int | None:
    text = text.replace("**", "").strip()
    return int(text) if text.isdigit() else None


def _ledger(tracker: Path) -> dict[int, list[tuple[date, str | None, str | None, str]]]:
    """career-ops' status changes (status-log.tsv, next to the tracker), by row number, oldest first: each
    (day, from, to, note), with the statuses as jobfarming's or None. A line that can't be read is left out."""
    path = tracker.parent / "status-log.tsv"
    changes = {}
    if not path.is_file():
        return changes
    for line in path.read_text(encoding="utf-8").splitlines():
        cells = line.split("\t") + [""] * 6
        num, day = _number(cells[0]), _day(cells[1])
        if num is None or day is None:
            continue
        changes.setdefault(num, []).append((day, _status(cells[2]), _status(cells[3]), cells[5].strip()))
    for rows in changes.values():
        rows.sort(key=lambda change: change[0])
    return changes


def _history(row: dict, changes: list, status: str, today: date) -> list[tuple[date, str, str]]:
    """The job's history as (day, status, note): one entry for each status change in the ledger, from the status it
    left first, dated the tracker's day; or, with none, the tracker's status on its day. The tracker has the last word."""
    day = _day(row.get("date", "")) or today
    steps = []
    if changes and changes[0][1]:
        steps.append((day, changes[0][1], ""))
    steps += [(when, to, note) for when, _, to, note in changes if to]
    if not steps or steps[-1][1] != status:
        steps.append((day if not steps else today, status, ""))
    return steps


def _import_note(row: dict, no_text: bool, unknown_status: str | None) -> str:
    score = row.get("score", "").replace("**", "").strip()
    where = f"row {row.get('num', '').strip()}" + (f", score {score}" if score[:1].isdigit() else "")
    parts = [f"Imported from career-ops ({where})."]
    notes = row.get("notes", "").strip()
    if notes:
        parts.append(f"Its notes there: {notes}" + ("" if notes[-1] in ".!?" else "."))
    if unknown_status:
        parts.append(f"Its status there was `{unknown_status}`, so it was imported as Evaluated.")
    if no_text:
        parts.append("No posting text was found there: paste it into description.txt before a fit report.")
    return " ".join(parts)


@dataclass(frozen=True)
class Imported:
    row: str  # its number in the career-ops tracker
    slug: str
    company: str
    role: str
    status: str
    no_text: bool  # no posting text was found, so its description is empty
    unknown_status: str | None  # the tracker's status, when it isn't one career-ops has, so the job is Evaluated


@dataclass(frozen=True)
class Skipped:
    row: str
    company: str
    role: str
    reason: str


@dataclass(frozen=True)
class ImportReport:
    imported: list[Imported] = field(default_factory=list)
    skipped: list[Skipped] = field(default_factory=list)  # each with why: a job already saved is never changed


def import_career_ops(root: Path, path: Path, today: date | None = None) -> ImportReport:
    """Make a job of each row in the career-ops tracker at `path` (its folder), with the posting text from the row's
    report, and a history from its status changes."""
    today = today or date.today()
    folder = Path(path)
    tracker = _tracker(folder)
    ledger = _ledger(tracker)
    report = ImportReport()
    for row in _rows(tracker.read_text(encoding="utf-8")):
        num = row.get("num", "").strip()
        blank = next((what for what in ("company", "role") if not row[what].strip()), None)
        if blank:
            report.skipped.append(Skipped(num, row["company"], row["role"],
                                          f"it has no {blank}, and a job needs one: add it in the tracker, then import again"))
            continue
        report_text = _report(folder, tracker, row.get("report", ""))
        text, url = _description(folder, report_text), _link(row, report_text)
        status = _status(row["status"])
        unknown = None if status else row["status"].replace("**", "").strip()
        status = status or "Evaluated"
        steps = _history(row, ledger.get(_number(row.get("num", "")), []), status, today)
        # The link goes in only once the job is new: add_job would give it to a job already saved without one.
        try:
            job = find_by_link(root, url) or add_job(root, row["company"], row["role"], text, today=steps[0][0])
        except JobError as e:
            report.skipped.append(Skipped(num, row["company"], row["role"], str(e)))
            continue
        if not job.created:
            report.skipped.append(Skipped(num, row["company"], row["role"], f"already saved as {job.slug}"))
            continue
        if url:
            state = load_job(job.folder)
            state["url"] = url
            write_yaml(job.folder / "state.yaml", state)
        for i, (day, name, note) in enumerate(steps):
            if i == 0:
                note = " ".join(part for part in (_import_note(row, not text, unknown), note) if part)
            set_status(job.folder, name, note or None, today=day)
        report.imported.append(Imported(num, job.slug, row["company"], row["role"], status,
                                        not text, unknown))
    return report
