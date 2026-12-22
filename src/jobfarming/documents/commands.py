"""The documents' commands: trace, render, fit, prep and mock. Each checks what Claude wrote, and renders only what passes."""

import os
import re
from datetime import date
from pathlib import Path

from jobfarming import pdf
from jobfarming.basics import one_line
from jobfarming.documents.coaching import check_mock, check_prep
from jobfarming.documents.fit import check_fit, check_requirements, unlisted_deal_breakers
from jobfarming.documents.render import (
    render_answers,
    render_cover_letter,
    render_cv,
    render_fit_report,
    render_mock,
    render_prep,
)
from jobfarming.documents.trace import check_document
from jobfarming.jobs import FIT_REPORT, JobError, find_job, load_job, record_output
from jobfarming.output import (
    JOB_FILES_UNREADABLE,
    bytes_if_there,
    cant_write,
    fail,
    json_object,
    open_job,
    parse_json,
    profile_invalid,
    read_description,
    user_path,
)
from jobfarming.profile import ProfileInvalid, load_profile
from jobfarming.search import passes_filters


def _load_checked(root: Path, file: str, rendering: bool = False):
    """The document in `file` and its trace results, or None after printing what's wrong and how to fix it.
    With `rendering`, a document that itself is broken also loses the files rendered from it before."""
    path = user_path(root, file)

    def refuse(message: str, broken: bool = False) -> None:
        print(message)
        if broken and rendering:
            _discard_outputs(root, path)

    try:
        document = parse_json(path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        return refuse(f"[FAIL] {path} doesn't exist. Check the path.")
    except OSError as e:
        return refuse(f"[FAIL] {path} can't be read ({e.strerror}). Close it if it's open in another program, then run this again.")
    except ValueError as e:
        return refuse(f"[FAIL] {path} can't be read as JSON ({e}). Write it again as JSON.", broken=True)
    if not isinstance(document, dict):
        return refuse(f"[FAIL] {path} should hold one JSON object: `headline` and `sections` for a CV, `paragraphs` for a cover letter, "
                      "`answers` for application answers.", broken=True)
    try:
        profile = load_profile(root)
        job = load_job(path.parent) if (path.parent / "state.yaml").exists() else None
    except ProfileInvalid as e:
        return refuse(profile_invalid(e))
    except JobError as e:
        return refuse(f"[FAIL] {e}")
    kind = path.stem.lower()
    if job is not None and MOCK_FILE.fullmatch(path.name):
        return refuse(f"[FAIL] {path} has its own check: run `uv run jobfarming mock data/jobs/{path.resolve().parent.name}/{path.name}`.")
    if job is not None and kind in ("fit", "prep"):
        return refuse(f"[FAIL] {path} has its own check: run `uv run jobfarming {kind} {path.resolve().parent.name}`.")
    problem = _shape_problem(document, kind, job)
    if problem:
        return refuse(f"[FAIL] {path} {problem}", broken=True)
    # A cover letter or an application answer may cite `job`: the company and role names, and nothing else about the job.
    # A CV may not: there a title or company named from the job reads as the user's own history.
    # An answer may also cite the job's description (a question such as "Why this company?") and the user's preferences.
    sources = {"job": f"{job['company']}\n{job['role']}"} if kind in ("cover", "answers") else {}
    if kind == "answers":
        description = path.parent / "description.txt"
        try:
            sources["job-description"] = description.read_text(encoding="utf-8-sig") if description.exists() else ""
        except (OSError, UnicodeDecodeError) as e:
            return refuse(f"[FAIL] Can't read {description} ({e}). Close it if it's open in another program, and keep it as UTF-8 text.")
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


def _publish(out: Path, page: str | bytes | None) -> None:
    """Write a rendered file in place of the last one, keeping a version the user changed: a page or text with this
    system's line breaks, or a PDF's bytes. With None, only remove the last one: it no longer matches."""
    _clear(out)
    if page is not None:
        content = page.replace("\n", os.linesep).encode("utf-8") if isinstance(page, str) else page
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
    if Path(file).suffix.lower() != ".json":
        return fail(f"[FAIL] {file} should be the document, a .json file. What is rendered from it is written next to it.")
    loaded = _load_checked(root, file, rendering=True)
    if loaded is None:
        return 1
    document, profile, job, kind, results = loaded
    name, out = _output(user_path(root, file))
    if _print_failures(results):
        print("[FAIL] Not rendered: every line must pass the trace check first. Fix or remove the lines above.")
        _discard_outputs(root, user_path(root, file))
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
        _publish(out, rendered)
        if job:
            record_output(out.parent, name)
        if kind != "answers":
            return _print_pdf(rendered, out)
    except OSError as e:
        return fail(cant_write(e, out))
    print(f"Written to {out}")
    if kind == "answers":
        _print_lengths(document)
    return 0


def _print_pdf(html: str, page: Path) -> int:
    """Print the page just written to a PDF next to it. The last PDF is already gone."""
    out = page.with_suffix(".pdf")
    try:
        printed = pdf.print_pdf(html)
    except pdf.PdfError as e:
        print(f"Written to {page}")
        return fail(f"[FAIL] No PDF was made. {e} Then render this again.")
    _publish(out, printed)
    print(f"Written to {out} and {page}")
    return 0


def _print_lengths(document: dict) -> None:
    """The length of each answer as it will be pasted: forms often set a limit in words or characters."""
    for item in document["answers"]:
        answer = "\n\n".join(line["text"] for line in item["answer"])
        print(f"  {one_line(item['question'])} ({len(answer.split())} words, {len(answer)} characters)")


def _fit(root: Path, job: str) -> int:
    opened = open_job(root, job, lambda folder: ((folder / "fit.json").read_bytes(), read_description(folder), load_job(folder),
                                                  load_profile(root)),
                       "Add the job with `add-job` and write its fit.json first.", JOB_FILES_UNREADABLE)
    if opened is None:
        return 1
    folder, report_bytes, description, state, profile = opened
    _, hits = passes_filters({**state, "description": description}, profile.preferences)
    for hit in hits:
        if not hit.forces_skip:
            print(f"[WARN] {hit.reason}")
    report, unreadable, passed = None, None, False
    try:
        report = parse_json(report_bytes.decode("utf-8-sig"))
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
            _publish(out, render_fit_report(report, state["company"], state["role"], state.get("url"), reasons))
            passed = True
        record_output(folder, FIT_REPORT, done=passed, verdict=report["verdict"] if passed else None)
        if not passed:
            _clear(out)  # an old report would no longer match fit.json
    except OSError as e:
        return fail(cant_write(e, out))
    if not passed:
        return 1
    print(f"Verdict: {report['verdict']}. Written to {out}")
    return 0


def _prep(root: Path, job: str) -> int:
    opened = open_job(root, job, lambda folder: (load_job(folder), load_profile(root), read_description(folder),
                                                  bytes_if_there(folder / "fit.json"), bytes_if_there(folder / "prep.json")),
                       "Save the job's description there again as text, then run this again.", JOB_FILES_UNREADABLE)
    if opened is None:
        return 1
    folder, state, profile, description, report_bytes, prep_bytes = opened
    out, document = folder / "prep.html", None
    report = json_object(report_bytes)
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
        document = json_object(prep_bytes)
        if document is None:
            print(f"[FAIL] {folder / 'prep.json'} can't be read as JSON, or isn't one JSON object with guidelines, prepare, revise, learn and "
                  "questions. Write it again as JSON.")
        elif _print_failures(check_prep(document, report, profile)):
            print("[FAIL] Not rendered: fix the problems above in prep.json, then run this again.")
            document = None
    passed = document is not None
    try:  # an old page may no longer match the profile, the fit report or prep.json
        _publish(out, render_prep(document, state["company"], state["role"]) if passed else None)
        record_output(folder, "prep", done=passed)
    except OSError as e:
        return fail(cant_write(e, out))
    if passed:
        # Only a warning: the user may already have the interview. One the fit report lists, they have seen.
        for hit in unlisted_deal_breakers(report, passes_filters({**state, "description": description}, profile.preferences)[1]):
            print(f"[WARN] Your search filters now rule this job out, and its fit report doesn't say so: {hit.reason}")
        print(f"Written to {out}")
    return 0 if passed else 1


MOCK_FILE = re.compile(r"mock-(\d{4}-\d\d-\d\d)(?:-\d+)?\.json")  # one file for each session: it can't be made again


def _mock(root: Path, file: str) -> int:
    path = user_path(root, file)
    named = MOCK_FILE.fullmatch(path.name)
    if not named:
        return fail(f"[FAIL] {path} should be a mock session, named mock-YYYY-MM-DD.json after its day, in the job's folder.")
    try:
        date.fromisoformat(named[1])
    except ValueError:
        return fail(f"[FAIL] {named[1]} isn't a real date. Rename {path} after the day of the session, as mock-YYYY-MM-DD.json.")
    try:
        folder = find_job(root, str(path.resolve().parent))
        state = load_job(folder)
        profile = load_profile(root)
        content = path.read_bytes()
    except FileNotFoundError:
        return fail(f"[FAIL] {path} doesn't exist. Check the path.")
    except JobError as e:
        return fail(f"[FAIL] {e}")
    except ProfileInvalid as e:
        return fail(profile_invalid(e))
    except OSError as e:
        return fail(f"[FAIL] Can't read {e.filename or path} ({e.strerror}). Close it if it's open in another program, then run this again.")
    out, document = path.with_suffix(".html"), json_object(content)
    if document is None:
        print(f"[FAIL] {path} can't be read as JSON, or isn't one JSON object with questions, went_well and to_fix. Write it again as JSON.")
    elif _print_failures(check_mock(document, profile)):
        print(f"[FAIL] Not rendered: fix the problems above in {path.name}, then run this again.")
        document = None
    try:
        _publish(out, render_mock(document, state["company"], state["role"], named[1]) if document is not None else None)
        record_output(folder, "mock", done=any(MOCK_FILE.fullmatch(p.with_suffix(".json").name) for p in folder.glob("mock-*.html")))
    except OSError as e:
        return fail(cant_write(e, out))
    if document is None:
        return 1
    print(f"Written to {out}")
    return 0


COMMANDS = {
    "trace": lambda root, args: _trace(root, args.file),
    "render": lambda root, args: _render(root, args.file),
    "fit": lambda root, args: _fit(root, args.job),
    "prep": lambda root, args: _prep(root, args.job),
    "mock": lambda root, args: _mock(root, args.file),
}
