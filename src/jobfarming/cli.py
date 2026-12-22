"""Command line entry point: `uv run jobfarming <command>`."""

import argparse
import os
import re
import sys
from pathlib import Path

from jobfarming.health import health_check
from jobfarming.setup import SetupError, run_setup


def _repo_root(start: Path) -> Path | None:
    """The jobfarming checkout containing `start`, so data never lands in a subfolder."""
    for folder in (start, *start.parents):
        project = folder / "pyproject.toml"
        if project.is_file() and 'name = "jobfarming"' in project.read_text(encoding="utf-8"):
            return folder
    return None


def _report(root: Path) -> int:
    checks = health_check(root)
    for c in checks:
        line = f"[ok]   {c.name}" if c.ok else f"[FAIL] {c.name}: {c.fix}"
        print(line)
        if c.ok and c.note:
            print(f"       {c.note}")
    failed = sum(not c.ok for c in checks)
    print("All checks passed." if not failed else f"{failed} check(s) failed.")
    return 1 if failed else 0


NO_PROFILE = "No profile yet. In Claude Code, type `/jobfarming import` and give Claude your CV."


def _validate(root: Path) -> int:
    # Imported here, not at the top: it needs the dependencies, and `doctor` must still run without them.
    from jobfarming.profile import load_profile, profile_folder, validate

    if not any(profile_folder(root).glob("*.yaml")):
        print(NO_PROFILE)
        return 0
    problems = validate(root)
    for p in problems:
        where = f"{p.file} > {p.entry}" if p.entry else p.file
        print(f"[FAIL] {where}: {p.message}")
    if problems:
        print(f"{len(problems)} problem(s) in {profile_folder(root)}.")
        return 1
    count = sum(len(entries) for entries in load_profile(root).sections.values())
    print(f"Profile is valid ({count} entries).")
    return 0


def _user_path(root: Path, file: str) -> Path:
    """A path as the user gave it; a relative one that isn't there from here is read from the repo root."""
    path = Path(file)
    if not path.is_absolute() and not path.exists() and (root / path).exists():
        return root / path
    return path


def _parse_json(text: str):
    """What the JSON text holds. Raises ValueError if it isn't JSON, or holds half an emoji, which no file can be written with."""
    import json

    value = json.loads(text)
    try:
        json.dumps(value, ensure_ascii=False).encode("utf-8")
    except UnicodeEncodeError as e:
        raise ValueError(f"it holds a broken character, {ascii(e.object[e.start:e.end])}, such as half an emoji") from None
    return value


def _load_checked(root: Path, file: str, rendering: bool = False):
    """The document in `file` and its trace results, or None after printing what's wrong and how to fix it.
    With `rendering`, a document that itself is broken also loses the files rendered from it before."""
    from jobfarming.jobs import JobError, load_job
    from jobfarming.profile import ProfileInvalid, load_profile
    from jobfarming.trace import check_document

    path = _user_path(root, file)
    try:
        document = _parse_json(path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        print(f"[FAIL] {path} doesn't exist. Check the path.")
        return None
    except OSError as e:
        print(f"[FAIL] {path} can't be read ({e.strerror}). Close it if it's open in another program, then run this again.")
        return None
    except ValueError as e:
        print(f"[FAIL] {path} can't be read as JSON ({e}). Write it again as JSON.")
        if rendering:
            _discard_outputs(root, path)
        return None
    if not isinstance(document, dict):
        print(f"[FAIL] {path} should hold one JSON object: `headline` and `sections` for a CV, `paragraphs` for a cover letter, `answers` for application answers.")
        if rendering:
            _discard_outputs(root, path)
        return None
    try:
        profile = load_profile(root)
        job = load_job(path.parent) if (path.parent / "state.yaml").exists() else None
    except ProfileInvalid as e:
        print(_profile_invalid(e))
        return None
    except JobError as e:
        print(f"[FAIL] {e}")
        return None
    kind = path.stem.lower()
    if job is not None and MOCK_FILE.fullmatch(path.name):
        print(f"[FAIL] {path} has its own check: run `uv run jobfarming mock data/jobs/{path.resolve().parent.name}/{path.name}`.")
        return None
    if job is not None and kind in ("fit", "prep"):
        print(f"[FAIL] {path} has its own check: run `uv run jobfarming {kind} {path.resolve().parent.name}`.")
        return None
    problem = _shape_problem(document, kind, job)
    if problem:
        print(f"[FAIL] {path} {problem}")
        if rendering:
            _discard_outputs(root, path)
        return None
    # A cover letter or an application answer may cite `job`: the company and role names, and nothing else about the job.
    # A CV may not: there a title or company named from the job reads as the user's own history.
    # An answer may also cite the job's description (a question such as "Why this company?") and the user's preferences.
    sources = {"job": f"{job['company']}\n{job['role']}"} if kind in ("cover", "answers") else {}
    if kind == "answers":
        description = path.parent / "description.txt"
        try:
            sources["job-description"] = description.read_text(encoding="utf-8-sig") if description.exists() else ""
        except (OSError, UnicodeDecodeError) as e:
            print(f"[FAIL] Can't read {description} ({e}). Close it if it's open in another program, and keep it as UTF-8 text.")
            return None
        if profile.preferences is not None:
            sources["preferences"] = _asked_on_forms(profile.preferences)
    return document, profile, job, kind, check_document(
        document, profile, sources, letter=kind == "cover", apart=("job-description", "preferences") if kind == "answers" else ())


def _asked_on_forms(preferences) -> str:
    """The preferences an application form asks about. The others (search filters, deal-breakers, target roles) are the
    user's own business, and a number or title from one of them would read as experience."""
    said = [preferences.work_authorization or "", *preferences.locations]
    if salary := preferences.min_salary:
        symbol = {"USD": "$", "EUR": "€", "GBP": "£"}.get(salary.currency.upper(), "")
        said.append(f"{salary.amount} {salary.currency} {symbol}{salary.amount} per {salary.period}")
    return "\n".join(said)


# The documents jobfarming renders, by file name: what a job's state file calls each, and the file made from it.
# An HTML page is also printed to a PDF next to it.
OUTPUTS = {"cv": ("cv", ".html"), "cover": ("cover-letter", ".html"), "answers": ("answers", ".txt")}


def _output(path: Path) -> tuple[str, Path]:
    """What a job's state file calls the document in `path`, and the file rendered from it. Any other name is a CV."""
    name, suffix = OUTPUTS.get(path.stem.lower(), OUTPUTS["cv"])
    return name, path.with_suffix(suffix)


def _discard_outputs(root: Path, path: Path) -> None:
    """Remove what was rendered from a document that no longer passes, and its done mark: it would show the old
    version. Only for the documents jobfarming renders (see OUTPUTS) in `data/`; any other file is the user's."""
    from jobfarming.jobs import JobError, record_output

    if path.stem.lower() == "answers" and not (path.parent / "state.yaml").exists():
        return  # jobfarming writes answers only in a job's folder
    if path.stem.lower() not in OUTPUTS or not path.resolve().is_relative_to((root / "data").resolve()):
        return
    name, out = _output(path)
    try:
        if (path.parent / "state.yaml").exists():
            record_output(path.parent, name, done=False)
    except JobError as e:
        print(f"[FAIL] {e}")
    except OSError as e:
        print(f"[FAIL] Can't update {e.filename or path.parent / 'state.yaml'} ({e.strerror}). Close it if it's open in another program.")
    for old in [out.with_suffix(".pdf"), out] if out.suffix == ".html" else [out]:
        try:
            _clear(old)
        except OSError as e:  # the other file still goes
            print(f"[FAIL] Can't remove the old {e.filename or old} ({e.strerror}). Close it if it's open in another program.")


def _as_rendered(out: Path) -> Path:
    """A copy of the file as jobfarming last wrote it, to tell whether the user has changed theirs since."""
    return out.with_name(f".{out.name}.rendered")


def _write_output(out: Path, content: bytes) -> None:
    """Write a rendered file in place of the last one, keeping a version the user changed."""
    _clear(out)
    _as_rendered(out).write_bytes(content)
    out.write_bytes(content)


def _clear(out: Path) -> None:
    """Remove the last rendered file. One the user changed, or made themselves, is moved aside instead, never lost."""
    rendered = _as_rendered(out)
    if out.exists():
        made_here = rendered.exists()
        if made_here and rendered.read_bytes() == out.read_bytes():
            out.unlink()
        else:
            n, kept = 1, out.with_name(f"{out.stem}-edited{out.suffix}")
            while kept.exists():
                n += 1
                kept = out.with_name(f"{out.stem}-edited-{n}{out.suffix}")
            out.rename(kept)
            changed = f"You had changed {out.name}" if made_here else f"{out.name} was there already and may be yours"
            print(f"[NOTE] {changed}: {'your' if made_here else 'that'} version is kept in {kept}.")
    rendered.unlink(missing_ok=True)


def _shape_problem(document: dict, name: str, job) -> str | None:
    """Why a document can't be checked as the kind its file name says, or None. cover.json is a letter, answers.json
    application answers; any other name is a CV."""
    if job is not None and name not in OUTPUTS:
        return "is in a job's folder, where the CV is `cv.json` and the cover letter `cover.json`, and the application answers `answers.json`. Rename it to one of those."
    if name == "answers":
        if job is None:
            return "holds application answers, so they belong in a job's folder (`data/jobs/<job>/answers.json`), where they can name the job."
        if not document.get("answers"):
            return 'has no answers. Write them as `answers`, a list of {"question": ..., "answer": [lines]}.'
        return None
    if name == "cover":
        if job is None:
            return "is a cover letter, so it belongs in a job's folder (`data/jobs/<job>/cover.json`), where it can name the job."
        if set(document) - {"paragraphs"}:
            return "is a cover letter: it holds only `paragraphs`, a list of lines."
        if not document.get("paragraphs"):
            return "has no paragraphs. Write the letter's paragraphs as lines in `paragraphs`."
        return None
    if "paragraphs" in document:
        return "is a CV, so it has no `paragraphs`. A cover letter goes in `cover.json` in the job's folder."
    if "answers" in document:
        return "is a CV, so it has no `answers`. Application answers go in `answers.json` in the job's folder."
    if not document.get("sections"):
        return "has no sections. Write the CV's sections, each with a heading and items."
    return None


def _print_failures(results) -> int:
    failed = [(where, r) for where, r in results if r.status == "fail"]
    for where, r in failed:
        print(f"[FAIL] {where}: {r.line.text}")
        for reason in r.reasons:
            print(f"       - {reason}")
    return len(failed)


def _trace(root: Path, file: str) -> int:
    loaded = _load_checked(root, file)
    if loaded is None:
        return 1
    *_, results = loaded
    failed = _print_failures(results)
    checked = sum(r.status != "unchecked" for _, r in results)
    unchecked = len(results) - checked
    print(
        f"{checked - failed} of {checked} line(s) passed."
        + (f" {unchecked} more line(s) state no fact, so there was nothing to check." if unchecked else "")
        + (" Fix or remove the failing lines." if failed else "")
    )
    return 1 if failed else 0


def _render(root: Path, file: str) -> int:
    from jobfarming.jobs import record_output
    from jobfarming.render import render_answers, render_cover_letter, render_cv

    if Path(file).suffix.lower() != ".json":
        print(f"[FAIL] {file} should be the document, a .json file. What is rendered from it is written next to it.")
        return 1
    loaded = _load_checked(root, file, rendering=True)
    if loaded is None:
        return 1
    document, profile, job, kind, results = loaded
    name, out = _output(_user_path(root, file))
    if _print_failures(results):
        print("[FAIL] Not rendered: every line must pass the trace check first. Fix or remove the lines above.")
        _discard_outputs(root, _user_path(root, file))
        return 1
    try:
        if kind == "answers":
            rendered = render_answers(document)
        elif kind == "cover":
            rendered = render_cover_letter(document, profile.contact, job["company"], job["role"])
        else:
            rendered = render_cv(document, profile.contact)
        if kind != "answers":
            _clear(out.with_suffix(".pdf"))  # first, so that whatever fails next, no outdated PDF is left to send
        _write_output(out, rendered.replace("\n", os.linesep).encode("utf-8"))
        if job:
            record_output(out.parent, name)
        if kind != "answers":
            return _print_pdf(rendered, out)
    except OSError as e:
        print(f"[FAIL] Can't write {e.filename or out} ({e.strerror}). Close it if it's open in another program, then run this again.")
        return 1
    print(f"Written to {out}")
    if kind == "answers":
        _print_lengths(document)
    return 0


def _print_pdf(html: str, page: Path) -> int:
    """Print the page just written to a PDF next to it. The last PDF is already gone."""
    from jobfarming.pdf import PdfError, print_pdf

    out = page.with_suffix(".pdf")
    try:
        printed = print_pdf(html)
    except PdfError as e:
        print(f"Written to {page}")
        print(f"[FAIL] No PDF was made. {e} Then render this again.")
        return 1
    _write_output(out, printed)
    print(f"Written to {out} and {page}")
    return 0


def _print_lengths(document: dict) -> None:
    """The length of each answer as it will be pasted: forms often set a limit in words or characters."""
    from jobfarming.fetch import one_line

    for item in document["answers"]:
        answer = "\n\n".join(line["text"] for line in item["answer"])
        print(f"  {one_line(item['question'])} ({len(answer.split())} words, {len(answer)} characters)")


def _check_import(root: Path) -> int:
    from jobfarming.profile import ProfileInvalid, load_profile, profile_folder
    from jobfarming.trace import check_source

    if not any(profile_folder(root).glob("*.yaml")):
        print(NO_PROFILE)
        return 0
    source = profile_folder(root) / "source"
    files = sorted(source.glob("*.txt"))  # every imported CV: cv.txt, cv-2.txt, ...
    if not files:
        print(f"[FAIL] No saved CV text in {source}. Run `/jobfarming import` again, or save your CV's text there as cv.txt.")
        return 1
    try:
        profile = load_profile(root)
        text = "\n".join(f.read_text(encoding="utf-8-sig") for f in files)  # -sig: Windows tools often add a BOM
    except ProfileInvalid as e:
        print(_profile_invalid(e))
        return 1
    except (OSError, UnicodeDecodeError) as e:
        print(f"[FAIL] A file in {source} can't be read ({e}). Save it again as UTF-8 text.")
        return 1
    if not text.strip():
        print(f"[FAIL] The saved CV text in {source} is empty. Run `/jobfarming import` again, or paste your CV's text into cv.txt.")
        return 1
    unsupported = check_source(profile, text)
    for u in unsupported:
        where = f"{u.file} > {u.entry}" if u.entry else u.file
        print(f"[??]   {where}: `{u.fact}` is not in your CV.")
    if unsupported:
        print(f"{len(unsupported)} fact(s) not found in your imported CV text ({source}). Fix any the import got wrong; ones you added yourself are fine.")
        return 1
    print("Every fact in the profile is in your CV.")
    return 0


NAMES_EXAMPLE = '{"company": "Globex", "role": "Data Engineer"}'


def _names(root: Path, names_file: str | None) -> dict | str:
    """Company and role from a names file (the skill writes it, so names from a posting never reach a shell), or the error."""
    if names_file is None:
        return {}
    path = _user_path(root, names_file)
    fix = f"[FAIL] The names file should be JSON like {NAMES_EXAMPLE} (either may be left out): fix {path}."
    try:
        names = _parse_json(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return fix
    if not isinstance(names, dict) or set(names) - {"company", "role"} or not all(isinstance(v, str) for v in names.values()):
        return fix
    return names


def _add_job(root: Path, company: str | None, role: str | None, description_file: str | None, url: str | None,
             names_file: str | None = None, link: str | None = None) -> int:
    from jobfarming.jobs import JobError, add_job, find_by_link, record_check

    found = None
    names = _names(root, names_file)
    if isinstance(names, str):
        print(names)
        return 1
    company, role = company or names.get("company"), role or names.get("role")
    if url is not None:
        from jobfarming.fetch import Closed, Fetched, fetch_job, posting_link

        if not url.strip():
            print("[FAIL] The link is empty. Give the link to one job posting.")
            return 1

        url = posting_link(url)
        saved = find_by_link(root, url)
        if saved:  # already saved: no need to read it again, or to ask for its company
            return _already_saved(saved)
        found = fetch_job(url)
        if isinstance(found, Closed):
            print(f"[CLOSED] {found.reason} Nothing was saved.")
            return 1
        if not isinstance(found, Fetched):
            print(f"[FALLBACK] {found.reason}")
            return 1
        description, company, role = found.text, company or found.company, role or found.title
        if not company:
            print(f"[FAIL] {found.source} doesn't name the company. Ask the user for it, and give it in a names file.")
            return 1
    else:
        path = _user_path(root, description_file)
        try:
            description = path.read_text(encoding="utf-8-sig")
        except (OSError, UnicodeDecodeError) as e:
            print(f"[FAIL] Can't read the job description from {path} ({e}). Save it as UTF-8 text and give its path.")
            return 1
        if not description.strip():
            print(f"[FAIL] {path} is empty. Save the job description in it first.")
            return 1
        if link and link.strip():
            from jobfarming.fetch import web_address

            url = web_address(link)
            if url is None:
                print("[FAIL] --link should be the job's web address, like https://careers.globex.com/jobs/42. "
                      "Copy it from the browser's address bar, or leave --link out.")
                return 1
    try:
        job = add_job(root, company or "", role or "", description, url=url)
        if job.created and found is not None and found.listed:
            record_check(job.folder, True)  # its job system just served it: open today
    except JobError as e:
        print(f"[FAIL] {e}")
        return 1
    except OSError as e:
        print(f"[FAIL] Can't save the job in {e.filename or root / 'data' / 'jobs'} ({e.strerror}). Check that the folder can be written to "
              "and the disk isn't full, then run this again.")
        return 1
    if job.created:
        print(f"Saved the job in {job.folder}")
        return 0
    return _already_saved(job)


def _already_saved(job) -> int:
    from jobfarming.jobs import fit_status

    report = {
        "done": "It already has a fit report: reuse it.",
        "unchecked": "Its fit.json hasn't passed the check yet: run `fit` on it and fix what fails.",
        "none": "It has no fit report yet.",
    }[fit_status(job.folder)]
    changed = "its link was added, nothing else was changed" if job.link_added else "nothing was changed"
    print(f"This job is already saved in {job.folder}; {changed}. {report}")
    return 0


def _check_open(root: Path, job: str) -> int:
    from jobfarming.fetch import Closed, Open, check_open
    from jobfarming.jobs import JobError, find_job, load_job, record_check

    try:
        folder = find_job(root, job)
        state = load_job(folder)
    except JobError as e:
        print(f"[FAIL] {e}")
        return 1
    if not isinstance(state.get("url"), str) or not state["url"].strip():
        print("[UNKNOWN] This job was saved without a link. Open the job's page to check by hand, or add its link: "
              "run add-job again with --link. Nothing was changed.")
        return 1
    found = check_open(state["url"], was_listed=state.get("open") is True)
    if not isinstance(found, (Open, Closed)):
        last = ""
        if isinstance(state.get("open"), bool) and state.get("checked"):
            last = f": the last answer, {'open' if state['open'] else 'closed'} on {state['checked']}, is still recorded"
        print(f"[UNKNOWN] {found.reason} Nothing was changed{last}.")
        return 1
    try:
        record_check(folder, isinstance(found, Open))
    except (OSError, JobError) as e:
        print(f"[FAIL] Can't write {folder / 'state.yaml'} ({e}). It may be read-only, or open in another program: "
              "make it writable or close it, then run this again.")
        return 1
    print("[OPEN] The job is still open." if isinstance(found, Open) else f"[CLOSED] {found.reason}")
    return 0


def _status(root: Path, job: str, status: str, note: str | None, note_file: str | None) -> int:
    from datetime import date

    from jobfarming.jobs import JobError, find_job, load_job, set_status

    if note_file is not None:
        path = _user_path(root, note_file)
        try:
            note = path.read_text(encoding="utf-8-sig")
        except (OSError, UnicodeDecodeError) as e:
            print(f"[FAIL] Can't read the note from {note_file} ({e}). Save it as UTF-8 text and give its path.")
            return 1
    try:
        folder = find_job(root, job)
        name, changed = set_status(folder, status, note)
        state = load_job(folder)
    except JobError as e:
        print(f"[FAIL] {e}")
        return 1
    except OSError as e:
        print(f"[FAIL] Can't write {folder / 'state.yaml'} ({e}). It may be read-only, or open in another program: "
              "make it writable or close it, then run this again.")
        return 1
    if not changed:
        since = next((e["date"] for e in reversed(state.get("history") or []) if str(e["status"]).lower() == name.lower()), None)
        print(f"[OK] {state['company']}, {state['role']} is already {name}"
              f"{f', since {since}' if since else ''}; nothing was changed.")
        return 0
    print(f"[OK] {state['company']}, {state['role']}: {name} on {date.today().isoformat()}.")
    return 0


def _jobs(root: Path) -> int:
    from jobfarming.jobs import list_jobs

    rows = list_jobs(root)
    if not rows:
        print("No job is saved yet: add one with add-job.")
        return 0
    readable = [r for r in rows if r.problem is None]
    table = [("Job", "Company", "Role", "Verdict", "Status", "Changed")]
    table += [(r.slug, _cut(r.company, 30), _cut(r.role, 40), r.verdict or (f"{r.score:.1f}/5 career-ops" if r.score is not None else "-"),
               r.status or "-", r.changed or "-") for r in readable]
    widths = [max(len(row[i]) for row in table) for i in range(len(table[0]))]
    for row in table:
        print("  ".join(cell.ljust(w) for cell, w in zip(row, widths, strict=True)).rstrip())
    for r in rows:
        if r.problem is not None:
            print(f"[FAIL] {r.slug}: {r.problem}")
    return 0 if len(readable) == len(rows) else 1


def _cut(name: str, most: int) -> str:
    """A name cut to fit its column: the job's own name, the first, is always whole."""
    return name if len(name) <= most else name[:most - 3].rstrip() + "..."


def _filters(root: Path, job: str) -> int:
    import json

    from jobfarming.filters import passes_filters
    from jobfarming.jobs import JobError, find_job, load_job
    from jobfarming.profile import ProfileInvalid, load_profile

    try:
        folder = find_job(root, job)
        state = load_job(folder)
        description = (folder / "description.txt").read_text(encoding="utf-8")
        profile = load_profile(root)
    except JobError as e:
        print(f"[FAIL] {e}")
        return 1
    except ProfileInvalid as e:
        print(_profile_invalid(e))
        return 1
    except FileNotFoundError as e:
        print(f"[FAIL] {e.filename} doesn't exist. Add the job again with add-job, pasting its description.")
        return 1
    except (OSError, UnicodeDecodeError) as e:
        print(f"[FAIL] Can't read the job's description in {folder} ({e}). Keep description.txt as UTF-8 text.")
        return 1
    _, hits = passes_filters({**state, "description": description}, profile.preferences)
    for hit in hits:
        if hit.forces_skip:
            entry = json.dumps({"preference": hit.preference, "job_says": hit.job_says}, ensure_ascii=False)
            print(f"[SKIP] {hit.reason} Deal-breaker: {entry}")
        else:
            print(f"[WARN] {hit.reason}")
    if not hits:
        print("[OK] The job passes your search filters. Deal-breakers such as location and pay are judged in the fit report.")
    return 0


def _fit(root: Path, job: str) -> int:

    from jobfarming.filters import passes_filters
    from jobfarming.fit import check_fit
    from jobfarming.jobs import FIT_REPORT, JobError, find_job, load_job, record_output
    from jobfarming.profile import ProfileInvalid, load_profile
    from jobfarming.render import render_fit_report

    try:
        folder = find_job(root, job)
        report_bytes = (folder / "fit.json").read_bytes()
        description = (folder / "description.txt").read_text(encoding="utf-8")
        state = load_job(folder)
        profile = load_profile(root)
    except FileNotFoundError as e:
        print(f"[FAIL] {e.filename} doesn't exist. Add the job with `add-job` and write its fit.json first.")
        return 1
    except JobError as e:
        print(f"[FAIL] {e}")
        return 1
    except ProfileInvalid as e:
        print(_profile_invalid(e))
        return 1
    except (OSError, UnicodeDecodeError) as e:
        print(f"[FAIL] Can't read the job's files in {folder} ({e}). Close them if they're open in another program, and keep description.txt as UTF-8 text.")
        return 1
    _, hits = passes_filters({**state, "description": description}, profile.preferences)
    for hit in hits:
        if not hit.forces_skip:
            print(f"[WARN] {hit.reason}")
    report, unreadable, passed = None, None, False
    try:
        report = _parse_json(report_bytes.decode("utf-8-sig"))
    except ValueError as e:
        unreadable = e
    out = folder / "fit.html"
    had_report = out.exists()
    try:
        if unreadable:
            print(f"[FAIL] {folder / 'fit.json'} can't be read as JSON ({unreadable}). Write it again as JSON.")
        elif not isinstance(report, dict):
            print("[FAIL] fit.json should be one JSON object with requirements, deal_breakers, verdict and reason.")
        elif _print_failures(check_fit(report, profile, description, state)):
            removed = ", and the old fit.html was removed because it no longer matches" if had_report else ""
            print(f"[FAIL] Not rendered{removed}: fix the problems above in fit.json, then run this again.")
        else:
            reasons = {h.preference: h.reason for h in hits}
            page = render_fit_report(report, state["company"], state["role"], state.get("url"), reasons)
            _write_output(out, page.replace("\n", os.linesep).encode("utf-8"))
            passed = True
        record_output(folder, FIT_REPORT, done=passed, verdict=report["verdict"] if passed else None)
        if not passed:
            _clear(out)  # an old report would no longer match fit.json
    except OSError as e:
        print(f"[FAIL] Can't write {e.filename or out} ({e.strerror}). Close it if it's open in another program, then run this again.")
        return 1
    if not passed:
        return 1
    print(f"Verdict: {report['verdict']}. Written to {out}")
    return 0


def _json_object(content: bytes | None) -> dict | None:
    """The JSON object in a file's content, or None if it holds anything else."""
    try:
        value = _parse_json((content or b"").decode("utf-8-sig"))
    except ValueError:
        return None
    return value if isinstance(value, dict) else None


def _prep(root: Path, job: str) -> int:
    from jobfarming.filters import passes_filters
    from jobfarming.fit import check_requirements
    from jobfarming.jobs import JobError, find_job, load_job, record_output
    from jobfarming.prep import check_prep
    from jobfarming.profile import ProfileInvalid, load_profile
    from jobfarming.render import render_prep

    try:
        folder = find_job(root, job)
        state = load_job(folder)
        profile = load_profile(root)
        description = (folder / "description.txt").read_text(encoding="utf-8")
        report_bytes = (folder / "fit.json").read_bytes() if (folder / "fit.json").exists() else None
        prep_bytes = (folder / "prep.json").read_bytes() if (folder / "prep.json").exists() else None
    except FileNotFoundError as e:
        print(f"[FAIL] {e.filename} doesn't exist. Save the job's description there again as text, then run this again.")
        return 1
    except JobError as e:
        print(f"[FAIL] {e}")
        return 1
    except ProfileInvalid as e:
        print(_profile_invalid(e))
        return 1
    except (OSError, UnicodeDecodeError) as e:
        print(f"[FAIL] Can't read the job's files in {folder} ({e}). Close them if they're open in another program, and keep description.txt as UTF-8 text.")
        return 1
    out, document = folder / "prep.html", None
    report = _json_object(report_bytes)
    if report_bytes is None:
        print("[FAIL] This job has no fit report yet, and the prep document is built on its gaps. Write its fit.json, and check it with "
              f"`uv run jobfarming fit {folder.name}`.")
    elif report is None or any(r.status == "fail" for _, r in check_requirements(report, profile, description)):
        # the profile or fit.json changed since, or it was never checked
        print(f"[FAIL] This job's fit report doesn't pass its check, so its gaps can't be relied on. Run `uv run jobfarming fit {folder.name}`, "
              "fix what it lists, then run this again.")
    elif prep_bytes is None:
        print(f"[FAIL] {folder / 'prep.json'} doesn't exist. In Claude Code, type `/jobfarming prep {folder.name}` to have it written.")
    else:
        document = _json_object(prep_bytes)
        if document is None:
            print(f"[FAIL] {folder / 'prep.json'} can't be read as JSON, or isn't one JSON object with guidelines, prepare, revise, learn and "
                  "questions. Write it again as JSON.")
        elif _print_failures(check_prep(document, report, profile)):
            print("[FAIL] Not rendered: fix the problems above in prep.json, then run this again.")
            document = None
    passed = document is not None
    try:
        if passed:
            _write_output(out, render_prep(document, state["company"], state["role"]).replace("\n", os.linesep).encode("utf-8"))
        else:
            _clear(out)  # an old page may no longer match the profile, the fit report or prep.json
        record_output(folder, "prep", done=passed)
    except OSError as e:
        print(f"[FAIL] Can't write {e.filename or out} ({e.strerror}). Close it if it's open in another program, then run this again.")
        return 1
    if passed:
        # Only a warning: the user may already have the interview. One the fit report lists, they have seen.
        breakers = report.get("deal_breakers")
        listed = [b.get("preference") for b in breakers if isinstance(b, dict)] if isinstance(breakers, list) else []
        for hit in passes_filters({**state, "description": description}, profile.preferences)[1]:
            if hit.forces_skip and hit.preference not in listed:
                print(f"[WARN] Your search filters now rule this job out, and its fit report doesn't say so: {hit.reason}")
        print(f"Written to {out}")
    return 0 if passed else 1


LOG_SHAPE = ('a JSON object: {"under": the ID of a role, project or education entry, "entry": {"id": ..., "text": ...}} for a bullet, or '
             '{"section": "stories", "entry": {...}} for an entry of its own, with its fields as docs/profile-format.md shows, '
             'or {"writing_rule": "one line"} for a rule every CV, cover letter and answer follows, '
             'or {"never_use": "a word or phrase"} for one no CV, cover letter or answer may use')


def _log(root: Path, file: str) -> int:
    from jobfarming.profile import ProfileInvalid, add_bullet, add_entry, entry_yaml, validate

    path = _user_path(root, file)
    try:
        logged = _json_object(path.read_bytes())
    except OSError as e:
        print(f"[FAIL] Can't read {file} ({e.strerror}). Write the entry to a file first, as {LOG_SHAPE}.")
        return 1
    if logged and ("writing_rule" in logged or "never_use" in logged):
        return _log_preference(root, file, logged)
    place = [logged.get(key) for key in ("under", "section") if key in logged] if logged else []
    if len(place) != 1 or not isinstance(place[0], str) or not isinstance(logged.get("entry"), dict):
        print(f"[FAIL] {file} should hold {LOG_SHAPE}.")
        return 1
    under = "under" in logged
    try:
        section = (add_bullet if under else add_entry)(root, place[0], logged["entry"])
    except ProfileInvalid as e:
        for p in e.problems:
            where = f"{p.file} > {p.entry}" if p.entry else p.file
            print(f"[FAIL] {where}: {p.message}")
        print("Nothing was saved.")
        return 1
    except ValueError as e:
        print(f"[FAIL] {e} Nothing was saved.")
        return 1
    except OSError as e:
        print(f"[FAIL] Can't write {e.filename or 'the profile'} ({e.strerror}). Close it if it's open in another program, then run this again.")
        return 1
    where = f"{section}.yaml, under `{place[0]}`" if under else f"{section}.yaml"
    print(f"[OK] Saved in {where}:\n{entry_yaml(logged['entry'])}", end="")
    if problems := validate(root):
        print(f"[NOTE] The profile has {len(problems)} problem(s) that were there before. Run `uv run jobfarming validate` to see them.")
    return 0


# What `log` may add to preferences: the key in the logged file, the field in preferences.yaml, and what it then does.
LOGGED_PREFERENCES = {
    "writing_rule": ("writing_rules", "Every CV, cover letter and application answer from now on follows it."),
    "never_use": ("never_use", "No CV, cover letter or application answer may use it from now on: the trace check fails any line that does."),
}


def _log_preference(root: Path, file: str, logged: dict) -> int:
    from jobfarming.fetch import one_line
    from jobfarming.profile import AlreadyThere, ProfileInvalid, add_never_use, add_writing_rule

    key = next(k for k in LOGGED_PREFERENCES if k in logged)
    value = logged[key]
    if len(logged) != 1 or not isinstance(value, str):
        print(f"[FAIL] {file} should hold {LOG_SHAPE}.")
        return 1
    field, effect = LOGGED_PREFERENCES[key]
    try:
        (add_writing_rule if key == "writing_rule" else add_never_use)(root, value)
    except ProfileInvalid as e:
        for p in e.problems:
            print(f"[FAIL] {p.file}: {p.message}")
        print("Nothing was saved.")
        return 1
    except AlreadyThere as e:
        print(f"[OK] {e} Nothing was added.")
        return 0
    except ValueError as e:
        print(f"[FAIL] {e} Nothing was saved.")
        return 1
    except OSError as e:
        print(f"[FAIL] Can't write {e.filename or 'the profile'} ({e.strerror}). Close it if it's open in another program, then run this again.")
        return 1
    print(f"[OK] Saved in preferences.yaml, under `{field}`: {one_line(value.strip() if key == 'never_use' else value)}\n{effect}")
    return 0


def _thin(root: Path) -> int:
    from jobfarming.profile import ProfileInvalid, load_profile, profile_folder
    from jobfarming.thin import thin_entries

    if not any(profile_folder(root).glob("*.yaml")):
        print(NO_PROFILE)
        return 0
    try:
        found = thin_entries(load_profile(root))
    except ProfileInvalid as e:
        print(_profile_invalid(e))
        return 1
    for thin in found:
        about = f" ({', '.join(thin.entries)})" if thin.entries else ""
        print(f"[THIN] {thin.file}: {thin.message}{about}")
    print(f"{len(found)} thing(s) worth adding. None of them is an error." if found else "[OK] No thin entries.")
    return 0


MOCK_FILE = re.compile(r"mock-(\d{4}-\d\d-\d\d)(?:-\d+)?\.json")  # one file for each session: it can't be made again


def _mock(root: Path, file: str) -> int:
    from datetime import date

    from jobfarming.jobs import JobError, find_job, load_job, record_output
    from jobfarming.mock import check_mock
    from jobfarming.profile import ProfileInvalid, load_profile
    from jobfarming.render import render_mock

    path = _user_path(root, file)
    named = MOCK_FILE.fullmatch(path.name)
    if not named:
        print(f"[FAIL] {path} should be a mock session, named mock-YYYY-MM-DD.json after its day, in the job's folder.")
        return 1
    try:
        date.fromisoformat(named[1])
    except ValueError:
        print(f"[FAIL] {named[1]} isn't a real date. Rename {path} after the day of the session, as mock-YYYY-MM-DD.json.")
        return 1
    try:
        folder = find_job(root, str(path.resolve().parent))
        state = load_job(folder)
        profile = load_profile(root)
        content = path.read_bytes()
    except FileNotFoundError:
        print(f"[FAIL] {path} doesn't exist. Check the path.")
        return 1
    except JobError as e:
        print(f"[FAIL] {e}")
        return 1
    except ProfileInvalid as e:
        print(_profile_invalid(e))
        return 1
    except OSError as e:
        print(f"[FAIL] Can't read {e.filename or path} ({e.strerror}). Close it if it's open in another program, then run this again.")
        return 1
    out, document = path.with_suffix(".html"), _json_object(content)
    if document is None:
        print(f"[FAIL] {path} can't be read as JSON, or isn't one JSON object with questions, went_well and to_fix. Write it again as JSON.")
    elif _print_failures(check_mock(document, profile)):
        print(f"[FAIL] Not rendered: fix the problems above in {path.name}, then run this again.")
        document = None
    try:
        if document is not None:
            page = render_mock(document, state["company"], state["role"], named[1])
            _write_output(out, page.replace("\n", os.linesep).encode("utf-8"))
        else:
            _clear(out)
        record_output(folder, "mock", done=any(MOCK_FILE.fullmatch(p.with_suffix(".json").name) for p in folder.glob("mock-*.html")))
    except OSError as e:
        print(f"[FAIL] Can't write {e.filename or out} ({e.strerror}). Close it if it's open in another program, then run this again.")
        return 1
    if document is None:
        return 1
    print(f"Written to {out}")
    return 0


def _add_company(root: Path, link: str, name: str | None) -> int:
    from jobfarming.scan import BoardFailure, ScanError, add_company

    try:
        tracked = add_company(root, link, name)
    except ScanError as e:
        print(f"[FAIL] {e}")
        return 1
    except OSError as e:
        print(f"[FAIL] Can't write {e.filename or 'data/companies.yaml'} ({e.strerror}). Close it if it's open in another program, "
              "then run this again.")
        return 1
    if isinstance(tracked, BoardFailure):
        print(f"[FAIL] {tracked.message} Nothing was saved.")
        return 1
    if tracked.postings is None:
        print(f"[OK] {tracked.name} is already tracked ({tracked.link}); nothing was changed.")
        return 0
    count = f"{tracked.postings} open posting{'s' if tracked.postings != 1 else ''}"
    then = ("If the company is hiring, its jobs may have moved to another job system: check its careers page, and track that "
            "board instead." if tracked.postings == 0 else "Run `uv run jobfarming scan` to add the new ones to your pipeline.")
    print(f"[OK] Tracking {tracked.name} ({tracked.link}): {count} right now. {then}")
    return 0


def _add_feed(root: Path, name: str) -> int:
    from jobfarming.feeds import FEEDS, FeedError, add_feed

    try:
        fid, added = add_feed(root, name)
    except FeedError as e:
        print(f"[FAIL] {e}")
        return 1
    except OSError as e:
        print(f"[FAIL] Can't write {e.filename or 'data/feeds.yaml'} ({e.strerror}). Close it if it's open in another program, "
              "then run this again.")
        return 1
    feed = FEEDS[fid]
    if not added:
        print(f"[OK] {feed.name} is already read in each scan; nothing was changed.")
        return 0
    print(f"[OK] Reading {feed.name} ({feed.home}) in each scan. Its postings say where they came from: a feed's location is "
          "often broader than the employer's.")
    return 0


def _scan(root: Path) -> int:
    from jobfarming.profile import ProfileInvalid
    from jobfarming.scan import ScanError, scan

    try:
        report = scan(root, reading=lambda what: print(f"Reading {what}...", flush=True))
    except ScanError as e:
        print(f"[FAIL] {e}")
        return 1
    except ProfileInvalid as e:
        print(_profile_invalid(e))
        return 1
    except OSError as e:
        print(f"[FAIL] Can't read or write {e.filename or 'the data folder'} ({e.strerror}). It may be read-only, or open in another "
              "program: make it writable or close it, then run this again.")
        return 1
    for label, postings in (("NEW", report.added), ("PASSES NOW", report.rechecked)):
        for found in postings:  # the skipped ones only as a count: their reasons are in the pipeline
            if found.filter == "passed":
                says = f"says {found.via}" if found.via else ""
                where = f" ({', '.join(part for part in (found.location, says) if part)})" if found.location or says else ""
                print(f"[{label}] {found.company}: {found.role}{where} {found.url}")
    for company, message in report.partial:
        print(f"[NOTE] {company}: {message}")
    for company, message in report.failed:
        print(f"[FAIL] {company}: {message}")
    if report.added:
        passed = sum(f.filter == "passed" for f in report.added)
        skipped = len(report.added) - passed
        print(f"{len(report.added)} new posting{'s' if len(report.added) != 1 else ''}: {passed} passed your search filters, and "
              f"{skipped} {'was' if skipped == 1 else 'were'} skipped by them (each with its reason in data/pipeline.yaml).")
    elif report.failed and not report.read:
        print("No board or feed could be read, so nothing was added.")
    else:
        print("No new postings since your last scan.")
    if report.rechecked:
        passed = sum(f.filter == "passed" for f in report.rechecked)
        skipped = len(report.rechecked) - passed
        print(f"Postings found earlier, checked again with your search filters: {passed} {'passes' if passed == 1 else 'pass'} now, and "
              f"{skipped} {'is' if skipped == 1 else 'are'} skipped now (each with its reason in data/pipeline.yaml).")
    return 1 if report.failed else 0


def _import_career_ops(root: Path, path: str) -> int:
    from jobfarming.career_ops import CareerOpsError, import_career_ops
    from jobfarming.fetch import one_line

    try:
        report = import_career_ops(root, Path(path))
    except CareerOpsError as e:
        print(f"[FAIL] {e}")
        return 1
    except OSError as e:
        print(f"[FAIL] Can't read or write {e.filename or 'a file'} ({e.strerror}). It may be read-only, or open in another "
              "program: make it writable or close it, then run this again. The jobs imported so far are kept, and a second "
              "import skips them.")
        return 1
    for job in report.imported:
        name = f"{one_line(job.company)}: {one_line(job.role)}"
        print(f"[NEW] {name} ({job.status}) as {job.slug}")
    for job in report.imported:
        name = f"{one_line(job.company)}: {one_line(job.role)}"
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
        print(f"[SKIP] {plain} row{'s were' if plain != 1 else ' was'} already saved as jobs, by an earlier import or by you: "
              f"{'each' if plain != 1 else 'it'} was left as it was.")
    if report.links_added:
        n = len(report.links_added)
        print(f"[LINK] {n} job{'s' if n != 1 else ''} saved without a link now {'have their' if n != 1 else 'has its'} posting's "
              f"link from career-ops: {', '.join(report.links_added)}.")
    if report.seen:
        print(f"[SEEN] {report.seen} posting{'s' if report.seen != 1 else ''} career-ops' scans had found {'are' if report.seen != 1 else 'is'} "
              "in data/seen.txt: a scan won't list them as new.")
    _print_kept(report)
    _print_search(report)
    summary = f"Imported {len(report.imported)} application{'s' if len(report.imported) != 1 else ''} from career-ops"
    if report.skipped:
        rows = len(report.skipped)
        summary += f"; {rows} row{'s were' if rows != 1 else ' was'} skipped (above)"
    print(summary + ".")
    return 0


def _print_kept(report) -> None:
    """The files copied from career-ops into job folders (each job's report and what was sent), and those left where they are."""
    from jobfarming.fetch import one_line

    if report.kept:
        by_job = {}
        for slug, name in report.kept:
            by_job.setdefault(slug, []).append(one_line(name))
        jobs = ", ".join(f"{slug} ({', '.join(names)})" for slug, names in by_job.items())
        n = len(report.kept)
        print(f"[KEPT] {n} file{'s' if n != 1 else ''} from career-ops copied into job folders: {jobs}.")
    for where, why in report.kept_left:
        print(f"[LEFT] {one_line(where)}: {one_line(why)}. Copy it into the job's folder by hand, or keep it somewhere else "
              "before career-ops is removed.")


def _print_search(report) -> None:
    """What the import brought over of career-ops' search: the companies it scans and the postings waiting in its inbox."""
    from jobfarming.fetch import one_line

    tracked = report.companies_tracked
    if tracked:
        names = ", ".join(one_line(name) for name in tracked)
        print(f"[TRACK] Now tracking {len(tracked)} compan{'ies' if len(tracked) != 1 else 'y'} career-ops scans: {names}. "
              "`uv run jobfarming scan` reads their boards.")
    for name, why in report.companies_left:
        print(f"[LEFT] {one_line(name)}: {one_line(why)}")
    if report.feeds_tracked:
        n, names = len(report.feeds_tracked), ", ".join(report.feeds_tracked)
        print(f"[TRACK] Now reading {n} job feed{'s' if n != 1 else ''} career-ops reads: {names}. `uv run jobfarming scan` reads "
              f"{'them' if n != 1 else 'it'} after the boards.")
    for name, why in report.feeds_left:
        print(f"[LEFT] {one_line(name)}: {one_line(why)}")
    if report.companies_disabled:
        n = report.companies_disabled
        print(f"[NOTE] {n} compan{'ies' if n != 1 else 'y'} turned off in career-ops {'were' if n != 1 else 'was'} left out.")
    if report.companies_already_tracked:
        n = report.companies_already_tracked
        print(f"[NOTE] {n} compan{'ies' if n != 1 else 'y'} career-ops scans {'were' if n != 1 else 'was'} already tracked.")
    if report.inbox:
        n, passed = len(report.inbox), sum(p.filter == "passed" for p in report.inbox)
        print(f"[PIPELINE] {n} posting{'s' if n != 1 else ''} waiting in career-ops' inbox {'were' if n != 1 else 'was'} added to "
              f"data/pipeline.yaml; {passed} passed your search filters. `/jobfarming scan` shows them.")
    for link in report.inbox_left:
        print(f"[LEFT] {one_line(link)}: waiting in career-ops' inbox with no company or role, so it isn't in the pipeline. "
              "Add it with `/jobfarming add-job` and this link.")
    if report.career_ops_filters:
        from jobfarming.career_ops import FILTER_FIELDS

        print("[NOTE] career-ops' search filters weren't copied, since they're your settings. Set the ones you want in "
              "data/profile/preferences.yaml, in the preference after each:")
        for name, words in report.career_ops_filters.items():
            print(f"[NOTE]   {name} ({FILTER_FIELDS[name]}): {', '.join(one_line(w) for w in words)}")
    for note in report.notes:
        print(f"[NOTE] {one_line(note)}")


def _profile_invalid(e) -> str:
    return f"[FAIL] The profile has {len(e.problems)} problem(s). Run `uv run jobfarming validate` to see them."


def main(argv: list[str] | None = None) -> int:
    # Windows consoles default to a legacy codepage: profile text in any script must print, never crash.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure") and (stream.encoding or "").lower().replace("-", "") != "utf8":
            stream.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(prog="jobfarming")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("setup", help="Create the data area, download Chromium (it prints the PDFs), then run the health check.")
    sub.add_parser("doctor", help="Check that everything is ready to use.")
    sub.add_parser("validate", help="Check the profile and list every problem with its file and entry.")
    log = sub.add_parser("log", help="Add one entry to the profile, or one bullet to a role, project or education entry. Refuses if it would break the profile.")
    log.add_argument("file", help="A JSON file holding the entry and where it goes.")
    sub.add_parser("thin", help="List the parts of the profile that lack detail: bullets with no number, skills with no proof, no stories, missing preferences.")
    trace = sub.add_parser("trace", help="Check that every line in a generated JSON document is backed by the entries it cites.")
    trace.add_argument("file")
    render = sub.add_parser("render", help="Render a document (JSON) next to it: a CV or cover letter as PDF and HTML, application answers as text. Refuses if any line fails the trace check.")
    render.add_argument("file")
    sub.add_parser("check-import", help="List every fact in the profile that isn't in the CV it was imported from.")
    add_job = sub.add_parser("add-job", help="Save a job description in its own folder, data/jobs/<company-role>/. Reuses the folder if the job is already there.")
    add_job.add_argument("--company", help="Needed with --description-file (or in --names-file). With --url, overrides the posting's company.")
    add_job.add_argument("--role", help="Needed with --description-file (or in --names-file). With --url, overrides the posting's title.")
    given = add_job.add_mutually_exclusive_group(required=True)
    given.add_argument("--description-file", help="A text file holding the job description exactly as given.")
    given.add_argument("--url", help="A posting link on a job system jobfarming reads, such as Greenhouse, Lever or Workday: the description is read from the job system's API.")
    add_job.add_argument("--link", help="With --description-file: the posting's link, saved with the job (not fetched).")
    add_job.add_argument("--names-file", help=f"A JSON file such as {NAMES_EXAMPLE.replace('%', '%%')}: the company and role, "
                         "kept off the command line. --company and --role win over it.")
    fit = sub.add_parser("fit", help="Check a job's fit.json and render it to fit.html. Refuses if anything in it fails.")
    fit.add_argument("job", help="The job's name, like globex-backend-engineer, or its folder.")
    prep = sub.add_parser("prep", help="Check a job's prep.json and render it to prep.html. Refuses if anything in it fails.")
    prep.add_argument("job", help="The job's name, such as globex-backend-engineer, or its folder.")
    mock = sub.add_parser("mock", help="Check the notes of a mock interview and render them to HTML next to them. Refuses if a better answer isn't backed by the profile.")
    mock.add_argument("file", help="The session's file, like data/jobs/globex-backend-engineer/mock-2026-12-19.json.")
    check = sub.add_parser("check-open", help="Check whether a saved job's posting is still open, and note it in its state.yaml.")
    check.add_argument("job", help="The job's name, like globex-backend-engineer, or its folder.")
    status = sub.add_parser("status", help="Record where an application stands, with the day, in the job's state.yaml.")
    status.add_argument("job", help="The job's folder name, like globex-backend-engineer, or its folder.")
    status.add_argument("status", help="One of: Evaluated, Applied, Responded, Assessment, Interview, Offer, Hired, Rejected, Discarded.")
    noted = status.add_mutually_exclusive_group()
    noted.add_argument("--note", help="A short note kept with this change, such as who you spoke to.")
    noted.add_argument("--note-file", help="A UTF-8 text file holding the note, kept off the command line.")
    filters = sub.add_parser("filters", help="Check a saved job against the search filters in preferences.yaml, before judging its fit.")
    filters.add_argument("job", help="The job's name, like globex-backend-engineer, or its folder.")
    sub.add_parser("jobs", help="List every saved job: company, role, verdict, status and the day it last changed.")
    feed = sub.add_parser("add-feed", help="Read a job feed, a site listing postings from many companies, in each scan: "
                          "Remotive, Himalayas, RemoteOK, Jobicy, We Work Remotely or Working Nomads.")
    feed.add_argument("name", help="The feed's name, such as Remotive or \"We Work Remotely\".")
    company = sub.add_parser("add-company", help="Track a company's job board on a job system jobfarming reads, such as Greenhouse, Lever or Workday, after checking its jobs can be read.")
    company.add_argument("link", help="The board's link, like https://jobs.lever.co/acme (a posting's link works too).")
    company.add_argument("--name", help="The company's name, if the board doesn't give it.")
    sub.add_parser("scan", help="Read every tracked company's board and add the postings not seen before to data/pipeline.yaml.")
    importer = sub.add_parser("import-career-ops", help="Import a job search kept in career-ops: one job for each application "
                              "in its tracker, with its status and history. Jobs already saved are left as they are.")
    importer.add_argument("path", help="The folder career-ops is installed in.")
    args = parser.parse_args(argv)
    if args.command == "add-job" and args.link is not None and args.url is not None:
        add_job.error("--link goes with --description-file. With --url, the link is already saved.")

    root = _repo_root(Path.cwd())
    if root is None:
        print("[FAIL] Run this from inside your jobfarming folder (the cloned repo).")
        return 1
    if args.command == "setup":
        try:
            run_setup(root)
        except SetupError as e:
            print(f"[FAIL] setup: {e}")
            return 1
        print(f"Data area ready at {root / 'data'}", flush=True)  # before the download's own output
        from jobfarming.pdf import install_chromium

        if not install_chromium():
            print("[NOTE] Chromium could not be downloaded. Check your internet connection, then run `uv run jobfarming setup` again.")
    if args.command == "validate":
        return _validate(root)
    if args.command == "log":
        return _log(root, args.file)
    if args.command == "thin":
        return _thin(root)
    if args.command == "trace":
        return _trace(root, args.file)
    if args.command == "render":
        return _render(root, args.file)
    if args.command == "check-import":
        return _check_import(root)
    if args.command == "add-job":
        return _add_job(root, args.company, args.role, args.description_file, args.url, args.names_file, args.link)
    if args.command == "fit":
        return _fit(root, args.job)
    if args.command == "prep":
        return _prep(root, args.job)
    if args.command == "mock":
        return _mock(root, args.file)
    if args.command == "check-open":
        return _check_open(root, args.job)
    if args.command == "status":
        return _status(root, args.job, args.status, args.note, args.note_file)
    if args.command == "jobs":
        return _jobs(root)
    if args.command == "filters":
        return _filters(root, args.job)
    if args.command == "scan":
        return _scan(root)
    if args.command == "add-feed":
        return _add_feed(root, args.name)
    if args.command == "add-company":
        return _add_company(root, args.link, args.name)
    if args.command == "import-career-ops":
        return _import_career_ops(root, args.path)
    return _report(root)


if __name__ == "__main__":
    sys.exit(main())
