"""The documents' commands: trace, render, fit, prep and mock. Each checks what Claude wrote, and renders only what passes."""

import os
import re
from datetime import date
from pathlib import Path

from jobfarming import pdf
from jobfarming.basics import one_line
from jobfarming.contacts import contact_names
from jobfarming.documents.coaching import check_mock, check_prep
from jobfarming.documents.fit import check_fit, check_requirements, unlisted_deal_breakers
from jobfarming.documents.render import (
    render_answers,
    render_cover_letter,
    render_cv,
    render_cv_text,
    render_fit_report,
    render_message,
    render_mock,
    render_prep,
)
from jobfarming.documents.trace import NEVER_USED, check_document
from jobfarming.jobs import FIT_REPORT, JobError, find_job, load_job, record_output
from jobfarming.output import (
    bytes_if_there,
    cant,
    fail,
    json_object,
    load_object,
    not_json,
    open_job,
    parse_json,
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
        document = load_object(path.read_bytes())
    except OSError as e:
        return refuse(cant("read", e, path))
    except ValueError as e:
        return refuse(not_json(path, "`headline` and `sections` for a CV, `paragraphs` for a cover letter, `answers` for application "
                               "answers", e), broken=True)
    try:
        profile = load_profile(root)
        job = load_job(path.parent) if (path.parent / "state.yaml").exists() else None
    except (JobError, ProfileInvalid) as e:
        return refuse(f"[FAIL] {e}")
    kind = kind_of(path)
    if job is not None and MOCK_FILE.fullmatch(path.name):
        return refuse(f"[FAIL] {path} has its own check: run `jobfarming mock data/jobs/{path.resolve().parent.name}/{path.name}`.")
    if job is not None and (kind in ("fit", "prep") or kind.startswith("prep-")):
        stage = f" --stage {kind.removeprefix('prep-')}" if kind.startswith("prep-") else ""
        return refuse(f"[FAIL] {path} has its own check: run `jobfarming {kind[:4] if stage else kind} {path.resolve().parent.name}{stage}`.")
    problem = _shape_problem(document, kind, job)
    if problem:
        return refuse(f"[FAIL] {path} {problem}", broken=True)
    # A cover letter or an application answer may cite `job`: the company and role names, and nothing else about the job.
    # A CV may not: there a title or company named from the job reads as the user's own history.
    # An answer may also cite the job's description (a question such as "Why this company?") and the user's preferences.
    try:
        return document, profile, job, kind, _check(document, profile, job, kind, path)
    except (OSError, UnicodeDecodeError) as e:
        return refuse(cant("read", e, path.parent / "description.txt"))


def _check(document: dict, profile, job, kind: str, path: Path) -> list:
    """The trace results of a document of a kind whose shape was checked. Raises OSError or UnicodeDecodeError when the
    job's description.txt, which application answers may cite, can't be read."""
    sources = {"job": f"{job['company']}\n{job['role']}"} if kind in ("cover", "answers", "message") else {}
    if kind in ("cover", "message"):  # a letter or a message may also name the people saved as the job's contacts
        sources["job"] += f"\n{contact_names(job)}"
    if kind == "answers":
        description = path.parent / "description.txt"
        sources["job-description"] = description.read_text(encoding="utf-8-sig") if description.exists() else ""
    if kind in ("answers", "message") and profile.preferences is not None:  # a message may say "I'd need sponsorship"
        sources["preferences"] = _asked_on_forms(profile.preferences)
    apart = {"answers": ("job-description", "preferences"), "message": ("preferences",)}.get(kind, ())
    return check_document(document, profile, sources, letter=kind in ("cover", "message"), apart=apart)


# A job's documents, by kind, as `jobs` names them.
DOCUMENTS = {"cv": "its CV", "cover": "its cover letter", "answers": "its application answers"}
MESSAGE = re.compile(r"message-[a-z0-9]+(?:-[a-z0-9]+)*")  # message-referral.json, message-follow-up-2.json


def kind_of(path: Path) -> str:
    """A document's kind from its file name: `cv`, `cover`, `answers`, `message` (message-<what>.json), or the name."""
    stem = Path(path).stem.lower()
    return "message" if MESSAGE.fullmatch(stem) else stem


def _documents(folder: Path) -> list[tuple[Path, str, str]]:
    """Each document in a job's folder: its file, its kind and what `jobs` calls it."""
    found = [(Path(folder) / f"{kind}.json", kind, what) for kind, what in DOCUMENTS.items()]
    found += [(p, "message", f"its message {p.name}") for p in sorted(Path(folder).glob("message-*.json")) if kind_of(p) == "message"]
    return [d for d in found if d[0].is_file()]


def has_documents(folder: Path) -> bool:
    return bool(_documents(folder))


_LIST = {"cv": "sections", "cover": "paragraphs", "answers": "answers", "message": "paragraphs"}  # each kind's list of what it says


def document_notes(folder: Path, job: dict, profile) -> list[str]:
    """One line for each document in a job's folder that no longer passes its trace check, as after a word was added to
    never_use, or that can't be checked: so an old CV isn't sent. A document that is broken never stops the others."""
    folder, notes = Path(folder), []
    for path, kind, what in _documents(folder):
        run = f"`jobfarming trace data/jobs/{folder.name}/{path.name}`"
        try:
            document = parse_json(path.read_bytes().decode("utf-8-sig"))
        except ValueError:  # text that isn't UTF-8 too
            why = f"{path.name} isn't valid JSON"
        except OSError as e:
            why = f"{path.name} can't be read ({e.strerror or e})"
        else:
            # JSON, but not a document of its kind: not an object, or its list (`sections`, ...) isn't one
            shaped = isinstance(document, dict) and not _shape_problem(document, kind, job) and isinstance(document.get(_LIST[kind]), list)
            why = None if shaped else f"{path.name} isn't the shape of one"
        if why is None:
            try:
                results = _check(document, profile, job, kind, path)
            except Exception as e:  # noqa: BLE001 - a document written by hand can break the check; the list goes on
                why = f"checking it failed ({type(e).__name__})"
        if why:
            notes.append(f"{folder.name}: {what} can't be checked: {why}. Fix it before you send it: run {run} to see where.")
            continue
        failed = [r for _, r in results if r.status == "fail"]
        if failed:
            words = list(dict.fromkeys(m[1] for r in failed for reason in r.reasons if (m := NEVER_USED.match(reason))))
            used = " and ".join(f'"{w}"' for w in words)
            reason = (f"it uses {used}, which {'is' if len(words) == 1 else 'are'} in never_use"
                      if words else f"{len(failed)} of its lines no longer match your profile")
            plural = kind == "answers"
            notes.append(f"{folder.name}: {what} no longer pass{'' if plural else 'es'} the trace check ({reason}). Rewrite "
                         f"{'them' if plural else 'it'} before you send {'them' if plural else 'it'}: run {run} to see the lines.")
    return notes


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
    if kind_of(path) == "message":
        return path.stem.lower(), path.with_suffix(".txt")
    name, suffix = OUTPUTS.get(path.stem.lower(), OUTPUTS["cv"])
    return name, path.with_suffix(suffix)


def _discard_outputs(root: Path, path: Path) -> None:
    """Remove what was rendered from a document that no longer passes, and its done mark: it would show the old
    version. Only for the documents jobfarming renders (see OUTPUTS) in `data/`; any other file is the user's."""
    if kind_of(path) in ("answers", "message") and not (path.parent / "state.yaml").exists():
        return  # jobfarming writes answers and messages only in a job's folder
    if kind_of(path) not in (*OUTPUTS, "message") or not path.resolve().is_relative_to((root / "data").resolve()):
        return
    name, out = _output(path)
    try:
        if (path.parent / "state.yaml").exists():
            record_output(path.parent, name, done=False)
    except JobError as e:
        print(f"[FAIL] {e}")
    except OSError as e:
        print(cant("write", e, path.parent / "state.yaml"))
    olds = [out.with_suffix(".pdf"), out] if out.suffix == ".html" else [out]
    if name == "cv":
        olds.append(out.with_suffix(".txt"))
    for old in olds:
        try:
            _clear(old)
        except OSError as e:  # the other file still goes
            print(cant("remove", e, old))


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
    if job is not None and name not in (*OUTPUTS, "message"):
        return ("is in a job's folder, where the CV is `cv.json` and the cover letter `cover.json`, the application answers "
                "`answers.json`, and each message `message-<what>.json`. Rename it to one of those.")
    if name == "message":
        if job is None:
            return "is a message, so it belongs in a job's folder (`data/jobs/<job>/message-<what>.json`), where it can name the job and its contacts."
        if set(document) - {"subject", "paragraphs"}:
            return "is a message: it holds only `subject` and `paragraphs`, a line and a list of lines."
        if not document.get("paragraphs"):
            return "has no paragraphs. Write the message's paragraphs as lines in `paragraphs`."
        return None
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


def _not_rendered(file, removed: str = "") -> str:
    return f"[FAIL] Not rendered{removed}: fix the problems above in {file}, then run this again."


def _passing(content: bytes, path: Path, holding: str, check, removed: str = "") -> dict | None:
    """The document in `content` if every line `check` finds in it passes, or None after printing what's wrong and its fix.
    `holding` is what the document holds, and `removed` says what the failure took away."""
    try:
        document = load_object(content)
    except ValueError as e:
        return print(not_json(path, holding, e))
    if _print_failures(check(document)):
        return print(_not_rendered(path.name, removed))
    return document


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
        print(_not_rendered(file))
        _discard_outputs(root, user_path(root, file))
        return 1
    template = (profile.preferences and profile.preferences.cv_template) or "standard"
    try:
        if kind == "answers":
            rendered = render_answers(document)
        elif kind == "message":
            rendered = render_message(document, profile.contact)
        elif kind == "cover":
            rendered = render_cover_letter(document, profile.contact, job["company"], job["role"], template)
        else:
            employers = {i: role.organization for role in profile.sections.get("experience", []) for i in profile.family(role.id)}
            rendered = render_cv(document, profile.contact, template, employers)
        if kind not in ("answers", "message"):
            _clear(out.with_suffix(".pdf"))  # first, so that whatever fails next, no outdated PDF is left to send
        _publish(out, rendered)
        if kind == "cv":
            _publish(out.with_suffix(".txt"), render_cv_text(document, profile.contact))  # for a form's "paste your resume" box
        if job:
            record_output(out.parent, name)
        if kind not in ("answers", "message"):
            return _print_pdf(rendered, out)
    except OSError as e:
        return fail(cant("write", e, Path(e.filename) if e.filename else out))
    print(f"Written to {out}")
    if kind == "answers":
        _print_lengths(document)
    if kind == "message":
        body = "\n\n".join(line["text"] for line in document["paragraphs"])
        print(f"  {len(body.split())} words, {len(body)} characters")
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
    if (count := pdf.page_count(printed)) > 1:
        print(f"[NOTE] The PDF has {count} pages. Look at the last one: if it holds only a few lines, shorten or cut a line or two and render this again.")
    return 0


def _print_lengths(document: dict) -> None:
    """The length of each answer as it will be pasted: forms often set a limit in words or characters."""
    for item in document["answers"]:
        answer = "\n\n".join(line["text"] for line in item["answer"])
        print(f"  {one_line(item['question'])} ({len(answer.split())} words, {len(answer)} characters)")


def _fit(root: Path, job: str) -> int:
    opened = open_job(root, job, lambda folder: ((folder / "fit.json").read_bytes(), read_description(folder), load_job(folder),
                                                  load_profile(root)))
    if opened is None:
        return 1
    folder, report_bytes, description, state, profile = opened
    _, hits = passes_filters({**state, "description": description}, profile.preferences)
    for hit in hits:
        if not hit.forces_skip:
            print(f"[WARN] {hit.reason}")
    out = folder / "fit.html"
    removed = ", and the old fit.html was removed because it no longer matches" if out.exists() else ""
    report = _passing(report_bytes, folder / "fit.json", "requirements, deal_breakers, verdict and reason",
                      lambda r: check_fit(r, profile, description, state), removed)
    try:
        if report is not None:
            reasons = {h.preference: h.reason for h in hits}
            _publish(out, render_fit_report(report, state["company"], state["role"], state.get("url"), reasons))
        record_output(folder, FIT_REPORT, done=report is not None, verdict=report["verdict"] if report is not None else None)
        if report is None:
            _clear(out)  # an old report would no longer match fit.json
    except OSError as e:
        return fail(cant("write", e, out))
    if report is None:
        return 1
    print(f"Verdict: {report['verdict']}. Written to {out}")
    return 0


STAGES = {"technical": "technical stage", "hr": "recruiter screen", "hiring-manager": "hiring manager stage",
          "behavioural": "behavioural stage", "final": "final stage"}  # the usual interview stages after the technical one


def _prep(root: Path, job: str, stage: str = "technical") -> int:
    stage = (stage or "technical").strip().lower()
    if stage not in STAGES:
        return fail(f"[FAIL] `{stage}` isn't an interview stage. Use one of: {', '.join(STAGES)}.")
    name = "prep" if stage == "technical" else f"prep-{stage}"
    opened = open_job(root, job, lambda folder: (load_job(folder), load_profile(root), read_description(folder),
                                                  bytes_if_there(folder / "fit.json"), bytes_if_there(folder / f"{name}.json")))
    if opened is None:
        return 1
    folder, state, profile, description, report_bytes, prep_bytes = opened
    out, document = folder / f"{name}.html", None
    report = json_object(report_bytes)
    if report_bytes is None:
        print("[FAIL] This job has no fit report yet, and the prep document is built on its gaps. Write its fit.json, and check it with "
              f"`jobfarming fit {folder.name}`.")
    elif report is None or any(r.status == "fail" for _, r in check_requirements(report, profile, description)):
        # the profile or fit.json changed since, or it was never checked
        print(f"[FAIL] This job's fit report doesn't pass its check, so its gaps can't be relied on. Run `jobfarming fit {folder.name}`, "
              "fix what it lists, then run this again.")
    elif prep_bytes is None:
        print(f"[FAIL] {folder / (name + '.json')} doesn't exist. In Claude Code, ask for interview prep for {folder.name} to have it written.")
    else:
        document = _passing(prep_bytes, folder / f"{name}.json", "guidelines, prepare, revise, learn and questions",
                            lambda d: check_prep(d, report, profile, every_gap=stage == "technical"))
    passed = document is not None
    try:  # an old page may no longer match the profile, the fit report or prep.json
        _publish(out, render_prep(document, state["company"], state["role"], STAGES[stage]) if passed else None)
        record_output(folder, name, done=passed)
    except OSError as e:
        return fail(cant("write", e, out))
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
    except (JobError, ProfileInvalid) as e:
        return fail(f"[FAIL] {e}")
    except OSError as e:
        return fail(cant("read", e, path))
    out = path.with_suffix(".html")
    document = _passing(content, path, "questions, went_well and to_fix", lambda d: check_mock(d, profile))
    try:
        _publish(out, render_mock(document, state["company"], state["role"], named[1]) if document is not None else None)
        record_output(folder, "mock", done=any(MOCK_FILE.fullmatch(p.with_suffix(".json").name) for p in folder.glob("mock-*.html")))
    except OSError as e:
        return fail(cant("write", e, out))
    if document is None:
        return 1
    print(f"Written to {out}")
    return 0


def _cited_text(root: Path):
    """The text of the profile entries a list of IDs names, or nothing while the profile can't be read."""
    from jobfarming.documents.trace import _source_text

    try:
        profile = load_profile(root)
    except (ProfileInvalid, OSError):
        return lambda cites: ""
    return lambda cites: "\n".join(_source_text(e) for e in (profile.get(i) for i in cites) if e is not None)


def _ats(root: Path, target: str) -> int:
    from jobfarming.documents.ats import PASS_SCORE, check_page, missing_backed

    given = user_path(root, target)
    folder = None
    if given.suffix.lower() in (".html", ".htm"):
        page = given
    else:
        try:
            folder = find_job(root, target)
        except JobError as e:
            return fail(f"[FAIL] {e}")
        edited = sorted(folder.glob("cv-edited*.html"))
        page = folder / "cv.html" if (folder / "cv.html").exists() else (edited[-1] if edited else folder / "cv.html")
        if not page.exists():
            return fail(f"[FAIL] {folder.name} has no rendered CV yet. Write its cv.json and render it, then run this again.")
    try:
        html = page.read_text(encoding="utf-8-sig", errors="replace")
        profile = load_profile(root)
    except OSError as e:
        return fail(cant("read", e, page))
    except ProfileInvalid as e:
        return fail(f"[FAIL] {e}")
    email = profile.contact.email if profile.contact else None
    result = check_page(html, email)
    print(f"ATS score: {result.score}/100 ({result.grade}) for {page}")
    for level, why in result.issues:
        print(f"[{level}] {why}")
    report = json_object(bytes_if_there(folder / "fit.json")) if folder else None
    for term in missing_backed(report or {}, result.text, _cited_text(root) if report else lambda cites: ""):
        print(f"[ADD] {term}: the job asks for it and your profile backs it, but the CV never says it. Name it where its evidence is.")
    if not result.issues:
        print("[OK] An ATS will read it as it is meant.")
    return 0 if result.score >= PASS_SCORE and not any(level == "FAIL" for level, _ in result.issues) else 1


COMMANDS = {
    "ats": lambda root, args: _ats(root, args.target),
    "trace": lambda root, args: _trace(root, args.file),
    "render": lambda root, args: _render(root, args.file),
    "fit": lambda root, args: _fit(root, args.job),
    "prep": lambda root, args: _prep(root, args.job, args.stage),
    "mock": lambda root, args: _mock(root, args.file),
}
