"""The job store's commands: add-job, check-open, status and jobs."""

from datetime import date
from pathlib import Path

from jobfarming.basics import NAMES_EXAMPLE, NO_JOBS
from jobfarming.documents.commands import document_notes, has_documents
from jobfarming.jobs import (
    STATUSES,
    JobError,
    add_job,
    find_by_link,
    find_job,
    fit_status,
    jobs_folder,
    list_jobs,
    load_job,
    posting_key,
    record_check,
    set_status,
)
from jobfarming.output import cant, fail, parse_json, user_path
from jobfarming.profile import ProfileInvalid, load_profile
from jobfarming.search import Closed, Fetched, Open, check_open, fetch_job, posting_link, web_address


def _names(root: Path, names_file: str | None) -> dict | str:
    """Company and role from a names file (the skill writes it, so names from a posting never reach a shell), or the error."""
    if names_file is None:
        return {}
    path = user_path(root, names_file)
    fix = f"[FAIL] The names file should be JSON like {NAMES_EXAMPLE} (either may be left out): fix {path}."
    try:
        names = parse_json(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return fix
    if not isinstance(names, dict) or set(names) - {"company", "role"} or not all(isinstance(v, str) for v in names.values()):
        return fix
    return names


def _add_job(root: Path, company: str | None, role: str | None, description_file: str | None, url: str | None,
             names_file: str | None = None, link: str | None = None) -> int:
    found = None
    names = _names(root, names_file)
    if isinstance(names, str):
        return fail(names)
    company, role = company or names.get("company"), role or names.get("role")
    if url is not None:
        if not url.strip():
            return fail("[FAIL] The link is empty. Give the link to one job posting.")

        url = posting_link(url)
        saved = find_by_link(root, url)
        if saved:  # already saved: no need to read it again, or to ask for its company
            return _already_saved(saved)
        found = fetch_job(url)
        if isinstance(found, Closed):
            return fail(f"[CLOSED] {found.reason} Nothing was saved.")
        if not isinstance(found, Fetched):
            return fail(f"[FALLBACK] {found.reason}")
        description, company, role = found.text, company or found.company, role or found.title
        if not company:
            return fail(f"[FAIL] {found.source} doesn't name the company. Ask the user for it, and give it in a names file.")
    else:
        path = user_path(root, description_file)
        try:
            description = path.read_text(encoding="utf-8-sig")
        except (OSError, UnicodeDecodeError) as e:
            return fail(cant("read", e, path))
        if not description.strip():
            return fail(f"[FAIL] {path} is empty. Save the job description in it first.")
        if link and link.strip():
            url = web_address(link)
            if url is None:
                return fail("[FAIL] --link should be the job's web address, like https://careers.globex.com/jobs/42. "
                            "Copy it from the browser's address bar, or leave --link out.")
    try:
        job = add_job(root, company or "", role or "", description, url=url)
        if job.created and found is not None and found.listed:
            record_check(job.folder, True)  # its job system just served it: open today
    except JobError as e:
        return fail(f"[FAIL] {e}")
    except OSError as e:
        return fail(cant("write", e, root / "data" / "jobs"))
    if job.created:
        print(f"Saved the job in {job.folder}")
        return 0
    return _already_saved(job)


def _already_saved(job) -> int:
    report = {
        "done": "It already has a fit report: reuse it.",
        "unchecked": "Its fit.json hasn't passed the check yet: run `fit` on it and fix what fails.",
        "none": "It has no fit report yet.",
    }[fit_status(job.folder)]
    changed = "its link was added, nothing else was changed" if job.link_added else "nothing was changed"
    print(f"This job is already saved in {job.folder}; {changed}. {report}")
    return 0


def _check_open(root: Path, job: str) -> int:
    try:
        folder = find_job(root, job)
        state = load_job(folder)
    except JobError as e:
        return fail(f"[FAIL] {e}")
    if not isinstance(state.get("url"), str) or not state["url"].strip():
        return fail("[UNKNOWN] This job was saved without a link. Open the job's page to check by hand, or add its link: "
                    "run add-job again with --link. Nothing was changed.")
    found = check_open(state["url"], was_listed=state.get("open") is True)
    if not isinstance(found, (Open, Closed)):
        last = ""
        if isinstance(state.get("open"), bool) and state.get("checked"):
            last = f": the last answer, {'open' if state['open'] else 'closed'} on {state['checked']}, is still recorded"
        return fail(f"[UNKNOWN] {found.reason} Nothing was changed{last}.")
    try:
        record_check(folder, isinstance(found, Open))
    except JobError as e:
        return fail(f"[FAIL] {e}")
    except OSError as e:
        return fail(cant("write", e, folder / "state.yaml"))
    print("[OPEN] The job is still open." if isinstance(found, Open) else f"[CLOSED] {found.reason}")
    return 0


def _status(root: Path, job: str, status: str, note: str | None, note_file: str | None) -> int:
    if note_file is not None:
        path = user_path(root, note_file)
        try:
            note = path.read_text(encoding="utf-8-sig")
        except (OSError, UnicodeDecodeError) as e:
            return fail(cant("read", e, note_file))
    try:
        folder = find_job(root, job)
        before = load_job(folder).get("status")
        name, changed = set_status(folder, status, note)
        state = load_job(folder)
    except JobError as e:
        return fail(f"[FAIL] {e}")
    except OSError as e:
        return fail(cant("write", e, folder / "state.yaml"))
    if not changed:
        since = next((e["date"] for e in reversed(state.get("history") or []) if str(e["status"]).lower() == name.lower()), None)
        print(f"[OK] {state['company']}, {state['role']} is already {name}"
              f"{f', since {since}' if since else ''}; nothing was changed.")
        return 0
    print(f"[OK] {state['company']}, {state['role']}: {name} on {date.today().isoformat()}.")
    stages = STATUSES[:STATUSES.index("Hired") + 1]  # in order; Rejected and Discarded can follow any of them
    if before in stages and name in stages and stages.index(name) < stages.index(before):
        print(f"[NOTE] It was at {before}, a later stage than {name}. If that was a slip, run `status {folder.name} {before}`.")
    if name == "Applied":
        from jobfarming.followups import keep_sent

        try:
            out, copied = keep_sent(folder)
        except OSError as e:
            return fail(cant("copy what was sent into", e, folder / "sent"))
        if copied:
            print(f"[KEPT] A copy of what you sent is in {out}: {', '.join(copied)}.")
    return 0


JOBS_WIDTH = 100  # the widest line `jobs` prints, so its table fits a usual terminal


def _jobs(root: Path) -> int:
    rows = list_jobs(root)
    if not rows:
        print(NO_JOBS)
        return 0
    readable = [r for r in rows if r.problem is None]
    # The job's name is its company and role, and what `status`, `fit` and the rest take, so it is shown whole and once:
    # last, so the other columns line up whatever its length, and on a line of its own when the row would pass 100 columns.
    table = [("Verdict", "Status", "Changed", "Job")]
    table += [(r.verdict or (f"{r.score:.1f}/5 career-ops" if r.score is not None else "-"), r.status or "-", r.changed or "-", r.slug)
              for r in readable]
    widths = [max(len(row[i]) for row in table) for i in range(3)]
    for *cells, name in table:
        start = "  ".join(cell.ljust(w) for cell, w in zip(cells, widths, strict=True))
        print(f"{start}  {name}" if len(start) + 2 + len(name) <= JOBS_WIDTH else f"{start.rstrip()}\n  {name}")
    _note_documents(root, readable)
    _note_same_links(readable)
    for r in rows:
        if r.problem is not None:
            print(f"[FAIL] {r.slug}: {r.problem}")
    return 0 if len(readable) == len(rows) else 1


FINAL_STATUSES = ("Hired", "Rejected", "Discarded")  # nothing more is sent for these


def _note_documents(root: Path, rows: list) -> None:
    """Note each job's CV, cover letter or answers that no longer pass the trace check, so an outdated one isn't sent. Only
    the jobs with documents are read, and the profile once; not those of an application that is over (FINAL_STATUSES)."""
    folders = [jobs_folder(root) / r.slug for r in rows
               if r.status not in FINAL_STATUSES and has_documents(jobs_folder(root) / r.slug)]
    if not folders:
        return
    try:
        profile = load_profile(root)
    except ProfileInvalid:
        print("[NOTE] The jobs' CVs, cover letters and answers weren't checked, since the profile has problems: run "
              "`jobfarming validate` and fix them.")
        return
    for folder in folders:
        try:
            job = load_job(folder)
        except JobError:
            continue  # listed below with its fix
        for note in document_notes(folder, job, profile):
            print(f"[NOTE] {note}")


def _note_same_links(rows: list) -> None:
    """Note each job whose link names the posting another saved job's does (two saves of one job, as before the job store
    told them apart), with how to set it aside. The one to keep is the first with a status still going; nothing is changed."""
    by_posting = {}
    for r in rows:
        if key := posting_key(r.url):
            by_posting.setdefault(key, []).append(r)
    for same in by_posting.values():
        keep = next((r for r in same if r.status not in (None, "Discarded")), same[0])
        for r in same:
            if r is not keep and r.status != "Discarded":
                print(f"[NOTE] {r.slug} has the same link as {keep.slug}. If they are one job, set this one aside with "
                      f"`jobfarming status {r.slug} Discarded`: its files are kept.")


COMMANDS = {
    "add-job": lambda root, args: _add_job(root, args.company, args.role, args.description_file, args.url, args.names_file, args.link),
    "check-open": lambda root, args: _check_open(root, args.job),
    "status": lambda root, args: _status(root, args.job, args.status, args.note, args.note_file),
    "jobs": lambda root, args: _jobs(root),
}
