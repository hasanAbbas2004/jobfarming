import json
import shutil
import stat
from pathlib import Path

import pytest

from jobfarming.jobs import load_job, set_status
from jobfarming.profile import load_profile
from jobfarming.search.scan import SEEN_HEADER
from jobfarming.tools import main


def repo(tmp_path, monkeypatch, **profile_files):
    """A jobfarming home in a temp folder, set up, with the given profile files; the cwd is the home."""
    monkeypatch.setenv("JOBFARMING_HOME", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    assert main(["setup"]) == 0
    for name, text in profile_files.items():
        (tmp_path / "data" / "profile" / f"{name}.yaml").write_text(text, encoding="utf-8")
    return tmp_path



def test_the_data_lives_in_jobfarming_home_whatever_folder_claude_runs_in(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("JOBFARMING_HOME", str(tmp_path / "home"))
    (tmp_path / "some-project").mkdir()
    monkeypatch.chdir(tmp_path / "some-project")

    assert main(["setup"]) == 0
    assert (tmp_path / "home" / "data" / "profile").is_dir()
    assert list((tmp_path / "some-project").iterdir()) == []


def test_with_no_jobfarming_home_the_data_lives_in_a_jobfarming_folder_in_the_users_home(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("JOBFARMING_HOME", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.chdir(tmp_path)

    assert main(["setup"]) == 0
    assert (tmp_path / "jobfarming" / "data" / "profile").is_dir()
    assert f"Data area ready at {tmp_path / 'jobfarming' / 'data'}" in capsys.readouterr().out

def test_check_import_fails_and_lists_a_fact_missing_from_a_cv_text_saved_with_a_bom(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, contact="name: Maya Lin\nphone: '+1 555 0199'\n")
    source = root / "data" / "profile" / "source"
    source.mkdir()
    (source / "cv.txt").write_text("Maya Lin\n+1 555 0100\n", encoding="utf-8-sig")
    capsys.readouterr()

    assert main(["check-import"]) == 1
    flagged = [line for line in capsys.readouterr().out.splitlines() if line.startswith("[??]")]
    assert flagged == ["[??]   contact.yaml: `0199` is not in your CV."]


def test_doctor_with_no_profile_passes_says_where_the_files_are_and_how_to_import(tmp_path, monkeypatch, capsys):
    repo(tmp_path, monkeypatch)
    capsys.readouterr()

    assert main(["doctor"]) == 0
    out = capsys.readouterr().out
    assert "No profile yet. In Claude Code, type `/jobfarming import`" in out
    assert out.splitlines()[0] == f"Your files: {tmp_path}"


def test_trace_finds_a_path_given_from_the_repo_root_when_run_from_a_subfolder(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, skills="- {id: python, name: Python}\n")
    (root / "data" / "master-cv").mkdir()
    document = {"sections": [{"heading": "Skills", "items": [{"text": {"text": "Python", "cites": ["python"]}}]}]}
    (root / "data" / "master-cv" / "cv.json").write_text(json.dumps(document), encoding="utf-8")
    monkeypatch.chdir(root / "data" / "profile")
    capsys.readouterr()

    assert main(["trace", "data/master-cv/cv.json"]) == 0
    assert "1 of 1 line(s) passed." in capsys.readouterr().out


def test_render_from_a_subfolder_writes_the_html_next_to_the_document(tmp_path, monkeypatch):
    root = repo(tmp_path, monkeypatch, skills="- {id: python, name: Python}\n", contact="name: Maya Lin\n")
    (root / "data" / "master-cv").mkdir()
    document = {"sections": [{"heading": "Skills", "items": [{"text": {"text": "Python", "cites": ["python"]}}]}]}
    (root / "data" / "master-cv" / "cv.json").write_text(json.dumps(document), encoding="utf-8-sig")  # saved by a Windows editor
    monkeypatch.chdir(root / "data" / "profile")

    assert main(["render", "data/master-cv/cv.json"]) == 0
    assert (root / "data" / "master-cv" / "cv.html").is_file()


PYTHON = "- {id: python, name: Python}\n"
ADD_GLOBEX = ["add-job", "--company", "Globex", "--role", "Backend Engineer", "--description-file", "pasted.txt"]
GOOD_REPORT = {
    "requirements": [{"requirement": "Python", "evidence": {"text": "Python", "cites": ["python"]}}],
    "deal_breakers": [],
    "verdict": "Go",
    "reason": {"text": "Every requirement has evidence.", "cites": []},
}


def add_globex(root, report=None, encoding="utf-8"):
    """Add the Globex job from a pasted file and, if given, write its fit.json; returns the job's folder."""
    (root / "pasted.txt").write_text("Backend Engineer at Globex. Python.\n", encoding="utf-8")
    assert main(ADD_GLOBEX) == 0
    folder = root / "data" / "jobs" / "globex-backend-engineer"
    if report is not None:
        (folder / "fit.json").write_text(json.dumps(report), encoding=encoding)
    return folder


def test_add_job_then_fit_writes_the_report_and_adding_it_again_reuses_it(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, skills=PYTHON)
    folder = add_globex(root, GOOD_REPORT, encoding="utf-8-sig")
    capsys.readouterr()

    assert main(["fit", "data/jobs/globex-backend-engineer"]) == 0
    assert capsys.readouterr().out.startswith("Verdict: Go. Written to ")
    assert (folder / "fit.html").is_file()
    assert "fit-report" in (folder / "state.yaml").read_text(encoding="utf-8")

    assert main(ADD_GLOBEX) == 0
    assert capsys.readouterr().out == f"This job is already saved in {folder}; nothing was changed. It already has a fit report: reuse it.\n"


def test_fit_refuses_a_report_with_a_failing_line(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, skills=PYTHON)
    folder = add_globex(root, {**GOOD_REPORT, "requirements": [{"requirement": "Python", "evidence": {"text": "Python and Kafka", "cites": ["python"]}}]})
    capsys.readouterr()

    assert main(["fit", str(folder)]) == 1
    assert "requirements[0].evidence" in capsys.readouterr().out
    assert not (folder / "fit.html").exists()


def test_fit_explains_a_missing_or_broken_file_instead_of_crashing(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, skills=PYTHON)
    folder = add_globex(root)
    state = (folder / "state.yaml").read_text(encoding="utf-8")

    for fit_json, state_yaml, says in [
        (None, state, "doesn't exist"),
        ("{not json", state, "as JSON"),
        ("[]", state, "one JSON object"),
        (json.dumps(GOOD_REPORT), "company: [unclosed\n", "Your documents in the folder are fine"),
    ]:
        (folder / "fit.json").unlink(missing_ok=True)
        if fit_json is not None:
            (folder / "fit.json").write_text(fit_json, encoding="utf-8")
        (folder / "state.yaml").write_text(state_yaml, encoding="utf-8")
        capsys.readouterr()

        assert main(["fit", str(folder)]) == 1, says
        out = capsys.readouterr().out
        assert out.startswith("[FAIL]") and says in out, out


def test_add_job_reads_a_bom_file_from_a_subfolder_and_refuses_an_empty_file_or_a_name_with_no_latin_letters(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch)
    (root / "inbox").mkdir()
    (root / "inbox" / "job.txt").write_bytes("﻿Backend Engineer at Globex.\r\n".encode())
    (root / "inbox" / "empty.txt").write_text(" \n", encoding="utf-8")
    monkeypatch.chdir(root / "inbox")

    assert main(["add-job", "--company", "Globex", "--role", "Backend Engineer", "--description-file", "inbox/job.txt"]) == 0
    saved = root / "data" / "jobs" / "globex-backend-engineer" / "description.txt"
    assert saved.read_bytes().startswith(b"Backend Engineer at Globex.")

    for company, role, file, says in [
        ("Initech", "Dev", "inbox/empty.txt", "is empty"),
        ("株式会社", "エンジニア", "inbox/job.txt", "Latin letters"),
    ]:
        capsys.readouterr()
        assert main(["add-job", "--company", company, "--role", role, "--description-file", file]) == 1
        out = capsys.readouterr().out
        assert out.startswith("[FAIL]") and says in out, out


def test_adding_a_job_again_counts_its_fit_report_only_once_it_has_passed_the_check(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch)
    add_globex(root, {})
    capsys.readouterr()

    assert main(ADD_GLOBEX) == 0
    out = capsys.readouterr().out
    assert "hasn't passed the check" in out and "reuse it" not in out


def test_a_fit_report_that_fails_a_later_check_no_longer_counts_as_done(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, skills=PYTHON)
    folder = add_globex(root, GOOD_REPORT)
    assert main(["fit", str(folder)]) == 0
    (folder / "fit.json").write_text(json.dumps({**GOOD_REPORT, "verdict": "Perhaps"}), encoding="utf-8")
    assert main(["fit", str(folder)]) == 1
    capsys.readouterr()

    main(ADD_GLOBEX)

    assert "hasn't passed the check" in capsys.readouterr().out


def test_fit_explains_a_state_file_it_cant_update_instead_of_crashing(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, skills=PYTHON)
    folder = add_globex(root, GOOD_REPORT)
    state = folder / "state.yaml"
    state.chmod(stat.S_IREAD)
    capsys.readouterr()
    try:
        assert main(["fit", str(folder)]) == 1
    finally:
        state.chmod(stat.S_IREAD | stat.S_IWRITE)
    assert capsys.readouterr().out.startswith(f"[FAIL] Can't write {state}")


def test_a_cover_letter_in_a_jobs_folder_may_cite_the_job_and_renders_as_a_letter(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, skills=PYTHON, contact="name: Maya Lin\n")
    folder = add_globex(root)
    letter = {"paragraphs": [{"text": "I'd like to join Globex as a Backend Engineer, writing Python.", "cites": ["job", "python"]}]}
    (folder / "cover.json").write_text(json.dumps(letter), encoding="utf-8")
    (root / "data" / "master-cv").mkdir()
    (root / "data" / "master-cv" / "cover.json").write_text(json.dumps(letter), encoding="utf-8")
    capsys.readouterr()

    assert main(["render", str(folder / "cover.json")]) == 0
    assert "Dear Globex hiring team," in (folder / "cover.html").read_text(encoding="utf-8")
    assert main(["trace", "data/master-cv/cover.json"]) == 1
    assert "belongs in a job's folder" in capsys.readouterr().out


def test_render_picks_the_layout_by_file_name_refuses_empty_or_misplaced_documents_and_records_the_output(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, skills=PYTHON, contact="name: Maya Lin\n")
    folder = add_globex(root)
    line = {"text": "Python", "cites": ["python"]}
    cv = {"sections": [{"heading": "Skills", "items": [{"text": line}]}]}
    for path, document, says in [
        (folder / "cv.json", {**cv, "paragraphs": [line]}, "`paragraphs`"),
        (folder / "cover.json", {"paragraphs": []}, "no paragraphs"),
        (folder / "cv.json", {"sections": []}, "no sections"),
        (root / "data" / "master-cv" / "cover.json", {"paragraphs": [line]}, "job's folder"),
    ]:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(document), encoding="utf-8")
        capsys.readouterr()
        assert main(["render", str(path)]) == 1, says
        out = capsys.readouterr().out
        assert out.startswith("[FAIL]") and says in out, out

    (folder / "cv.json").write_text(json.dumps(cv), encoding="utf-8")
    (folder / "cover.json").write_text(json.dumps({"paragraphs": [line]}), encoding="utf-8")
    assert main(["render", str(folder / "cv.json")]) == 0
    assert main(["render", str(folder / "cover.json")]) == 0
    assert "<h2>Skills</h2>" in (folder / "cv.html").read_text(encoding="utf-8")
    assert "Dear Globex hiring team," in (folder / "cover.html").read_text(encoding="utf-8")
    assert load_job(folder)["outputs"] == ["cv", "cover-letter"]


def test_trace_counts_the_lines_that_state_no_fact_too(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, skills=PYTHON)
    folder = add_globex(root)
    letter = {"paragraphs": [{"text": "I write Python.", "cites": ["python"]}, {"text": "I'd welcome the chance to talk.", "cites": []}]}
    (folder / "cover.json").write_text(json.dumps(letter), encoding="utf-8")
    capsys.readouterr()

    assert main(["trace", str(folder / "cover.json")]) == 0
    assert capsys.readouterr().out == "1 of 1 line(s) passed. 1 more line(s) state no fact, so there was nothing to check.\n"


def test_a_cv_in_a_jobs_folder_may_not_cite_the_job(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, skills=PYTHON)
    folder = add_globex(root)
    headline = {"text": "Backend Engineer, Globex", "cites": ["job"]}
    (folder / "cv.json").write_text(json.dumps({"headline": headline, "sections": [
        {"heading": "Skills", "items": [{"text": {"text": "Python", "cites": ["python"]}}]}
    ]}), encoding="utf-8")
    capsys.readouterr()

    assert main(["trace", str(folder / "cv.json")]) == 1
    assert "only a cover letter or an application answer may cite `job`" in capsys.readouterr().out


def test_a_letter_line_citing_the_job_says_what_the_job_backs(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, skills=PYTHON, contact="name: Maya Lin\n")
    folder = add_globex(root)
    letter = {"paragraphs": [{"text": "I'd bring Snowflake to Globex.", "cites": ["job"]}]}
    (folder / "cover.json").write_text(json.dumps(letter), encoding="utf-8")
    capsys.readouterr()

    assert main(["trace", str(folder / "cover.json")]) == 1
    out = capsys.readouterr().out
    assert "`Snowflake` is not in the cited entries (job). `job` backs only the company and role names." in out


def test_a_document_that_stops_passing_loses_its_html_and_its_done_mark(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, skills=PYTHON, contact="name: Maya Lin\n")
    folder = add_globex(root, GOOD_REPORT)
    good_cv = {"sections": [{"heading": "Skills", "items": [{"text": {"text": "Python", "cites": ["python"]}}]}]}
    (folder / "cv.json").write_text(json.dumps(good_cv), encoding="utf-8")
    assert main(["fit", str(folder)]) == 0
    assert main(["render", str(folder / "cv.json")]) == 0

    (folder / "fit.json").write_text(json.dumps({**GOOD_REPORT, "verdict": "Perhaps"}), encoding="utf-8")
    bad_cv = {"sections": [{"heading": "Skills", "items": [{"text": {"text": "Python and Rust", "cites": ["python"]}}]}]}
    (folder / "cv.json").write_text(json.dumps(bad_cv), encoding="utf-8")
    assert main(["fit", str(folder)]) == 1
    assert main(["render", str(folder / "cv.json")]) == 1

    assert not (folder / "fit.html").exists()
    assert not (folder / "cv.html").exists()
    assert load_job(folder)["outputs"] == []


def test_in_a_jobs_folder_only_cv_and_cover_are_documents(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, skills=PYTHON, contact="name: Maya Lin\n")
    folder = add_globex(root)
    letter = {"paragraphs": [{"text": "I'd like to join Globex, writing Python.", "cites": ["job", "python"]}]}
    (folder / "letter.json").write_text(json.dumps(letter), encoding="utf-8")
    capsys.readouterr()

    assert main(["render", str(folder / "letter.json")]) == 1
    assert "the CV is `cv.json` and the cover letter `cover.json`" in capsys.readouterr().out
    assert not (folder / "letter.html").exists()


GOOD_CV = {"sections": [{"heading": "Skills", "items": [{"text": {"text": "Python", "cites": ["python"]}}]}]}


@pytest.mark.parametrize("broken", [
    "{",
    "[]",
    '{"sections": []}',
    '{"sections": [[{"text": "Python", "cites": ["python"]}]]}',
    '{"sections": [{"heading": "Skills", "items": [{"text": {"text": "Rust and Go", "cites": ["python"]}}]}]}',
])
def test_a_cv_that_breaks_in_any_way_loses_its_html(tmp_path, monkeypatch, capsys, broken):
    root = repo(tmp_path, monkeypatch, skills=PYTHON, contact="name: Maya Lin\n")
    job = add_globex(root)
    master = root / "data" / "master-cv"
    master.mkdir()
    for folder in (master, job):
        (folder / "cv.json").write_text(json.dumps(GOOD_CV), encoding="utf-8")
        assert main(["render", str(folder / "cv.json")]) == 0
        (folder / "cv.json").write_text(broken, encoding="utf-8")
        capsys.readouterr()

        assert main(["render", str(folder / "cv.json")]) == 1
        assert capsys.readouterr().out.startswith("[FAIL]")
        assert not (folder / "cv.html").exists()
    assert load_job(job)["outputs"] == []


@pytest.mark.parametrize("broken", ["{", "[]"])
def test_a_fit_report_that_cant_be_read_loses_its_html(tmp_path, monkeypatch, capsys, broken):
    root = repo(tmp_path, monkeypatch, skills=PYTHON)
    folder = add_globex(root, GOOD_REPORT)
    assert main(["fit", str(folder)]) == 0
    (folder / "fit.json").write_text(broken, encoding="utf-8")

    assert main(["fit", str(folder)]) == 1
    assert not (folder / "fit.html").exists()
    assert load_job(folder)["outputs"] == []


def test_a_broken_document_outside_data_never_deletes_the_html_next_to_it(tmp_path, monkeypatch):
    root = repo(tmp_path, monkeypatch, skills=PYTHON)
    (root / "page.json").write_text("{", encoding="utf-8")
    (root / "page.html").write_text("mine", encoding="utf-8")

    assert main(["render", "page.json"]) == 1
    assert (root / "page.html").read_text(encoding="utf-8") == "mine"


def test_an_invalid_profile_fails_doctor_and_validate_but_keeps_rendered_documents(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, skills=PYTHON)
    master = root / "data" / "master-cv"
    master.mkdir()
    (master / "cv.json").write_text(json.dumps(GOOD_CV), encoding="utf-8")
    assert main(["render", "data/master-cv/cv.json"]) == 0
    (root / "data" / "profile" / "skills.yaml").write_text("- {id: Not Valid, name: X}\n", encoding="utf-8")
    capsys.readouterr()

    assert main(["doctor"]) == 1
    assert "[FAIL] profile" in capsys.readouterr().out
    assert main(["validate"]) == 1
    assert "[FAIL] skills.yaml" in capsys.readouterr().out
    assert main(["render", "data/master-cv/cv.json"]) == 1
    assert (master / "cv.html").exists()


def test_a_document_that_is_not_one_json_object_fails_with_a_message(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, skills=PYTHON)
    (root / "cv.json").write_text("[]", encoding="utf-8")
    capsys.readouterr()

    assert main(["trace", "cv.json"]) == 1
    assert capsys.readouterr().out == ("[FAIL] cv.json isn't one JSON object (it holds a list). Write it again as JSON: one object with "
                                       "`headline` and `sections` for a CV, `paragraphs` for a cover letter, `answers` for application answers.\n")


FETCH_FIXTURES = __import__("pathlib").Path(__file__).parent / "fixtures" / "fetch"


def answer_with(monkeypatch, name, status=200):
    """The job systems' API answers every request with a saved response (the network is the only thing replaced)."""
    body = (FETCH_FIXTURES / name).read_bytes()
    monkeypatch.setattr("jobfarming.search.fetch._urlopen", lambda url: (status, body))


def test_add_job_from_a_greenhouse_link_saves_the_fetched_posting_and_its_link(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch)
    answer_with(monkeypatch, "greenhouse-posting.json")
    url = "https://job-boards.greenhouse.io/canonical/jobs/5861481"
    capsys.readouterr()

    assert main(["add-job", "--url", url]) == 0

    folder = root / "data" / "jobs" / "canonical-junior-project-manager"
    assert f"Saved the job in {folder}" in capsys.readouterr().out
    assert (folder / "description.txt").read_text(encoding="utf-8").startswith("Location: Home Based - Americas")
    state = load_job(folder)
    assert (state["company"], state["role"], state["url"]) == ("Canonical", "Junior Project Manager", url)


def test_add_job_from_a_link_written_without_https_saves_the_link_with_it(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch)
    answer_with(monkeypatch, "greenhouse-posting.json")

    assert main(["add-job", "--url", " job-boards.greenhouse.io/canonical/jobs/5861481 "]) == 0

    state = load_job(root / "data" / "jobs" / "canonical-junior-project-manager")
    assert state["url"] == "https://job-boards.greenhouse.io/canonical/jobs/5861481"


def test_add_job_from_a_link_that_names_no_company_asks_for_it_then_saves(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch)
    answer_with(monkeypatch, "lever-posting.json")
    url = "https://jobs.lever.co/palantir/6ed76ce8-4156-4b60-b120-403538bd66cd"
    capsys.readouterr()

    assert main(["add-job", "--url", url]) == 1
    assert capsys.readouterr().out == "[FAIL] Lever doesn't name the company. Ask the user for it, and give it in a names file.\n"
    assert not [p for p in (root / "data" / "jobs").iterdir() if p.is_dir()]

    assert main(["add-job", "--url", url, "--company", "Palantir"]) == 0
    state = load_job(root / "data" / "jobs" / "palantir-administrative-business-partner")
    assert (state["role"], state["url"]) == ("Administrative Business Partner", url)


@pytest.mark.parametrize("url, fixture, status, expected", [
    ("https://boards.greenhouse.io/canonical/jobs/1", "greenhouse-not-found.json", 404,
     "[CLOSED] Greenhouse has no posting at this link (HTTP 404): it was taken down, or the link is wrong. "
     "Check the link; if the posting is still open, paste its text instead. Nothing was saved.\n"),
    ("https://jobs.lever.co/palantir/123", "lever-not-found.json", 404,
     "[FALLBACK] Lever's API doesn't list this posting, and Lever hides some live postings from it. Read the web page instead.\n"),
    ("https://www.linkedin.com/jobs/view/1", "greenhouse-posting.json", 200,
     "[FALLBACK] jobfarming reads only Greenhouse, Ashby, Lever, Recruitee, Teamtailor, Workable, SmartRecruiters, Workday, Breezy HR, Gem, BambooHR, Personio, Rippling and Pinpoint posting links. Read the web page instead.\n"),
])
def test_add_job_from_a_closed_or_unreadable_link_says_so_and_saves_nothing(tmp_path, monkeypatch, capsys, url, fixture, status, expected):
    root = repo(tmp_path, monkeypatch)
    answer_with(monkeypatch, fixture, status)
    capsys.readouterr()

    assert main(["add-job", "--url", url]) == 1
    assert capsys.readouterr().out == expected
    assert not [p for p in (root / "data" / "jobs").iterdir() if p.is_dir()]


def test_add_job_with_a_blank_link_or_no_way_to_get_the_description_fails_with_its_fix(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch)
    capsys.readouterr()

    assert main(["add-job", "--url", " "]) == 1
    assert capsys.readouterr().out == "[FAIL] The link is empty. Give the link to one job posting.\n"
    for both_or_neither in (["--company", "A", "--role", "B"], ["--url", "https://jobs.lever.co/a/1", "--description-file", "f.txt"]):
        with pytest.raises(SystemExit) as stopped:
            main(["add-job", *both_or_neither])
        assert stopped.value.code == 2
    assert not [p for p in (root / "data" / "jobs").iterdir() if p.is_dir()]


def test_add_job_from_a_link_uses_the_company_and_role_the_user_gives_over_the_postings(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch)
    answer_with(monkeypatch, "greenhouse-posting.json")

    assert main(["add-job", "--url", "https://job-boards.greenhouse.io/canonical/jobs/5861481", "--company", "Canonical Ltd", "--role", "PM"]) == 0
    state = load_job(root / "data" / "jobs" / "canonical-ltd-pm")
    assert (state["company"], state["role"]) == ("Canonical Ltd", "PM")


def test_add_job_takes_names_from_a_names_file_so_text_from_a_posting_never_reaches_a_command_line(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch)
    answer_with(monkeypatch, "lever-posting.json")
    names = root / "data" / "jobs" / "_names.json"
    names.write_text(json.dumps({"company": 'Palantir $(echo pwned) "; rm -rf data'}), encoding="utf-8")
    (root / "data" / "jobs" / "_pasted.txt").write_text("We need Python.", encoding="utf-8")
    url = "https://jobs.lever.co/palantir/6ed76ce8-4156-4b60-b120-403538bd66cd"

    assert main(["add-job", "--url", url, "--names-file", "data/jobs/_names.json"]) == 0
    saved = load_job(root / "data" / "jobs" / "palantir-echo-pwned-rm-rf-data-administrative-business-partner")
    assert (saved["company"], saved["role"]) == ('Palantir $(echo pwned) "; rm -rf data', "Administrative Business Partner")

    names.write_text(json.dumps({"company": "Globex", "role": "Data Engineer"}), encoding="utf-8")
    assert main(["add-job", "--description-file", "data/jobs/_pasted.txt", "--names-file", "data/jobs/_names.json"]) == 0
    assert load_job(root / "data" / "jobs" / "globex-data-engineer")["role"] == "Data Engineer"


@pytest.mark.parametrize("content", ["not json", '["Globex"]', '{"company": 7}', '{"compnay": "Globex"}'])
def test_a_names_file_that_is_not_names_fails_with_its_fix(tmp_path, monkeypatch, capsys, content):
    root = repo(tmp_path, monkeypatch)
    (root / "data" / "jobs" / "_pasted.txt").write_text("We need Python.", encoding="utf-8")
    (root / "data" / "jobs" / "_names.json").write_text(content, encoding="utf-8")
    capsys.readouterr()

    assert main(["add-job", "--description-file", "data/jobs/_pasted.txt", "--names-file", "data/jobs/_names.json"]) == 1
    assert capsys.readouterr().out.startswith(
        '[FAIL] The names file should be JSON like {"company": "Globex", "role": "Data Engineer", "location": "Remote, Portugal"}')


def saved_job(root, url=None):
    from jobfarming.jobs import add_job
    return add_job(root, "Canonical", "Junior Project Manager", "text\n", url=url).folder


def test_check_open_notes_an_open_and_then_a_closed_posting_in_the_state_file(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch)
    folder = saved_job(root, url="https://job-boards.greenhouse.io/canonical/jobs/5861481")
    answer_with(monkeypatch, "greenhouse-posting.json")
    capsys.readouterr()

    assert main(["check-open", str(folder)]) == 0
    assert capsys.readouterr().out.startswith("[OPEN] The job is still open.")
    assert load_job(folder)["open"] is True

    answer_with(monkeypatch, "greenhouse-not-found.json", status=404)
    assert main(["check-open", str(folder)]) == 0
    assert capsys.readouterr().out.startswith("[CLOSED] Greenhouse has no posting at this link (HTTP 404)")
    state = load_job(folder)
    assert (state["open"], state["company"], state["url"]) == (False, "Canonical", "https://job-boards.greenhouse.io/canonical/jobs/5861481")


@pytest.mark.parametrize("url, expected", [
    ("https://www.linkedin.com/jobs/view/123", "[UNKNOWN] This link isn't on a job system or job feed jobfarming reads: it reads Greenhouse, Ashby, Lever, "
                                               "Recruitee, Teamtailor, Workable, SmartRecruiters, Workday, Breezy HR, Gem, BambooHR, Personio, Rippling and Pinpoint posting links, and postings "
                                               "on the job feeds Remotive, Himalayas, RemoteOK, Jobicy, We Work Remotely, Working Nomads, Hacker News. "
                                               "Open the link to check by hand. Nothing was changed.\n"),
    (None, "[UNKNOWN] This job was saved without a link. Open the job's page to check by hand, or add its link: run add-job again with --link. Nothing was changed.\n"),
])
def test_check_open_without_a_checkable_link_says_to_check_by_hand_and_changes_nothing(tmp_path, monkeypatch, capsys, url, expected):
    root = repo(tmp_path, monkeypatch)
    folder = saved_job(root, url=url)
    before = (folder / "state.yaml").read_bytes()
    monkeypatch.setattr("jobfarming.search.fetch._urlopen", lambda url: pytest.fail("no request should be sent"))
    capsys.readouterr()

    assert main(["check-open", str(folder)]) == 1
    assert capsys.readouterr().out == expected
    assert (folder / "state.yaml").read_bytes() == before


def test_check_open_on_a_folder_that_is_not_a_job_says_how_to_fix_it(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch)
    capsys.readouterr()

    assert main(["check-open", str(root / "data" / "jobs" / "nope")]) == 1
    assert capsys.readouterr().out.endswith("Give the job's name or folder, like data/jobs/<company-role>. No job is saved yet: add one with add-job.\n")


def test_add_job_from_a_pasted_description_keeps_the_link_it_was_read_from(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch)
    (root / "data" / "jobs" / "_pasted.txt").write_text("We need Python.\n", encoding="utf-8")
    monkeypatch.setattr("jobfarming.search.fetch._urlopen", lambda url: pytest.fail("a link given with a description is not fetched"))

    assert main(["add-job", "--description-file", "data/jobs/_pasted.txt", "--company", "Globex", "--role", "Dev",
                 "--link", "careers.globex.com/jobs/42"]) == 0

    assert load_job(root / "data" / "jobs" / "globex-dev")["url"] == "https://careers.globex.com/jobs/42"


def test_add_job_takes_a_link_only_with_a_description_file(tmp_path, monkeypatch, capsys):
    repo(tmp_path, monkeypatch)

    with pytest.raises(SystemExit) as exit:
        main(["add-job", "--url", "https://jobs.lever.co/a/1", "--link", "https://jobs.lever.co/a/1"])
    assert exit.value.code == 2


ASHBY_LINK = "https://jobs.ashbyhq.com/Ashby/7458d4e9-da2e-47bd-98cb-adfda43d42b2"


def board_without_the_job(monkeypatch):
    board = json.loads((FETCH_FIXTURES / "ashby-board.json").read_text(encoding="utf-8"))
    board["jobs"] = board["jobs"][1:]
    monkeypatch.setattr("jobfarming.search.fetch._urlopen", lambda url: (200, json.dumps(board).encode()))


def test_a_job_added_from_its_link_is_noted_open_and_an_ashby_job_dropped_from_its_board_later_is_closed(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch)
    answer_with(monkeypatch, "ashby-board.json")
    assert main(["add-job", "--url", ASHBY_LINK, "--company", "Ashby"]) == 0
    folder = root / "data" / "jobs" / "ashby-engineering-manager-eu"
    assert load_job(folder)["open"] is True and "checked" in load_job(folder)

    board_without_the_job(monkeypatch)
    capsys.readouterr()
    assert main(["check-open", str(folder)]) == 0
    assert capsys.readouterr().out.startswith("[CLOSED] The company's Ashby board no longer lists this job.")
    assert load_job(folder)["open"] is False


def test_an_ashby_job_saved_from_its_page_and_missing_from_the_board_is_no_verdict(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch)
    (root / "data" / "jobs" / "_pasted.txt").write_text("We need Python.\n", encoding="utf-8")
    assert main(["add-job", "--description-file", "data/jobs/_pasted.txt", "--company", "Ashby", "--role", "Dev", "--link", ASHBY_LINK]) == 0
    folder = root / "data" / "jobs" / "ashby-dev"
    before = (folder / "state.yaml").read_bytes()
    board_without_the_job(monkeypatch)
    capsys.readouterr()

    assert main(["check-open", str(folder)]) == 1
    assert capsys.readouterr().out.startswith("[UNKNOWN] The company's Ashby board doesn't list this job")
    assert (folder / "state.yaml").read_bytes() == before


def test_adding_a_saved_job_again_with_its_link_adds_the_missing_link_and_nothing_else(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch)
    folder = saved_job(root)
    (root / "data" / "jobs" / "_pasted.txt").write_text("text\n", encoding="utf-8")
    add = ["add-job", "--description-file", "data/jobs/_pasted.txt", "--company", "Canonical", "--role", "Junior Project Manager"]
    capsys.readouterr()

    assert main([*add, "--link", "https://job-boards.greenhouse.io/canonical/jobs/5861481"]) == 0
    assert capsys.readouterr().out.startswith(f"This job is already saved in {folder}; its link was added, nothing else was changed.")
    assert load_job(folder)["url"] == "https://job-boards.greenhouse.io/canonical/jobs/5861481"

    assert main([*add, "--link", "https://job-boards.greenhouse.io/canonical/jobs/999"]) == 0  # never replaces a saved link
    assert load_job(folder)["url"] == "https://job-boards.greenhouse.io/canonical/jobs/5861481"


@pytest.mark.parametrize("link", ["not a link", "javascript:alert(1)", "https://", "ftp://example.com/x"])
def test_add_job_refuses_a_link_that_is_not_a_web_address(tmp_path, monkeypatch, capsys, link):
    root = repo(tmp_path, monkeypatch)
    (root / "data" / "jobs" / "_pasted.txt").write_text("text\n", encoding="utf-8")
    capsys.readouterr()

    assert main(["add-job", "--description-file", "data/jobs/_pasted.txt", "--company", "Globex", "--role", "Dev", "--link", link]) == 1
    assert capsys.readouterr().out.startswith("[FAIL] --link should be the job's web address, like https://careers.globex.com/jobs/42")
    assert not (root / "data" / "jobs" / "globex-dev").exists()


def test_add_job_with_a_blank_link_saves_no_link(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch)
    (root / "data" / "jobs" / "_pasted.txt").write_text("text\n", encoding="utf-8")

    assert main(["add-job", "--description-file", "data/jobs/_pasted.txt", "--company", "Globex", "--role", "Dev", "--link", "  "]) == 0
    assert "url" not in load_job(root / "data" / "jobs" / "globex-dev")


def test_fit_report_links_to_the_saved_job(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, skills=PYTHON)
    folder = add_globex(root, GOOD_REPORT)
    state = folder / "state.yaml"
    state.write_text(state.read_text(encoding="utf-8") + "url: https://jobs.lever.co/globex/1\n", encoding="utf-8")

    assert main(["fit", str(folder)]) == 0
    assert '<a href="https://jobs.lever.co/globex/1">Open the job</a>' in (folder / "fit.html").read_text(encoding="utf-8")


def test_check_open_that_cant_write_the_state_file_says_how_to_fix_it(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch)
    folder = saved_job(root, url="https://job-boards.greenhouse.io/canonical/jobs/5861481")
    answer_with(monkeypatch, "greenhouse-posting.json")
    state = folder / "state.yaml"
    state.chmod(stat.S_IREAD)
    capsys.readouterr()
    try:
        assert main(["check-open", str(folder)]) == 1
    finally:
        state.chmod(stat.S_IREAD | stat.S_IWRITE)
    out = capsys.readouterr().out
    assert out.startswith(f"[FAIL] Can't write {state}") and "read-only" in out


def test_check_open_treats_a_blank_link_as_no_link(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch)
    folder = saved_job(root)
    (folder / "state.yaml").write_text((folder / "state.yaml").read_text(encoding="utf-8") + "url: '  '\n", encoding="utf-8")
    capsys.readouterr()

    assert main(["check-open", str(folder)]) == 1
    assert "saved without a link" in capsys.readouterr().out


def test_check_open_without_a_verdict_says_what_was_last_recorded(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch)
    folder = saved_job(root, url="https://jobs.lever.co/palantir/6ed76ce8-4156-4b60-b120-403538bd66cd")
    from datetime import date

    from jobfarming.jobs import record_check
    record_check(folder, True, today=date(2026, 12, 1))
    answer_with(monkeypatch, "lever-not-found.json", status=404)
    capsys.readouterr()

    assert main(["check-open", str(folder)]) == 1
    assert capsys.readouterr().out.endswith("Nothing was changed: the last answer, open on 2026-12-01, is still recorded.\n")


@pytest.mark.parametrize("state", ["company: Acme\nrole: Dev\nchecked: 2026-13-45\n", None])
def test_check_open_on_a_broken_or_mistyped_job_says_how_to_fix_it(tmp_path, monkeypatch, capsys, state):
    root = repo(tmp_path, monkeypatch)
    folder = saved_job(root)
    if state:
        (folder / "state.yaml").write_text(state, encoding="utf-8")
    capsys.readouterr()

    assert main(["check-open", str(folder) if state else "data/jobs/canonical-junior-p"]) == 1
    out = capsys.readouterr().out
    assert out.startswith("[FAIL] ") and "Traceback" not in out
    assert ("date that doesn't exist" if state else "The closest are:\n  canonical-junior-project-manager") in out


def test_add_job_from_the_link_of_a_saved_job_reuses_it_without_asking_for_the_company(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch)
    folder = saved_job(root, url="https://jobs.lever.co/palantir/6ed76ce8-4156-4b60-b120-403538bd66cd")
    monkeypatch.setattr("jobfarming.search.fetch._urlopen", lambda url: pytest.fail("a saved job is not fetched again"))
    capsys.readouterr()

    assert main(["add-job", "--url", "jobs.lever.co/palantir/6ed76ce8-4156-4b60-b120-403538bd66cd/apply"]) == 0
    assert capsys.readouterr().out.startswith(f"This job is already saved in {folder}; nothing was changed.")


def test_status_by_job_name_takes_the_note_from_a_file_and_jobs_lists_it(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch)
    folder = saved_job(root)
    (root / "data" / "jobs" / "_note.txt").write_text("﻿Recruiter said: \"we'll call\" $soon\n", encoding="utf-8")
    capsys.readouterr()

    assert main(["status", "canonical-junior-project-manager", "applied", "--note-file", "data/jobs/_note.txt"]) == 0
    assert capsys.readouterr().out.startswith("[OK] Canonical, Junior Project Manager: Applied on ")
    state = load_job(folder)
    assert state["status"] == "Applied"
    assert state["history"][-1]["note"] == "Recruiter said: \"we'll call\" $soon"

    assert main(["status", str(folder), "Interview", "--note", "first round"]) == 0
    assert load_job(folder)["history"][-1]["note"] == "first round"
    capsys.readouterr()

    assert main(["jobs"]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines[0].split() == ["Verdict", "Status", "Changed", "Job"]
    assert lines[1].split()[-1] == "canonical-junior-project-manager"
    assert lines[1].split()[:2] == ["-", "Interview"]


def test_status_takes_the_start_of_a_jobs_name(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch)
    folder = saved_job(root)
    capsys.readouterr()

    assert main(["status", "canonical", "Applied"]) == 0
    assert "status: Applied" in (folder / "state.yaml").read_text(encoding="utf-8")


def test_status_with_an_unknown_status_or_job_fails_with_its_fix(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch)
    folder = saved_job(root)
    before = (folder / "state.yaml").read_bytes()
    capsys.readouterr()

    assert main(["status", "canonical-junior-project-manager", "Ghosted"]) == 1
    assert capsys.readouterr().out == ("[FAIL] `Ghosted` isn't a status. Use one of: Evaluated, Applied, Responded, Assessment, Interview, "
                                       "Offer, Hired, Rejected, Discarded.\n")
    assert main(["status", "canonical-pm", "Applied"]) == 1
    assert capsys.readouterr().out.endswith("The closest are:\n  canonical-junior-project-manager\n")
    assert main(["status", "canonical-junior-project-manager", "Applied", "--note-file", "nope.txt"]) == 1
    assert capsys.readouterr().out == "[FAIL] nope.txt doesn't exist. Check the path.\n"
    assert (folder / "state.yaml").read_bytes() == before


def test_jobs_says_how_to_start_with_none_and_flags_a_job_it_cant_read(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch)
    capsys.readouterr()
    assert main(["jobs"]) == 0
    assert capsys.readouterr().out == "No job is saved yet: add one with add-job.\n"

    saved_job(root)
    broken = root / "data" / "jobs" / "umbrella-chemist"
    broken.mkdir()
    (broken / "state.yaml").write_text("company: [unclosed\n", encoding="utf-8")
    assert main(["jobs"]) == 1
    out = capsys.readouterr().out
    assert out.splitlines()[1].endswith("  canonical-junior-project-manager")
    assert "\n[FAIL] umbrella-chemist: " in out
    assert "isn't valid YAML at line" in out and "Your documents in the folder are fine." in out
    assert "delete" not in out.lower()  # the folder holds the CV, the letter and the history


def test_jobs_shows_the_verdict_as_it_was_checked_by_fit_not_as_fit_json_was_edited_later(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, skills=PYTHON)
    folder = add_globex(root, {**GOOD_REPORT, "verdict": "Maybe"})
    assert main(["fit", "globex-backend-engineer"]) == 0
    (folder / "fit.json").write_text(json.dumps(GOOD_REPORT), encoding="utf-8")  # Go, not checked yet
    capsys.readouterr()

    assert main(["jobs"]) == 0
    assert capsys.readouterr().out.splitlines()[1].split()[:2] == ["Maybe", "Evaluated"]
    assert main(["fit", "data/jobs/globex-backend-engineer"]) == 0
    capsys.readouterr()
    assert main(["jobs"]) == 0
    assert capsys.readouterr().out.splitlines()[1].split()[:2] == ["Go", "Evaluated"]


@pytest.mark.parametrize("given", [".", "", "data", "data/jobs/", "..", "elsewhere"])
def test_a_job_argument_that_names_no_saved_job_lists_the_jobs_and_never_says_to_delete_a_folder(tmp_path, monkeypatch, capsys, given):
    root = repo(tmp_path, monkeypatch)
    saved_job(root)
    elsewhere = root / "elsewhere"
    elsewhere.mkdir()
    (elsewhere / "state.yaml").write_text("company: X\nrole: Y\n", encoding="utf-8")
    capsys.readouterr()

    for command in (["status", given, "Applied"], ["check-open", given], ["fit", given]):
        assert main(command) == 1
        out = capsys.readouterr().out
        assert out.startswith(f"[FAIL] There's no saved job in `{given}`. " if given else "[FAIL] No job was named. ")
        assert "delete" not in out
        assert out.endswith(":\n  canonical-junior-project-manager\n")  # the only saved job, close or not
    assert (elsewhere / "state.yaml").read_text(encoding="utf-8") == "company: X\nrole: Y\n"


def test_a_job_name_with_a_trailing_slash_is_the_job(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch)
    folder = saved_job(root)

    assert main(["status", "canonical-junior-project-manager/", "Hired"]) == 0
    assert load_job(folder)["status"] == "Hired"


def test_status_says_so_when_the_job_already_has_that_status(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch)
    saved_job(root)
    assert main(["status", "canonical-junior-project-manager", "Applied"]) == 0
    capsys.readouterr()

    assert main(["status", "canonical-junior-project-manager", "applied"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("[OK] Canonical, Junior Project Manager is already Applied, since ")
    assert out.endswith("; nothing was changed.\n")


def test_status_with_a_note_file_that_isnt_utf8_or_a_read_only_state_file_fails_with_its_fix(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch)
    folder = saved_job(root)
    state = folder / "state.yaml"
    before = state.read_bytes()
    (root / "data" / "jobs" / "_note.txt").write_bytes(b"caf\xe9")
    capsys.readouterr()

    assert main(["status", "canonical-junior-project-manager", "Applied", "--note-file", "data/jobs/_note.txt"]) == 1
    out = capsys.readouterr().out
    assert out == ("[FAIL] data/jobs/_note.txt isn't saved as UTF-8. Open it in your editor and save it with UTF-8 encoding, "
                   "then run this again.\n")

    state.chmod(stat.S_IREAD)
    try:
        assert main(["status", "canonical-junior-project-manager", "Applied"]) == 1
        out = capsys.readouterr().out
        assert out.startswith("[FAIL] Can't write") and "make it writable or close it" in out
    finally:
        state.chmod(stat.S_IREAD | stat.S_IWRITE)
    assert state.read_bytes() == before
    with pytest.raises(SystemExit) as e:
        main(["status", "canonical-junior-project-manager", "Applied", "--note", "a", "--note-file", "f"])
    assert e.value.code == 2
    assert state.read_bytes() == before


def test_jobs_shows_career_ops_score_when_there_is_no_fit_report_and_each_job_once_by_its_name(tmp_path, monkeypatch, capsys):
    from datetime import date

    from jobfarming.jobs import add_job
    root = repo(tmp_path, monkeypatch)
    job = add_job(root, "Initech", "Developer", "text\n", today=date(2026, 12, 9))
    (job.folder / "state.yaml").write_text((job.folder / "state.yaml").read_text(encoding="utf-8") + "career_ops_score: 4\n",
                                           encoding="utf-8")
    add_job(root, "Globex", "Senior Staff Software Engineer, Payments Infrastructure", "text\n", today=date(2026, 12, 1))
    capsys.readouterr()

    assert main(["jobs"]) == 0
    assert capsys.readouterr().out == (
        "Verdict           Status  Changed     Job\n"
        "-                 -       2026-12-01  globex-senior-staff-software-engineer-payments-infrastructure\n"
        "4.0/5 career-ops  -       2026-12-09  initech-developer\n"
    )


def test_jobs_stays_within_100_columns_and_puts_a_name_too_long_for_its_row_on_a_line_of_its_own(tmp_path, monkeypatch, capsys):
    from datetime import date

    from jobfarming.jobs import add_job
    root = repo(tmp_path, monkeypatch)
    job = add_job(root, "Initech", "Developer", "text\n", today=date(2026, 12, 9))
    (job.folder / "state.yaml").write_text((job.folder / "state.yaml").read_text(encoding="utf-8") + "career_ops_score: 4\n",
                                           encoding="utf-8")
    long = add_job(root, "Globex Corporation International", "Senior Staff Software Engineer, Payments Platform",
                   "text\n", today=date(2026, 12, 1))
    main(["status", long.slug, "Assessment"])
    capsys.readouterr()

    assert main(["jobs"]) == 0
    today = date.today().isoformat()
    out = capsys.readouterr().out
    assert out == (
        "Verdict           Status      Changed     Job\n"
        f"-                 Assessment  {today}\n"
        f"  {long.slug}\n"
        "4.0/5 career-ops  -           2026-12-09  initech-developer\n"
    )
    assert len(long.slug) > 70 and max(len(line) for line in out.splitlines()) <= 100


def test_a_jobs_row_of_exactly_100_columns_stays_on_one_line_and_one_of_101_puts_the_name_on_its_own(tmp_path, monkeypatch, capsys):
    from datetime import date

    from jobfarming.jobs import add_job
    root = repo(tmp_path, monkeypatch)
    fits = add_job(root, "A", "x" * 69, "text\n", today=date(2026, 12, 1)).slug
    over = add_job(root, "A", "y" * 70, "text\n", today=date(2026, 12, 1)).slug
    capsys.readouterr()

    assert main(["jobs"]) == 0
    lines = capsys.readouterr().out.splitlines()

    assert lines[1] == f"-        -       2026-12-01  {fits}" and len(lines[1]) == 100
    assert lines[2:] == ["-        -       2026-12-01", f"  {over}"]


def test_jobs_notes_no_duplicate_link_whose_other_job_is_already_discarded(tmp_path, monkeypatch, capsys):
    from jobfarming.jobs import add_job
    root = repo(tmp_path, monkeypatch)
    link = "https://job-boards.greenhouse.io/canonical/jobs/5861481"
    saved_job(root, url=link)
    main(["status", "canonical-junior-project-manager", "Applied"])
    extra = add_job(root, "Canonical", "Junior PM", "text\n").folder
    (extra / "state.yaml").write_text((extra / "state.yaml").read_text(encoding="utf-8") + f"url: {link}\n", encoding="utf-8")
    main(["status", "canonical-junior-pm", "Discarded"])
    capsys.readouterr()

    assert main(["jobs"]) == 0
    assert not any(line.startswith("[NOTE]") for line in capsys.readouterr().out.splitlines())


def test_jobs_notes_a_job_whose_link_another_saved_job_has_and_changes_no_file(tmp_path, monkeypatch, capsys):
    from jobfarming.jobs import add_job
    root = repo(tmp_path, monkeypatch)
    link = "https://job-boards.greenhouse.io/canonical/jobs/5861481"
    kept = saved_job(root, url=link)
    main(["status", "canonical-junior-project-manager", "Applied"])
    extra = add_job(root, "Canonical", "Junior PM", "text\n").folder  # saved before the fixes, with the same link
    (extra / "state.yaml").write_text((extra / "state.yaml").read_text(encoding="utf-8") + f"url: {link}?gh_src=x\n", encoding="utf-8")
    before = {p: p.read_bytes() for p in (root / "data" / "jobs").rglob("*") if p.is_file()}
    capsys.readouterr()

    assert main(["jobs"]) == 0
    out = capsys.readouterr().out.splitlines()

    assert out[-1] == (f"[NOTE] {extra.name} has the same link as {kept.name}. If they are one job, set this one aside with "
                       f"`jobfarming status {extra.name} Discarded`: its files are kept.")
    assert len(out) == 4
    assert {p: p.read_bytes() for p in (root / "data" / "jobs").rglob("*") if p.is_file()} == before


FOUNDER = "- id: saynt\n  organization: Saynt AI\n  start: 2024-03\n  end: present\n  titles: [Co-Founder]\n"


def test_jobs_notes_a_document_that_no_longer_passes_the_trace_check_and_one_that_isnt_json(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, experience=FOUNDER, skills=PYTHON)
    folder = add_globex(root)
    cv = {"sections": [{"heading": "Experience", "items": [{"title": {"text": "Co-Founder, Saynt AI", "cites": ["saynt"]}}]}]}
    (folder / "cv.json").write_text(json.dumps(cv), encoding="utf-8")
    assert main(["trace", "data/jobs/globex-backend-engineer/cv.json"]) == 0
    capsys.readouterr()
    assert main(["jobs"]) == 0
    assert "[NOTE]" not in capsys.readouterr().out

    (root / "data" / "profile" / "preferences.yaml").write_text("never_use: [Co-Founder]\n", encoding="utf-8")
    (folder / "cover.json").write_text("{not json", encoding="utf-8")
    assert main(["jobs"]) == 0
    notes = [line for line in capsys.readouterr().out.splitlines() if line.startswith("[NOTE]")]

    assert notes == [
        '[NOTE] globex-backend-engineer: its CV no longer passes the trace check (it uses "Co-Founder", which is in never_use). '
        "Rewrite it before you send it: run `jobfarming trace data/jobs/globex-backend-engineer/cv.json` to see the lines.",
        "[NOTE] globex-backend-engineer: its cover letter can't be checked: cover.json isn't valid JSON. "
        "Fix it before you send it: run `jobfarming trace data/jobs/globex-backend-engineer/cover.json` to see where.",
    ]


@pytest.mark.parametrize("status, noted", [("Applied", True), ("Rejected", False), ("Discarded", False), ("Hired", False)])
def test_jobs_notes_no_outdated_document_of_an_application_that_is_over(tmp_path, monkeypatch, capsys, status, noted):
    root = repo(tmp_path, monkeypatch, experience=FOUNDER, skills=PYTHON,
                preferences="never_use: [Co-Founder]\n")
    folder = add_globex(root)
    cv = {"sections": [{"heading": "Experience", "items": [{"title": {"text": "Co-Founder, Saynt AI", "cites": ["saynt"]}}]}]}
    (folder / "cv.json").write_text(json.dumps(cv), encoding="utf-8")
    assert main(["status", "globex-backend-engineer", status]) == 0
    capsys.readouterr()

    assert main(["jobs"]) == 0
    assert ("[NOTE]" in capsys.readouterr().out) == noted


def test_jobs_prints_an_aligned_table_with_a_dash_for_what_is_not_known_yet(tmp_path, monkeypatch, capsys):
    from datetime import date

    from jobfarming.jobs import add_job
    root = repo(tmp_path, monkeypatch)
    add_job(root, "Initech", "Developer", "text\n", today=date(2026, 12, 9))
    add_job(root, "Globex Corporation", "QA", "text\n", today=date(2026, 12, 1))
    main(["status", "initech-developer", "Applied"])
    capsys.readouterr()

    assert main(["jobs"]) == 0
    today = date.today().isoformat()
    assert capsys.readouterr().out == (
        "Verdict  Status   Changed     Job\n"
        "-        -        2026-12-01  globex-corporation-qa\n"
        f"-        Applied  {today}  initech-developer\n"
    )


BLOCKS_GLOBEX = "title_keywords: [product]\nmax_years_required: 3\nblocked_companies:\n  - {name: Globex Corp., reason: Rejected me twice}\n"


def test_filters_lists_what_the_job_fails_and_fit_insists_on_it_then_shows_the_reason(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, skills=PYTHON, preferences=BLOCKS_GLOBEX)
    (root / "pasted.txt").write_text("Backend Engineer at Globex.\nRequirements:\n- 5+ years of experience in payments.\n- Python.\n", encoding="utf-8")
    assert main(["add-job", "--company", "globex corp", "--role", "Backend Engineer", "--description-file", "pasted.txt"]) == 0
    folder = root / "data" / "jobs" / "globex-corp-backend-engineer"
    capsys.readouterr()

    assert main(["filters", "globex-corp-backend-engineer"]) == 0
    assert capsys.readouterr().out == (
        "[SKIP] You blocked globex corp: Rejected me twice. Deal-breaker: "
        '{"preference": "blocked_companies", "job_says": "globex corp"}\n'
        "[SKIP] The job asks for 5+ years of experience; your limit is 3. Deal-breaker: "
        '{"preference": "max_years_required", "job_says": "5+ years of experience in payments."}\n'
        "[WARN] The title has none of your title keywords.\n"
    )

    (folder / "fit.json").write_text(json.dumps(GOOD_REPORT), encoding="utf-8")
    assert main(["fit", "globex-corp-backend-engineer"]) == 1
    out = capsys.readouterr().out
    assert "You blocked globex corp: Rejected me twice. Add" in out and "your limit is 3. Add" in out

    hits = [{"preference": "blocked_companies", "job_says": "globex corp"},
            {"preference": "max_years_required", "job_says": "5+ years of experience in payments."}]
    (folder / "fit.json").write_text(json.dumps({**GOOD_REPORT, "deal_breakers": hits, "verdict": "Skip"}), encoding="utf-8")
    assert main(["fit", "globex-corp-backend-engineer"]) == 0
    assert capsys.readouterr().out.startswith("[WARN] The title has none of your title keywords.\nVerdict: Skip.")
    html = (folder / "fit.html").read_text(encoding="utf-8")
    assert "Blocked company</strong>: the job says “globex corp” — You blocked globex corp: Rejected me twice." in html
    assert "Years of experience</strong>: the job says “5+ years of experience in payments.” — The job asks for 5+ years" in html


def test_filters_warns_of_a_blocked_title_word_or_location_phrase_which_the_fit_report_judges(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, skills=PYTHON, preferences="blocked_title_words: [Senior]\nblocked_location_phrases: [US only]\n")
    (root / "pasted.txt").write_text("Backend Engineer at Globex. This role is US only.\n", encoding="utf-8")
    assert main(["add-job", "--company", "Globex", "--role", "Senior Backend Engineer", "--description-file", "pasted.txt"]) == 0
    capsys.readouterr()

    assert main(["filters", "globex-senior-backend-engineer"]) == 0
    assert capsys.readouterr().out == (
        "[WARN] The description says “US only”, one of your blocked location phrases.\n"
        "[WARN] The title has Senior, one of your blocked title words.\n"
    )


def test_filters_with_none_set_or_none_failed_says_the_job_passes(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, skills=PYTHON)
    add_globex(root)
    capsys.readouterr()

    assert main(["filters", "globex-backend-engineer"]) == 0
    assert capsys.readouterr().out == "[OK] The job passes your search filters. Deal-breakers such as location and pay are judged in the fit report.\n"


def test_filters_says_what_it_cant_read_and_how_to_fix_it(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, skills=PYTHON)
    add_globex(root)
    capsys.readouterr()

    assert main(["filters", "no-such-job"]) == 1
    assert capsys.readouterr().out.startswith("[FAIL] There's no saved job in `no-such-job`.")

    (root / "data" / "profile" / "preferences.yaml").write_text("max_years_required: 2+\n", encoding="utf-8")
    assert main(["filters", "globex-backend-engineer"]) == 1
    assert "jobfarming validate" in capsys.readouterr().out

    (root / "data" / "profile" / "preferences.yaml").write_text("max_years_required: 3\n", encoding="utf-8")
    (root / "data" / "jobs" / "globex-backend-engineer" / "description.txt").unlink()
    assert main(["filters", "globex-backend-engineer"]) == 1
    out = capsys.readouterr().out
    assert out.startswith("[FAIL] ") and "description.txt doesn't exist. Save the job's description there again as text" in out


def test_fit_failing_after_a_filter_changed_says_the_old_report_was_removed(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, skills=PYTHON)
    folder = add_globex(root, GOOD_REPORT)
    assert main(["fit", "globex-backend-engineer"]) == 0
    assert (folder / "fit.html").exists()
    (root / "data" / "profile" / "preferences.yaml").write_text(
        "blocked_companies:\n  - {name: Globex, reason: Rejected me twice}\n", encoding="utf-8")
    capsys.readouterr()

    assert main(["fit", "globex-backend-engineer"]) == 1
    out = capsys.readouterr().out
    assert "[FAIL] deal_breakers: []\n" in out
    assert "[FAIL] Not rendered, and the old fit.html was removed because it no longer matches: fix the problems above" in out
    assert not (folder / "fit.html").exists()


SCAN_FIXTURES = Path(__file__).parent / "fixtures" / "scan"


def boards(monkeypatch, *answers):
    """Answer the network with saved board responses, in order; returns the URLs asked for."""
    queue, asked = list(answers), []

    def opener(url, **limits):
        asked.append(url)
        status, name = queue.pop(0)
        return status, (SCAN_FIXTURES / name).read_bytes() if name else b""

    monkeypatch.setattr("jobfarming.search.fetch._urlopen", opener)
    monkeypatch.setattr("jobfarming.search.scan.time.sleep", lambda seconds: None)
    return asked


def boards_by_system(monkeypatch, **answers):
    """Like `boards`, with a queue for each job system (`lever=[...]`), since different systems are read at the same time."""
    queues = {system: list(queue) for system, queue in answers.items()}

    def opener(url, **limits):
        status, name = next(queue for system, queue in queues.items() if system in url).pop(0)
        return status, (SCAN_FIXTURES / name).read_bytes() if name else b""

    monkeypatch.setattr("jobfarming.search.fetch._urlopen", opener)
    monkeypatch.setattr("jobfarming.search.scan.time.sleep", lambda seconds: None)


def test_add_company_reads_the_board_first_and_saves_it_once(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch)
    boards(monkeypatch, (200, "greenhouse-board.json"), (200, "lever-board.json"), (200, "lever-board.json"))
    capsys.readouterr()

    assert main(["add-company", "job-boards.greenhouse.io/canonical/jobs/5861481"]) == 0
    assert capsys.readouterr().out == ("[OK] Tracking Canonical (https://job-boards.greenhouse.io/canonical): 2 open postings right now. "
                                       "Run `jobfarming scan` to add the new ones to your pipeline.\n")
    assert main(["add-company", "https://jobs.lever.co/palantir", "--name", "Palantir"]) == 0
    capsys.readouterr()
    assert main(["add-company", "https://jobs.lever.co/palantir/"]) == 0
    assert capsys.readouterr().out == "[OK] Palantir is already tracked (https://jobs.lever.co/palantir); nothing was changed.\n"

    text = (root / "data" / "companies.yaml").read_text(encoding="utf-8")
    assert text.startswith("# Companies whose job boards `jobfarming scan` reads.")
    assert text.endswith("- {name: Canonical, board: https://job-boards.greenhouse.io/canonical}\n"
                         "- {name: Palantir, board: https://jobs.lever.co/palantir}\n")


def test_scan_lists_the_new_postings_and_failed_boards_then_adds_nothing_the_second_time(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, preferences="title_keywords: [manager]\n")
    (root / "data" / "companies.yaml").write_text(
        "- {name: Canonical, board: https://job-boards.greenhouse.io/canonical}\n- {name: Nobody, board: https://jobs.lever.co/nobody}\n",
        encoding="utf-8")
    boards_by_system(monkeypatch, greenhouse=[(200, "greenhouse-board.json")] * 2, lever=[(404, None), (200, "lever-board.json")])
    capsys.readouterr()

    assert main(["scan"]) == 1
    assert capsys.readouterr().out == (
        "Reading the Canonical board...\n"
        "Reading the Nobody board...\n"
        "[NEW] Canonical: Junior Project Manager (Home Based - Americas; Home Based - APAC) "
        "https://job-boards.greenhouse.io/canonical/jobs/5861481\n"
        "2 new postings: 1 passed your search filters, and 1 was skipped by them (each with its reason in data/pipeline.yaml).\n"
        "[FAIL] Nobody: Lever has no board called `nobody` (HTTP 404). Open the company's careers page, follow it to its list of jobs, "
        "and use that link. If it's a board you track, it is gone: stop tracking it with "
        "`jobfarming remove-company https://jobs.lever.co/nobody`, or track its new board with `jobfarming add-company <link>`.\n"
    )

    (root / "data" / "companies.yaml").write_text("- {name: Canonical, board: https://job-boards.greenhouse.io/canonical}\n", encoding="utf-8")
    assert main(["scan"]) == 0
    assert capsys.readouterr().out == "Reading the Canonical board...\nNo new postings since your last scan.\n"


def test_scan_says_which_postings_found_earlier_pass_or_fail_the_filters_now(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, preferences="title_keywords: [project manager]\n")
    (root / "data" / "companies.yaml").write_text("- {name: Canonical, board: https://job-boards.greenhouse.io/canonical}\n", encoding="utf-8")
    boards(monkeypatch, *[(200, "greenhouse-board.json")] * 2)
    assert main(["scan"]) == 0
    (root / "data" / "profile" / "preferences.yaml").write_text("title_keywords: [engineer]\n", encoding="utf-8")
    capsys.readouterr()

    assert main(["scan"]) == 0
    assert capsys.readouterr().out == (
        "Reading the Canonical board...\n"
        "[PASSES NOW] Canonical: Senior Data Engineer (Remote - EMEA) https://job-boards.greenhouse.io/canonical/jobs/5900001\n"
        "No new postings since your last scan.\n"
        "Postings found earlier, checked again with your search filters: 1 passes now, and 1 is skipped now (each with its reason in "
        "data/pipeline.yaml).\n")


def test_scan_says_which_board_it_didnt_read_whole(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch)
    (root / "data" / "companies.yaml").write_text("- {name: Globex, board: https://globex.wd5.myworkdayjobs.com/Careers}\n", encoding="utf-8")
    page = json.dumps({"total": 40, "jobPostings": [{"title": "Dev", "externalPath": "/job/Lisbon/Dev_JR1"}] * 20}).encode()
    answers = [(200, page), (503, b"")]
    monkeypatch.setattr("jobfarming.search.fetch._urlopen", lambda url, data, **limits: answers.pop(0))
    monkeypatch.setattr("jobfarming.search.scan.time.sleep", lambda seconds: None)
    capsys.readouterr()

    assert main(["scan"]) == 0
    assert capsys.readouterr().out == (
        "Reading the Globex board...\n"
        "[NEW] Globex: Dev https://globex.wd5.myworkdayjobs.com/Careers/job/Lisbon/Dev_JR1\n"
        "[NOTE] Globex: Read the first 20 of at least 40 postings, then: Workday answered HTTP 503 instead of the board. Run this again later.\n"
        "1 new posting: 1 passed your search filters, and 0 were skipped by them (each with its reason in data/pipeline.yaml).\n")


def test_scan_or_add_company_that_cant_start_says_how_to_fix_it_and_saves_nothing(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch)
    boards(monkeypatch, (404, None))
    capsys.readouterr()

    assert main(["scan"]) == 1
    assert capsys.readouterr().out == "[FAIL] No company is tracked yet. Add one with `jobfarming add-company <board link>`, or a job feed with `jobfarming add-feed <name>`.\n"

    assert main(["add-company", "https://jobs.ashbyhq.com/nobody"]) == 1
    assert capsys.readouterr().out == ("[FAIL] Ashby has no public board called `nobody` (HTTP 404). Open the company's careers page, "
                                       "follow it to its list of jobs, and use that link. If it's a board you track, it is gone: stop "
                                       "tracking it with `jobfarming remove-company https://jobs.ashbyhq.com/nobody`, or track its "
                                       "new board with `jobfarming add-company <link>`. Nothing was saved.\n")
    assert not (root / "data" / "companies.yaml").exists()


def test_add_company_after_the_last_one_was_removed_keeps_the_comments_and_adds_one_line(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch)
    boards(monkeypatch, (200, "lever-board.json"), (200, "greenhouse-board.json"))
    assert main(["add-company", "https://jobs.lever.co/palantir"]) == 0
    path = root / "data" / "companies.yaml"
    path.write_text("".join(line for line in path.read_text(encoding="utf-8").splitlines(keepends=True) if line.startswith("#")),
                    encoding="utf-8")
    capsys.readouterr()

    assert main(["add-company", "https://boards.greenhouse.io/canonical"]) == 0
    assert path.read_text(encoding="utf-8").endswith(
        "delete its line.\n- {name: Canonical, board: https://job-boards.greenhouse.io/canonical}\n")
    assert path.read_text(encoding="utf-8").startswith("# Companies whose job boards")


def test_add_company_says_how_to_fix_a_companies_file_it_cant_read_and_starts_an_empty_one(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch)
    path = root / "data" / "companies.yaml"
    path.write_bytes("- {name: Nestlé, board: https://jobs.lever.co/nestle}\n".encode("cp1252"))
    boards(monkeypatch, (200, "greenhouse-board.json"))
    capsys.readouterr()

    assert main(["add-company", "https://job-boards.greenhouse.io/canonical"]) == 1
    assert capsys.readouterr().out == ("[FAIL] data/companies.yaml isn't saved as UTF-8. Open it in your editor and save it with UTF-8 "
                                       "encoding, then run this again.\n")

    path.write_text("[]\n", encoding="utf-8")
    assert main(["add-company", "https://job-boards.greenhouse.io/canonical"]) == 0
    assert path.read_text(encoding="utf-8").endswith("\n- {name: Canonical, board: https://job-boards.greenhouse.io/canonical}\n")


def test_the_same_board_written_on_another_host_is_already_tracked(tmp_path, monkeypatch, capsys):
    repo(tmp_path, monkeypatch)
    boards(monkeypatch, (200, "greenhouse-board.json"))
    assert main(["add-company", "https://job-boards.greenhouse.io/canonical"]) == 0
    capsys.readouterr()

    assert main(["add-company", "https://boards.greenhouse.io/Canonical/jobs/5861481"]) == 0
    assert capsys.readouterr().out == "[OK] Canonical is already tracked (https://job-boards.greenhouse.io/canonical); nothing was changed.\n"


def test_scan_waits_a_second_between_two_boards_on_the_same_job_system(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch)
    (root / "data" / "companies.yaml").write_text(
        "- {name: Canonical, board: https://job-boards.greenhouse.io/canonical}\n- {name: Acme, board: https://job-boards.greenhouse.io/acme}\n",
        encoding="utf-8")
    boards(monkeypatch, (200, "greenhouse-board.json"), (200, "greenhouse-board.json"))
    slept = []
    monkeypatch.setattr("jobfarming.search.scan.time.sleep", slept.append)

    assert main(["scan"]) == 0
    assert slept == [1.0]


def test_add_company_keeps_your_comments_and_names_the_company_from_its_board(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch)
    path = root / "data" / "companies.yaml"
    path.write_text("# my list\n- name: A  # note\n  board: https://jobs.lever.co/a\n", encoding="utf-8")
    board = json.loads((SCAN_FIXTURES / "greenhouse-board.json").read_text(encoding="utf-8"))
    for job in board["jobs"]:
        job["company_name"] = "Canonical Ltd"
    (tmp_path / "renamed.json").write_text(json.dumps(board), encoding="utf-8")
    boards(monkeypatch, (200, "lever-board.json"), (200, str(tmp_path / "renamed.json")))
    capsys.readouterr()

    assert main(["add-company", "https://jobs.lever.co/palantir", "--name", "  "]) == 0
    assert capsys.readouterr().out.startswith("[OK] Tracking Palantir (https://jobs.lever.co/palantir): 2 open postings")
    assert main(["add-company", "https://job-boards.greenhouse.io/canonical"]) == 0
    assert capsys.readouterr().out.startswith("[OK] Tracking Canonical Ltd (")
    text = path.read_text(encoding="utf-8")
    assert text.startswith("# my list\n- name: A  # note\n  board: https://jobs.lever.co/a\n")
    assert "# Companies whose" not in text


def test_scan_and_add_company_say_how_to_fix_what_they_cant_read_or_write(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, preferences="max_years_required: lots\n")
    companies = root / "data" / "companies.yaml"
    companies.write_text("- {name: Palantir, board: https://jobs.lever.co/palantir}\n", encoding="utf-8")
    boards(monkeypatch, (200, "lever-board.json"), (200, "lever-board.json"))
    capsys.readouterr()

    assert main(["scan"]) == 1
    assert capsys.readouterr().out.startswith("[FAIL] The profile has 1 problem(s). Run `jobfarming validate`")

    (root / "data" / "profile" / "preferences.yaml").write_text("", encoding="utf-8")
    companies.write_bytes("- {name: Café, board: https://jobs.lever.co/a}\n".encode("cp1252"))
    assert main(["scan"]) == 1
    assert capsys.readouterr().out == ("[FAIL] data/companies.yaml isn't saved as UTF-8. Open it in your editor "
                                       "and save it with UTF-8 encoding, then run this again.\n")

    companies.write_text("- {name: Acme\n", encoding="utf-8")
    assert main(["add-company", "https://jobs.lever.co/palantir"]) == 1
    assert capsys.readouterr().out.startswith("[FAIL] data/companies.yaml isn't valid YAML at line 2.")
    assert companies.read_text(encoding="utf-8") == "- {name: Acme\n"

    companies.write_text("- {name: Palantir, board: https://jobs.lever.co/palantir}\n", encoding="utf-8")
    pipeline = root / "data" / "pipeline.yaml"
    pipeline.write_text("[]\n", encoding="utf-8")
    pipeline.chmod(stat.S_IREAD)
    try:
        assert main(["scan"]) == 1
        out = capsys.readouterr().out
        assert out.startswith("Reading the Palantir board...\n[FAIL] Can't read or write ") and "pipeline.yaml" in out
        assert out.endswith("It may be read-only, or open in another program: make it writable or close it, then run this again.\n")
        assert pipeline.read_text(encoding="utf-8") == "[]\n"
    finally:
        pipeline.chmod(stat.S_IWRITE | stat.S_IREAD)


def test_scan_counts_one_posting_and_shows_no_location_when_the_board_gives_none(tmp_path, monkeypatch, capsys):
    repo(tmp_path, monkeypatch)
    board = json.loads((SCAN_FIXTURES / "lever-board.json").read_text(encoding="utf-8"))[:1]
    board[0]["categories"] = {}
    (tmp_path / "one.json").write_text(json.dumps(board), encoding="utf-8")
    boards(monkeypatch, (200, str(tmp_path / "one.json")), (200, str(tmp_path / "one.json")))
    capsys.readouterr()

    assert main(["add-company", "https://jobs.lever.co/palantir"]) == 0
    assert "1 open posting right now." in capsys.readouterr().out
    assert main(["scan"]) == 0
    assert capsys.readouterr().out == (
        "Reading the Palantir board...\n"
        "[NEW] Palantir: Administrative Business Partner https://jobs.lever.co/palantir/6ed76ce8-4156-4b60-b120-403538bd66cd\n"
        "1 new posting: 1 passed your search filters, and 0 were skipped by them (each with its reason in data/pipeline.yaml).\n")


def test_add_company_to_an_emptied_list_keeps_your_own_comments(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch)
    path = root / "data" / "companies.yaml"
    path.write_text("# companies I like\n", encoding="utf-8")
    boards(monkeypatch, (200, "lever-board.json"))

    assert main(["add-company", "https://jobs.lever.co/palantir"]) == 0
    assert path.read_text(encoding="utf-8") == "# companies I like\n- {name: Palantir, board: https://jobs.lever.co/palantir}\n"


def test_scan_where_every_board_failed_says_none_was_read_and_an_empty_board_gets_a_hint(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch)
    (tmp_path / "empty.json").write_text("[]", encoding="utf-8")
    boards(monkeypatch, (200, str(tmp_path / "empty.json")), (503, None))
    capsys.readouterr()

    assert main(["add-company", "https://jobs.lever.co/spotify"]) == 0
    assert capsys.readouterr().out == (
        "[OK] Tracking Spotify (https://jobs.lever.co/spotify): 0 open postings right now. If the company is hiring, its jobs may "
        "have moved to another job system: check its careers page, and track that board instead.\n")
    assert main(["scan"]) == 1
    assert capsys.readouterr().out.endswith("\nNo board or feed could be read, so nothing was added.\n"
                                            "[FAIL] Spotify: Lever answered HTTP 503 instead of the board. Run this again later.\n")
    assert not (root / "data" / "pipeline.yaml").exists()


CAREER_OPS = Path(__file__).parent / "fixtures" / "career-ops"


def test_import_career_ops_lists_what_it_imported_and_skipped_and_jobs_then_matches_the_tracker(tmp_path, monkeypatch, capsys):
    source = tmp_path / "career-ops"
    shutil.copytree(CAREER_OPS, source)
    (tmp_path / "repo").mkdir()
    repo(tmp_path / "repo", monkeypatch)
    capsys.readouterr()

    assert main(["import-career-ops", str(source)]) == 0
    out = capsys.readouterr().out.splitlines()
    assert out[:5] == [
        "[NEW] Acme: Backend Engineer (Applied) as acme-backend-engineer",
        "[NEW] Globex: Data Engineer (Discarded) as globex-data-engineer",
        "[NEW] Initech: Platform Engineer (Interview) as initech-platform-engineer",
        "[NEW] Umbrella: ML Engineer (Rejected) as umbrella-ml-engineer",
        "[NEW] Hooli: Product Manager (Evaluated) as hooli-product-manager",
    ]
    assert ("[NOTE] Umbrella: ML Engineer has no posting text: paste it into data/jobs/umbrella-ml-engineer/description.txt "
            "before its fit report.") in out
    assert ("[NOTE] Hooli: Product Manager was `Thinking about it` in career-ops, which jobfarming has no status for, so it "
            "is Evaluated: set it with `jobfarming status hooli-product-manager <status>`.") in out
    assert out[-1] == "Imported 5 applications from career-ops."

    assert main(["jobs"]) == 0
    listed = {line.split()[-1]: line.split()[-3] for line in capsys.readouterr().out.splitlines()[1:]}
    assert listed == {"acme-backend-engineer": "Applied", "globex-data-engineer": "Discarded",
                      "hooli-product-manager": "Evaluated", "initech-platform-engineer": "Interview",
                      "umbrella-ml-engineer": "Rejected"}

    assert ("[SEEN] 2 postings career-ops' scans had found are in data/seen.txt: a scan won't list them as new.") in out

    set_status(tmp_path / "repo" / "data" / "jobs" / "acme-backend-engineer", "Interview")
    assert main(["import-career-ops", str(source)]) == 0
    out = capsys.readouterr().out.splitlines()
    assert [line for line in out if line.startswith("[SKIP]")] == [
        "[SKIP] Row 1, Acme: Backend Engineer: already saved as acme-backend-engineer, which is Interview here but is Applied in "
        "career-ops: run `jobfarming status acme-backend-engineer Applied` to match",
        "[SKIP] 4 rows were already saved as jobs, by an earlier import or by you: each was left as it was."]
    assert out[-1] == "Imported 0 applications from career-ops; 5 rows were skipped (above)."


def test_import_career_ops_says_how_many_postings_only_career_ops_filters_dropped_it_took_out_of_seen(tmp_path, monkeypatch, capsys):
    source = tmp_path / "career-ops"
    shutil.copytree(CAREER_OPS, source)
    root = tmp_path / "repo"
    (root / "data").mkdir(parents=True)
    repo(root, monkeypatch)
    (root / "data" / "seen.txt").write_text(SEEN_HEADER + "https://jobs.lever.co/vandelay/cccc-0001\n", encoding="utf-8")
    capsys.readouterr()

    assert main(["import-career-ops", str(source)]) == 0
    assert ("[SEEN] 1 posting only career-ops' own search filters had dropped was taken out of data/seen.txt: a scan checks "
            "it against yours.") in capsys.readouterr().out.splitlines()


def test_import_career_ops_from_a_folder_without_a_tracker_says_how_to_fix_it(tmp_path, monkeypatch, capsys):
    repo(tmp_path, monkeypatch)
    capsys.readouterr()

    assert main(["import-career-ops", str(tmp_path / "nowhere")]) == 1
    assert capsys.readouterr().out.startswith("[FAIL] There's no career-ops tracker in ")


def test_import_career_ops_prints_no_control_characters_from_the_tracker_and_says_how_to_fix_a_failed_write(
        tmp_path, monkeypatch, capsys):
    import jobfarming.jobs

    source = tmp_path / "career-ops"
    shutil.copytree(CAREER_OPS, source)
    tracker = source / "data" / "applications.md"
    tracker.write_text(tracker.read_text(encoding="utf-8") + "| 6 | 2026-11-06 | \x1b[2J | Wiper\x1b[31m | 1/5 | Applied |\n",
                       encoding="utf-8")
    (tmp_path / "repo").mkdir()
    repo(tmp_path / "repo", monkeypatch)
    capsys.readouterr()

    assert main(["import-career-ops", str(source)]) == 0
    out = capsys.readouterr().out
    assert "\x1b" not in out
    assert "[SKIP] Row 6, " in out

    def locked(src, dst):
        raise PermissionError(13, "Permission denied", str(dst))

    monkeypatch.setattr(jobfarming.jobs.os, "replace", locked)
    shutil.rmtree(tmp_path / "repo" / "data" / "jobs")
    assert main(["import-career-ops", str(source)]) == 1
    out = capsys.readouterr().out
    assert out.startswith("[FAIL] Can't read or write ")
    assert "a second import skips them" in out


def answers(*lines, question="Why this company?"):
    return json.dumps({"answers": [{"question": question, "answer": list(lines)}]})


def test_application_answers_may_cite_the_job_its_description_and_preferences_and_come_out_as_plain_text(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, skills=PYTHON, preferences=(
        "work_authorization: Authorized to work in Germany\nmin_salary: {amount: 60000, currency: EUR, period: year}\n"))
    folder = add_globex(root)
    (folder / "description.txt").write_text("Globex runs the Atlas payments platform.\n", encoding="utf-8")
    (folder / "answers.json").write_text(answers(
        {"text": "Atlas is the kind of product I want to work on at Globex.", "cites": ["job", "job-description"]},
        {"text": "I write Python.", "cites": ["python"]},
        {"text": "I'm authorized to work in Germany.", "cites": ["preferences"]},
        {"text": "I'm looking for €60,000 a year.", "cites": ["preferences"]},
    ), encoding="utf-8")
    capsys.readouterr()

    assert main(["trace", str(folder / "answers.json")]) == 0
    assert capsys.readouterr().out == "4 of 4 line(s) passed.\n"
    assert main(["render", str(folder / "answers.json")]) == 0
    assert capsys.readouterr().out == (
        f"Written to {folder / 'answers.txt'}\n"
        "  Why this company? (28 words, 143 characters)\n")
    assert (folder / "answers.txt").read_text(encoding="utf-8").startswith("Why this company?\n\nAtlas is the kind")
    assert load_job(folder)["outputs"] == ["answers"]


def test_application_answers_that_stop_passing_lose_their_text_and_done_mark(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, skills=PYTHON)
    folder = add_globex(root)
    (folder / "answers.json").write_text(answers({"text": "I write Python.", "cites": ["python"]}), encoding="utf-8")
    assert main(["render", str(folder / "answers.json")]) == 0

    (folder / "answers.json").write_text(answers({"text": "I write Rust.", "cites": ["python"]}), encoding="utf-8")
    capsys.readouterr()
    assert main(["render", str(folder / "answers.json")]) == 1

    assert "`Rust` is not in the cited entries" in capsys.readouterr().out
    assert not (folder / "answers.txt").exists()
    assert load_job(folder)["outputs"] == []


def test_application_answers_outside_a_jobs_folder_empty_or_mixed_up_with_another_document_say_what_to_fix(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, skills=PYTHON)
    folder = add_globex(root)
    (root / "data" / "master-cv").mkdir()
    good = answers({"text": "I write Python.", "cites": ["python"]})
    for path, text, says in [
        (root / "data" / "master-cv" / "answers.json", good, "belong in a job's folder"),
        (folder / "answers.json", '{"answers": []}', "has no answers"),
        (folder / "answers.json", '{"paragraphs": []}', "has no answers"),
        (folder / "cv.json", good, "`answers.json`"),
        (folder / "cover.json", good, "only `paragraphs`"),
    ]:
        path.write_text(text, encoding="utf-8")
        capsys.readouterr()
        assert main(["render", str(path)]) == 1, says
        out = capsys.readouterr().out
        assert out.startswith("[FAIL]") and says in out, out


def test_an_application_answer_is_never_backed_by_preferences_a_form_does_not_ask_about(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, skills=PYTHON, preferences=(
        "max_years_required: 8\ntarget_roles: [Staff Engineer]\ndeal_breakers: [On-site in Berlin]\nlocations: [Remote, Lisbon]\n"))
    folder = add_globex(root)
    (folder / "answers.json").write_text(answers(
        {"text": "I have 8 years of experience.", "cites": ["preferences"]},
        {"text": "I'm a Staff Engineer.", "cites": ["preferences"]},
        {"text": "I won't work in Berlin.", "cites": ["preferences"]},
        {"text": "I can work from Lisbon.", "cites": ["preferences"]},
    ), encoding="utf-8")
    capsys.readouterr()

    assert main(["trace", str(folder / "answers.json")]) == 1
    out = capsys.readouterr().out
    assert "1 of 4 line(s) passed." in out and "Lisbon" not in out


def test_answers_the_user_edited_are_kept_when_they_are_rendered_again_or_stop_passing(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, skills=PYTHON)
    folder = add_globex(root)
    text, source = folder / "answers.txt", folder / "answers.json"
    good, bad = (answers({"text": t, "cites": ["python"]}) for t in ("I write Python.", "I write Rust."))
    source.write_text(good, encoding="utf-8")
    text.write_text("Written by me before.\n", encoding="utf-8")
    assert main(["render", str(source)]) == 0
    assert (folder / "answers-edited.txt").read_text(encoding="utf-8") == "Written by me before.\n"

    text.write_text("Polished by me.\n", encoding="utf-8")
    source.write_text(bad, encoding="utf-8")
    capsys.readouterr()
    assert main(["render", str(source)]) == 1
    assert f"[NOTE] You had changed answers.txt: your version is kept in {folder / 'answers-edited-2.txt'}" in capsys.readouterr().out
    assert (folder / "answers-edited-2.txt").read_text(encoding="utf-8") == "Polished by me.\n"
    assert not text.exists()

    source.write_text(good, encoding="utf-8")
    assert main(["render", str(source)]) == 0
    assert main(["render", str(source)]) == 0  # not edited since: nothing to keep
    assert not (folder / "answers-edited-3.txt").exists()


def test_a_users_own_answers_file_outside_a_job_is_never_removed(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, skills=PYTHON)
    folder = root / "data" / "master-cv"
    folder.mkdir()
    (folder / "answers.txt").write_text("Mine.\n", encoding="utf-8")
    (folder / "answers.json").write_text(answers({"text": "I write Python.", "cites": ["python"]}), encoding="utf-8")

    assert main(["render", str(folder / "answers.json")]) == 1
    assert (folder / "answers.txt").read_text(encoding="utf-8") == "Mine.\n"


def cv_job(tmp_path, monkeypatch):
    """The Globex job with a CV ready to render; returns its folder."""
    folder = add_globex(repo(tmp_path, monkeypatch, skills=PYTHON, contact="name: Maya Lin\n"))
    (folder / "cv.json").write_text(json.dumps(GOOD_CV), encoding="utf-8")
    return folder


def test_a_cv_and_a_cover_letter_come_out_as_pdf_and_html(tmp_path, monkeypatch, capsys):
    folder = cv_job(tmp_path, monkeypatch)
    (folder / "cover.json").write_text(json.dumps({"paragraphs": [{"text": "I write Python.", "cites": ["python"]}]}), encoding="utf-8")
    capsys.readouterr()

    assert main(["render", str(folder / "cv.json")]) == 0
    assert capsys.readouterr().out == f"Written to {folder / 'cv.pdf'} and {folder / 'cv.html'}\n"
    assert main(["render", str(folder / "cover.json")]) == 0
    for name in ("cv", "cover"):  # the same page
        assert (folder / f"{name}.pdf").read_bytes() == b"%PDF-" + (folder / f"{name}.html").read_text(encoding="utf-8").encode("utf-8")


def test_without_chromium_the_html_is_written_the_old_pdf_is_removed_and_the_fix_is_shown(tmp_path, monkeypatch, capsys):
    from jobfarming.pdf import PdfError

    def missing(html):
        raise PdfError("Chromium isn't installed. Run `jobfarming setup` to download it.")

    folder = cv_job(tmp_path, monkeypatch)
    assert main(["render", str(folder / "cv.json")]) == 0
    assert (folder / "cv.pdf").exists()
    monkeypatch.setattr("jobfarming.pdf.print_pdf", missing)
    capsys.readouterr()

    assert main(["render", str(folder / "cv.json")]) == 1
    assert capsys.readouterr().out == (
        f"Written to {folder / 'cv.html'}\n"
        "[FAIL] No PDF was made. Chromium isn't installed. Run `jobfarming setup` to download it. Then render this again.\n")
    assert (folder / "cv.html").exists() and not (folder / "cv.pdf").exists()


def test_a_cv_that_stops_passing_loses_its_pdf_too(tmp_path, monkeypatch, capsys):
    folder = cv_job(tmp_path, monkeypatch)
    assert main(["render", str(folder / "cv.json")]) == 0
    bad = {"sections": [{"heading": "Skills", "items": [{"text": {"text": "Python and Rust", "cites": ["python"]}}]}]}
    (folder / "cv.json").write_text(json.dumps(bad), encoding="utf-8")

    assert main(["render", str(folder / "cv.json")]) == 1
    assert not (folder / "cv.pdf").exists() and not (folder / "cv.html").exists()


def test_a_cv_or_pdf_the_user_changed_is_kept_when_it_is_rendered_again(tmp_path, monkeypatch, capsys):
    folder = cv_job(tmp_path, monkeypatch)
    (folder / "cv.pdf").write_bytes(b"not made by jobfarming")
    assert main(["render", str(folder / "cv.json")]) == 0
    assert (folder / "cv-edited.pdf").read_bytes() == b"not made by jobfarming"

    (folder / "cv.html").write_text("a sentence of my own", encoding="utf-8")
    capsys.readouterr()
    assert main(["render", str(folder / "cv.json")]) == 0
    assert f"[NOTE] You had changed cv.html: your version is kept in {folder / 'cv-edited.html'}" in capsys.readouterr().out
    assert (folder / "cv-edited.html").read_text(encoding="utf-8") == "a sentence of my own"

    assert main(["render", str(folder / "cv.json")]) == 0  # not changed since: nothing to keep
    assert sorted(f.name for f in folder.glob("cv*")) == ["cv-edited.html", "cv-edited.pdf", "cv.html", "cv.json", "cv.pdf", "cv.txt"]


def locked(file):
    """Put something that can't be read or removed as a file in its place, as when another program has it open."""
    file.unlink()
    (file / "open").mkdir(parents=True)


def test_a_pdf_open_in_a_reader_is_the_file_the_user_is_told_to_close(tmp_path, monkeypatch, capsys):
    folder = cv_job(tmp_path, monkeypatch)
    assert main(["render", str(folder / "cv.json")]) == 0
    locked(folder / "cv.pdf")
    capsys.readouterr()

    assert main(["render", str(folder / "cv.json")]) == 1
    out = capsys.readouterr().out
    assert f"[FAIL] Can't write {folder / 'cv.pdf'} (" in out and "cv.html" not in out


def test_an_html_file_that_cant_be_removed_doesnt_save_the_old_pdf(tmp_path, monkeypatch, capsys):
    folder = cv_job(tmp_path, monkeypatch)
    assert main(["render", str(folder / "cv.json")]) == 0
    locked(folder / "cv.html")
    bad = {"sections": [{"heading": "Skills", "items": [{"text": {"text": "Python and Rust", "cites": ["python"]}}]}]}
    (folder / "cv.json").write_text(json.dumps(bad), encoding="utf-8")
    capsys.readouterr()

    assert main(["render", str(folder / "cv.json")]) == 1
    assert f"[FAIL] Can't remove {folder / 'cv.html'} (" in capsys.readouterr().out
    assert not (folder / "cv.pdf").exists()


def test_setup_downloads_chromium_and_without_it_ends_with_the_fix_and_the_data_area_ready(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("JOBFARMING_HOME", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    downloads = []
    monkeypatch.setattr("jobfarming.pdf.install_chromium", lambda: downloads.append(1) or False)
    monkeypatch.setattr("jobfarming.pdf.chromium_problem", lambda: "Chromium isn't installed. Run `jobfarming setup` to download it.")

    assert main(["setup"]) == 1
    out = capsys.readouterr().out
    assert downloads == [1]
    assert (tmp_path / "data" / "jobs").is_dir()
    assert "[NOTE] Chromium could not be downloaded. Check your internet connection, then run `jobfarming setup` again." in out
    assert "[FAIL] Chromium (prints PDFs): Chromium isn't installed." in out


GOOD_PREP = {
    "guidelines": ["Think out loud."],
    "prepare": ["Set up an editor you know."],
    "revise": [{"evidence": {"text": "Python", "cites": ["python"]}, "expect": "Where you used it."}],
    "learn": [],
    "questions": [{"question": "What is a generator?", "good_answer": ["Values made one at a time."]}],
}


def write_prep(folder, document=GOOD_PREP):
    (folder / "prep.json").write_text(document if isinstance(document, str) else json.dumps(document), encoding="utf-8")


def test_prep_writes_the_page_and_notes_it_in_the_job(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, skills=PYTHON)
    folder = add_globex(root, GOOD_REPORT)
    write_prep(folder)
    capsys.readouterr()

    assert main(["prep", "globex-backend-engineer"]) == 0
    assert capsys.readouterr().out == f"Written to {folder / 'prep.html'}\n"
    page = (folder / "prep.html").read_text(encoding="utf-8")
    assert "Backend Engineer at Globex" in page and "What is a generator?" in page
    assert load_job(folder)["outputs"] == ["prep"]


def test_prep_that_fails_the_check_removes_the_old_page_but_keeps_one_the_user_changed(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, skills=PYTHON)
    folder = add_globex(root, GOOD_REPORT)
    write_prep(folder)
    assert main(["prep", str(folder)]) == 0
    write_prep(folder, {**GOOD_PREP, "learn": [{"gap": "Kafka", "advice": "Read about it."}]})
    capsys.readouterr()

    assert main(["prep", str(folder)]) == 1
    out = capsys.readouterr().out
    assert "learn[0].gap" in out and "[FAIL] Not rendered" in out
    assert not (folder / "prep.html").exists() and load_job(folder)["outputs"] == []

    write_prep(folder)
    assert main(["prep", str(folder)]) == 0
    (folder / "prep.html").write_text("my notes", encoding="utf-8")
    assert main(["prep", str(folder)]) == 0
    assert (folder / "prep-edited.html").read_text(encoding="utf-8") == "my notes"


@pytest.mark.parametrize("fit, prep, says", [
    (None, GOOD_PREP, "has no fit report yet"),
    ("{not json", GOOD_PREP, "jobfarming fit globex-backend-engineer"),
    ({**GOOD_REPORT, "requirements": [{"requirement": "Python", "evidence": {"text": "Python and Kafka", "cites": ["python"]}}]}, GOOD_PREP,
     "jobfarming fit globex-backend-engineer"),
    (GOOD_REPORT, None, "prep.json doesn't exist"),
    (GOOD_REPORT, "{not json", "as JSON"),
    (GOOD_REPORT, "[]", "one JSON object"),
])
def test_prep_says_what_is_missing_or_broken_and_writes_nothing(tmp_path, monkeypatch, capsys, fit, prep, says):
    root = repo(tmp_path, monkeypatch, skills=PYTHON)
    folder = add_globex(root)
    if fit is not None:
        (folder / "fit.json").write_text(fit if isinstance(fit, str) else json.dumps(fit), encoding="utf-8")
    if prep is not None:
        write_prep(folder, prep)
    capsys.readouterr()

    assert main(["prep", "globex-backend-engineer"]) == 1
    out = capsys.readouterr().out
    assert out.startswith("[FAIL]") and says in out, out
    assert not (folder / "prep.html").exists()


@pytest.mark.parametrize("name", ["fit", "prep"])
def test_trace_and_render_name_the_command_that_checks_a_fit_report_or_a_prep_document(tmp_path, monkeypatch, capsys, name):
    root = repo(tmp_path, monkeypatch, skills=PYTHON)
    folder = add_globex(root, GOOD_REPORT)
    write_prep(folder)
    capsys.readouterr()

    for command in ("trace", "render"):
        assert main([command, str(folder / f"{name}.json")]) == 1
        assert f"jobfarming {name} globex-backend-engineer" in capsys.readouterr().out


BLOCKED = "blocked_companies:\n  - {name: Globex, reason: Not for me}\n"


def test_prep_accepts_a_fit_report_that_fit_accepts_and_still_does_when_the_filter_is_gone(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, skills=PYTHON, preferences=BLOCKED)
    folder = add_globex(root, {**GOOD_REPORT, "verdict": "Skip", "deal_breakers": [{"preference": "blocked_companies", "job_says": "Globex"}]})
    (folder / "description.txt").write_text("Backend Engineer. Python.\n", encoding="utf-8")  # never names the company
    write_prep(folder)

    assert main(["fit", str(folder)]) == 0
    assert main(["prep", str(folder)]) == 0

    (root / "data" / "profile" / "preferences.yaml").write_text("locations: [Remote]\n", encoding="utf-8")
    assert main(["prep", str(folder)]) == 0


def test_prep_warns_when_a_search_filter_set_since_the_fit_report_rules_the_job_out_and_still_writes_the_page(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, skills=PYTHON)
    folder = add_globex(root, GOOD_REPORT)
    write_prep(folder)
    (root / "data" / "profile" / "preferences.yaml").write_text(BLOCKED + "title_keywords: [product]\n", encoding="utf-8")
    capsys.readouterr()

    assert main(["prep", str(folder)]) == 0
    assert capsys.readouterr().out == (
        "[WARN] Your search filters now rule this job out, and its fit report doesn't say so: You blocked Globex: Not for me.\n"
        f"Written to {folder / 'prep.html'}\n")

    known = {**GOOD_REPORT, "verdict": "Skip", "deal_breakers": [{"preference": "blocked_companies", "job_says": "Globex"}]}
    (folder / "fit.json").write_text(json.dumps(known), encoding="utf-8")
    assert main(["prep", str(folder)]) == 0
    assert "[WARN]" not in capsys.readouterr().out  # the user saw it in the fit report


@pytest.mark.parametrize("broken", ["fit.json", "prep.json", "profile"])
def test_prep_that_refuses_removes_a_page_that_may_be_out_of_date(tmp_path, monkeypatch, capsys, broken):
    root = repo(tmp_path, monkeypatch, skills=PYTHON)
    folder = add_globex(root, GOOD_REPORT)
    write_prep(folder)
    assert main(["prep", str(folder)]) == 0

    if broken == "profile":
        (root / "data" / "profile" / "skills.yaml").write_text("- {id: go, name: Go}\n", encoding="utf-8")
    else:
        (folder / broken).unlink()

    assert main(["prep", str(folder)]) == 1
    assert not (folder / "prep.html").exists()
    assert load_job(folder)["outputs"] == []


def test_prep_says_how_to_bring_back_a_missing_job_description(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, skills=PYTHON)
    folder = add_globex(root, GOOD_REPORT)
    (folder / "description.txt").unlink()
    capsys.readouterr()

    assert main(["prep", str(folder)]) == 1
    assert capsys.readouterr().out == (f"[FAIL] {folder / 'description.txt'} doesn't exist. Save the job's description there again as text, "
                                       "then run this again.\n")


def test_prep_reads_files_saved_with_a_bom(tmp_path, monkeypatch, capsys):
    folder = add_globex(repo(tmp_path, monkeypatch, skills=PYTHON), GOOD_REPORT)
    write_prep(folder)
    for name in ("fit.json", "prep.json"):
        (folder / name).write_bytes(b"\xef\xbb\xbf" + (folder / name).read_bytes())

    assert main(["prep", str(folder)]) == 0


def test_prep_with_an_unknown_job_or_an_invalid_profile_says_so(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, skills=PYTHON)
    folder = add_globex(root, GOOD_REPORT)
    write_prep(folder)
    capsys.readouterr()

    assert main(["prep", "nobody"]) == 1
    assert capsys.readouterr().out.startswith("[FAIL]")

    (root / "data" / "profile" / "skills.yaml").write_text("- {id: python}\n", encoding="utf-8")
    assert main(["prep", str(folder)]) == 1
    assert "[FAIL]" in capsys.readouterr().out


def test_an_answer_that_mixes_the_profile_with_the_job_or_the_preferences_fails(tmp_path, monkeypatch, capsys):
    folder = add_globex(repo(tmp_path, monkeypatch, skills=PYTHON, preferences="work_authorization: Authorized to work in Germany\n"))
    (folder / "description.txt").write_text("Globex runs Kubernetes.\n", encoding="utf-8")
    (folder / "answers.json").write_text(answers({"text": "I run Python on Kubernetes.", "cites": ["python", "job-description"]},
                                                 {"text": "I write Python in Germany.", "cites": ["python", "preferences"]}), encoding="utf-8")
    capsys.readouterr()

    assert main(["trace", str(folder / "answers.json")]) == 1
    out = capsys.readouterr().out
    assert "cites `job-description` together with `python`" in out and "cites `preferences` together with `python`" in out


def test_a_cover_letter_can_not_cite_the_job_description(tmp_path, monkeypatch, capsys):
    folder = add_globex(repo(tmp_path, monkeypatch, skills=PYTHON))
    (folder / "cover.json").write_text(json.dumps({"paragraphs": [{"text": "I run Kubernetes.", "cites": ["job-description"]}]}), encoding="utf-8")
    capsys.readouterr()

    assert main(["trace", str(folder / "cover.json")]) == 1
    assert "only an application answer may cite `job-description`" in capsys.readouterr().out


def test_an_answer_may_use_the_first_word_of_a_description_saved_with_a_bom(tmp_path, monkeypatch, capsys):
    folder = add_globex(repo(tmp_path, monkeypatch, skills=PYTHON))
    (folder / "description.txt").write_text("Atlas is a payments platform.\n", encoding="utf-8-sig")
    (folder / "answers.json").write_text(answers({"text": "I like what Atlas does.", "cites": ["job-description"]}), encoding="utf-8")

    assert main(["trace", str(folder / "answers.json")]) == 0


ACME = "- id: acme\n  organization: Acme\n  start: 2022-01\n  end: present\n  titles: [Analyst]\n  bullets:\n    - {id: acme-first, text: Cut costs 10%}\n"


def log(root, entry, encoding="utf-8"):
    file = root / "data" / "profile" / "_log.json"
    file.write_text(entry if isinstance(entry, str) else json.dumps(entry), encoding=encoding)
    return main(["log", "data/profile/_log.json"])


def test_log_adds_a_bullet_to_a_role_and_shows_what_was_saved(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, experience=ACME)
    capsys.readouterr()

    assert log(root, {"under": "acme", "entry": {"id": "acme-signup", "text": "Cut signup time 40%"}}, encoding="utf-8-sig") == 0
    assert capsys.readouterr().out == "[OK] Saved in experience.yaml, under `acme`:\n- id: acme-signup\n  text: Cut signup time 40%\n"
    assert load_profile(root).get("acme-signup").text == "Cut signup time 40%"


def test_log_adds_a_story_to_its_section(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, experience=ACME)
    story = {"id": "outage", "kind": "key-decision", "role": "acme", "title": "Rolling back", "situation": "Errors rose.",
             "action": "Rolled back first.", "result": "Service was back in 5 minutes."}
    capsys.readouterr()

    assert log(root, {"section": "stories", "entry": story}) == 0
    assert capsys.readouterr().out.startswith("[OK] Saved in stories.yaml:\n- id: outage\n")
    assert load_profile(root).get("outage").model_dump() == story


@pytest.mark.parametrize("entry, says", [
    ({"under": "acme", "entry": {"id": "acme-first", "text": "Again"}}, "already used"),
    ({"under": "nobody", "entry": {"id": "x", "text": "Y"}}, "Use one of: acme"),
    ({"section": "contact", "entry": {"id": "x"}}, "Use one of: summary, experience"),
    ({"section": "stories", "entry": {"id": "x", "title": "Y"}}, "`situation`: this field is required"),
    ({"section": "stories", "under": "acme", "entry": {"id": "x"}}, '"under"'),
    ({"under": ["acme"], "entry": {"id": "x"}}, '"under"'),
    ({"under": "acme", "entry": "Cut costs"}, '"under"'),
    ({"under": "acme", "entry": {}}, "required"),
    ("{not json", '"under"'),
])
def test_log_refuses_what_would_break_the_profile_and_changes_nothing(tmp_path, monkeypatch, capsys, entry, says):
    root = repo(tmp_path, monkeypatch, experience=ACME)
    capsys.readouterr()

    assert log(root, entry) == 1
    out = capsys.readouterr().out
    assert out.startswith("[FAIL]") and says in out, out
    assert (root / "data" / "profile" / "experience.yaml").read_text(encoding="utf-8") == ACME
    assert not (root / "data" / "profile" / "stories.yaml").exists()


def test_log_saves_while_another_file_is_broken_and_says_so(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, experience=ACME, languages="- id: english\n")
    capsys.readouterr()

    assert log(root, {"under": "acme", "entry": {"id": "acme-signup", "text": "Cut signup time 40%"}}) == 0
    assert ("[NOTE] The profile has 2 problem(s). Run `jobfarming validate` to see them. They were there before this entry.\n"
            in capsys.readouterr().out)


def test_log_with_no_file_says_so(tmp_path, monkeypatch, capsys):
    repo(tmp_path, monkeypatch, experience=ACME)
    capsys.readouterr()

    assert main(["log", "nothing.json"]) == 1
    assert capsys.readouterr().out.startswith("[FAIL] Can't read nothing.json")


def test_thin_lists_each_thin_entry_and_says_when_there_are_none(tmp_path, monkeypatch, capsys):
    full = ("target_roles: [Analyst]\nlocations: [Remote]\nmin_salary: {amount: 1, currency: USD, period: year}\nwork_authorization: Any\n"
            "max_years_required: 3\nblocked_title_words: [Senior]\nremote_regions: [Worldwide]\nblocked_locations: [US]\n"
            "blocked_location_phrases: [US only]\nmax_posting_age_days: 45\n")
    story = "- {id: s, kind: story, title: T, situation: S, action: A, result: Saved 3 days}\n"
    root = repo(tmp_path, monkeypatch, experience=ACME, skills="- {id: excel, name: Excel}\n- {id: sql, name: SQL}\n", stories=story)
    capsys.readouterr()

    assert main(["thin"]) == 0
    assert capsys.readouterr().out == (
        "[THIN] skills.yaml: No proof. Which role, bullet or project shows each one? (excel, sql)\n"
        "[THIN] preferences.yaml: Not set: target_roles, locations, min_salary, work_authorization. Jobs can't be judged against them.\n"
        "[THIN] preferences.yaml: Search filters not set: max_years_required, blocked_title_words, blocked_locations, "
        "blocked_location_phrases, max_posting_age_days. A scan lets through every posting they would rule out.\n"
        "3 thing(s) worth adding. None of them is an error.\n")

    write = root / "data" / "profile"
    (write / "skills.yaml").write_text("- {id: sql, name: SQL, proof: [acme]}\n", encoding="utf-8")
    (write / "preferences.yaml").write_text(full, encoding="utf-8")
    assert main(["thin"]) == 0
    assert capsys.readouterr().out == "[OK] No thin entries.\n"


def test_thin_with_no_profile_or_a_broken_one_says_what_to_do(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch)
    capsys.readouterr()

    assert main(["thin"]) == 0
    assert "/jobfarming import" in capsys.readouterr().out

    (root / "data" / "profile" / "skills.yaml").write_text("- {id: sql}\n", encoding="utf-8")
    assert main(["thin"]) == 1
    assert "jobfarming validate" in capsys.readouterr().out


GOOD_MOCK = {"questions": [{"question": "What is a generator?", "answer": "It yields values.", "went_well": ["Right."], "to_fix": [],
                            "better_answer": [{"text": "I cut costs 10% at Acme.", "cites": ["acme", "acme-first"]}]}]}


def mock_session(folder, document=GOOD_MOCK, name="mock-2026-12-19.json"):
    file = folder / name
    file.write_text(document if isinstance(document, str) else json.dumps(document), encoding="utf-8")
    return file


def test_mock_writes_the_summary_next_to_its_session_and_keeps_earlier_ones(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, experience=ACME)
    folder = add_globex(root)
    first, second = mock_session(folder), mock_session(folder, name="mock-2026-12-19-2.json")
    capsys.readouterr()

    assert main(["mock", str(first)]) == 0
    assert capsys.readouterr().out == f"Written to {folder / 'mock-2026-12-19.html'}\n"
    assert main(["mock", "data/jobs/globex-backend-engineer/mock-2026-12-19-2.json"]) == 0
    assert "Backend Engineer at Globex" in (folder / "mock-2026-12-19.html").read_text(encoding="utf-8")
    assert second.with_suffix(".html").exists()
    assert load_job(folder)["outputs"] == ["mock"]


def test_mock_with_an_invented_fact_is_not_written_and_an_old_page_goes(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, experience=ACME)
    folder = add_globex(root)
    file = mock_session(folder)
    assert main(["mock", str(file)]) == 0
    mock_session(folder, json.loads(json.dumps(GOOD_MOCK).replace("10%", "90%")))
    capsys.readouterr()

    assert main(["mock", str(file)]) == 1
    out = capsys.readouterr().out
    assert "questions[0].better_answer[0]" in out and "`90%`" in out and "[FAIL] Not rendered" in out
    assert not file.with_suffix(".html").exists() and load_job(folder)["outputs"] == []


@pytest.mark.parametrize("name, document, says", [
    ("mock-2026-12-19.json", "{not json", "as JSON"),
    ("mock-2026-12-19.json", None, "doesn't exist"),
    ("mock.json", GOOD_MOCK, "mock-YYYY-MM-DD.json"),
    ("cv.json", GOOD_MOCK, "mock-YYYY-MM-DD.json"),
    ("mock-2026-99-99.json", GOOD_MOCK, "isn't a real date"),
])
def test_mock_says_what_is_wrong_with_the_file(tmp_path, monkeypatch, capsys, name, document, says):
    root = repo(tmp_path, monkeypatch, experience=ACME)
    folder = add_globex(root)
    if document is not None:
        mock_session(folder, document, name)
    capsys.readouterr()

    assert main(["mock", str(folder / name)]) == 1
    out = capsys.readouterr().out
    assert out.startswith("[FAIL]") and says in out, out


def test_mock_outside_a_job_or_with_an_invalid_profile_says_so(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, experience=ACME)
    folder = add_globex(root)
    capsys.readouterr()

    assert main(["mock", str(mock_session(root))]) == 1
    assert "no saved job" in capsys.readouterr().out

    (root / "data" / "profile" / "skills.yaml").write_text("- {id: sql}\n", encoding="utf-8")
    assert main(["mock", str(mock_session(folder))]) == 1
    assert "jobfarming validate" in capsys.readouterr().out


def test_trace_and_render_name_the_command_that_checks_a_mock_summary(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, experience=ACME)
    file = mock_session(add_globex(root))
    capsys.readouterr()

    for command in ("trace", "render"):
        assert main([command, str(file)]) == 1
        assert "jobfarming mock data/jobs/globex-backend-engineer/mock-2026-12-19.json" in capsys.readouterr().out


def test_fit_keeps_a_report_the_user_changed(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, skills=PYTHON)
    folder = add_globex(root, GOOD_REPORT)
    assert main(["fit", str(folder)]) == 0
    (folder / "fit.html").write_text("my notes", encoding="utf-8")

    assert main(["fit", str(folder)]) == 0
    assert (folder / "fit-edited.html").read_text(encoding="utf-8") == "my notes"

    (folder / "fit.html").write_text("more notes", encoding="utf-8")
    (folder / "fit.json").write_text("{}", encoding="utf-8")
    assert main(["fit", str(folder)]) == 1
    assert (folder / "fit-edited-2.html").read_text(encoding="utf-8") == "more notes"
    assert not (folder / "fit.html").exists()


def test_an_edited_mock_summary_left_behind_does_not_count_as_done(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, experience=ACME)
    folder = add_globex(root)
    file = mock_session(folder)
    assert main(["mock", str(file)]) == 0
    file.with_suffix(".html").write_text("my notes", encoding="utf-8")
    file.write_text("{", encoding="utf-8")

    assert main(["mock", str(file)]) == 1
    assert (folder / "mock-2026-12-19-edited.html").exists()
    assert load_job(folder)["outputs"] == []


def test_validate_names_a_date_that_does_not_exist_and_doctor_sends_the_user_there(tmp_path, monkeypatch, capsys):
    repo(tmp_path, monkeypatch, experience=ACME.replace("2022-01", "2024-02-30"))
    capsys.readouterr()

    assert main(["validate"]) == 1
    out = capsys.readouterr().out
    assert "experience.yaml" in out and "date that doesn't exist" in out, out
    assert main(["doctor"]) == 1
    assert "jobfarming validate" in capsys.readouterr().out


def test_a_very_long_role_still_gets_a_folder(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch)
    (root / "pasted.txt").write_text("A job.\n", encoding="utf-8")
    role = " ".join(["Engineer"] * 60)

    assert main(["add-job", "--company", "Globex", "--role", role, "--description-file", "pasted.txt"]) == 0
    folder, = (p for p in (root / "data" / "jobs").iterdir() if p.is_dir())
    assert folder.name.startswith("globex-engineer") and len(folder.name) <= 100 and load_job(folder)["role"] == role


def test_a_failed_second_session_keeps_the_first_ones_mark(tmp_path, monkeypatch, capsys):
    folder = add_globex(repo(tmp_path, monkeypatch, experience=ACME))
    assert main(["mock", str(mock_session(folder))]) == 0

    assert main(["mock", str(mock_session(folder, "{broken", "mock-2026-12-19-2.json"))]) == 1
    assert load_job(folder)["outputs"] == ["mock"]


def test_the_page_of_a_second_session_shows_only_the_day(tmp_path, monkeypatch, capsys):
    folder = add_globex(repo(tmp_path, monkeypatch, experience=ACME))
    file = mock_session(folder, name="mock-2026-12-19-2.json")

    assert main(["mock", str(file)]) == 0
    assert "technical stage, 2026-12-19<" in file.with_suffix(".html").read_text(encoding="utf-8")


def lock_files(monkeypatch):
    def locked(src, dst):
        raise PermissionError(13, "Permission denied", str(dst))

    monkeypatch.setattr("os.replace", locked)


def test_log_and_mock_say_so_when_a_file_is_open_in_another_program(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, experience=ACME)
    file = mock_session(add_globex(root))
    lock_files(monkeypatch)
    capsys.readouterr()

    assert log(root, {"under": "acme", "entry": {"id": "acme-x", "text": "Cut 5%"}}) == 1
    assert "[FAIL] Can't write" in capsys.readouterr().out
    assert (root / "data" / "profile" / "experience.yaml").read_text(encoding="utf-8") == ACME

    assert main(["mock", str(file)]) == 1
    assert "[FAIL] Can't write" in capsys.readouterr().out


def test_prep_warns_about_a_filter_that_only_the_description_fails(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, skills=PYTHON)
    folder = add_globex(root, GOOD_REPORT)
    write_prep(folder)
    (folder / "description.txt").write_text("Python. 8+ years of experience required.\n", encoding="utf-8")
    (root / "data" / "profile" / "preferences.yaml").write_text("max_years_required: 3\n", encoding="utf-8")
    capsys.readouterr()

    assert main(["prep", str(folder)]) == 0
    assert "[WARN] Your search filters now rule this job out" in capsys.readouterr().out


@pytest.mark.parametrize("command, name", [("mock", "mock-2026-12-19.json"), ("prep", "prep.json"), ("fit", "fit.json"),
                                           ("render", "cover.json"), ("trace", "cover.json")])
def test_half_an_emoji_in_a_document_is_reported_not_a_crash(tmp_path, monkeypatch, capsys, command, name):
    root = repo(tmp_path, monkeypatch, skills=PYTHON, experience=ACME)
    folder = add_globex(root, GOOD_REPORT)
    half = "\ud83d"  # what is left when an emoji is cut in two; it can't be written to a file
    documents = {
        "mock-2026-12-19.json": {"questions": [{**GOOD_MOCK["questions"][0], "answer": half}]},
        "prep.json": {**GOOD_PREP, "guidelines": [half]},
        "fit.json": {**GOOD_REPORT, "requirements": [{"requirement": half, "gap": True}]},
        "cover.json": {"paragraphs": [{"text": f"Hello {half}", "cites": []}]},
    }
    (folder / name).write_text(json.dumps(documents[name]), encoding="utf-8")
    capsys.readouterr()

    assert main([command, str(folder if command in ("prep", "fit") else folder / name)]) == 1
    out = capsys.readouterr().out
    assert "[FAIL]" in out and "JSON" in out, out


def test_importing_again_counts_the_companies_already_tracked_instead_of_listing_each(tmp_path, monkeypatch, capsys):
    from test_career_ops import fake_boards, with_search

    source = tmp_path / "career-ops"
    shutil.copytree(CAREER_OPS, source)
    with_search(source)
    (tmp_path / "repo").mkdir()
    repo(tmp_path / "repo", monkeypatch)
    fake_boards(monkeypatch)
    assert main(["import-career-ops", str(source)]) == 0
    capsys.readouterr()

    assert main(["import-career-ops", str(source)]) == 0
    out = capsys.readouterr().out.splitlines()
    assert "[NOTE] 2 companies career-ops scans were already tracked." in out
    assert not any(line.startswith(("[LEFT] Acme:", "[LEFT] Globex:", "[TRACK] Now tracking")) for line in out)
    assert "[LEFT] Acme again: already tracked as Acme" in out  # another name for the same board, so still said


def test_import_career_ops_says_which_companies_and_waiting_postings_it_brought_over_and_which_it_left(tmp_path, monkeypatch, capsys):
    from test_career_ops import fake_boards, with_search

    source = tmp_path / "career-ops"
    shutil.copytree(CAREER_OPS, source)
    with_search(source)
    (tmp_path / "repo").mkdir()
    repo(tmp_path / "repo", monkeypatch)
    fake_boards(monkeypatch)
    capsys.readouterr()

    assert main(["import-career-ops", str(source)]) == 0
    out = capsys.readouterr().out.splitlines()
    assert out[:2] == ["Reading the Acme board...", "Reading the Globex board..."]  # before tracking them, as add-company does
    assert "[TRACK] Now tracking 2 companies career-ops scans: Acme, Globex. `jobfarming scan` reads their boards." in out
    assert "[LEFT] Acme again: the same board as Acme" in out
    assert ("[LEFT] 1 company career-ops scans has its jobs on a site jobfarming can't read yet, so it isn't tracked: "
            "Initech (careers.initech.example). Paste a posting from there to add it.") in out
    assert "[NOTE] 1 company turned off in career-ops was left out." in out
    assert not any("already tracked" in line for line in out)
    assert ("[PIPELINE] 2 postings waiting in career-ops' inbox were added to data/pipeline.yaml; 2 passed your search filters. "
            "`/jobfarming scan` shows them.") in out
    at = out.index("[NOTE] career-ops' search filters weren't copied, since they're your settings. Set the ones you want in "
                   "data/profile/preferences.yaml, in the preference after each:")
    assert out[at + 1:at + 4] == ["[NOTE]   title keywords (title_keywords): Product Manager, AI",
                                  "[NOTE]   titles to leave out (blocked_title_words): Clinical",
                                  "[NOTE]   years of experience (max_years_required): your years (not found in config/profile.yml), "
                                  "plus 0 to stretch"]
    assert out[-1] == "Imported 5 applications from career-ops."


def test_log_adds_a_writing_rule_to_preferences_and_shows_it(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, experience=ACME)
    capsys.readouterr()

    assert log(root, {"writing_rule": "Never call me a founder"}) == 0
    assert capsys.readouterr().out == ("[OK] Saved in preferences.yaml, under `writing_rules`: Never call me a founder\n"
                                       "Every CV, cover letter and application answer from now on follows it.\n")
    assert load_profile(root).preferences.writing_rules == ["Never call me a founder"]


@pytest.mark.parametrize("logged", [{"writing_rule": ""}, {"writing_rule": ["two", "rules"]},
                                    {"writing_rule": "x", "under": "acme", "entry": {"id": "x", "text": "y"}}])
def test_log_refuses_a_writing_rule_that_isnt_one_line_of_text(tmp_path, monkeypatch, capsys, logged):
    root = repo(tmp_path, monkeypatch, experience=ACME)
    capsys.readouterr()

    assert log(root, logged) == 1
    assert capsys.readouterr().out.startswith("[FAIL]")
    assert not (root / "data" / "profile" / "preferences.yaml").exists()


def test_log_adds_a_word_never_to_use_to_preferences_and_shows_it(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, experience=ACME)
    capsys.readouterr()

    assert log(root, {"never_use": "Co-Founder"}) == 0
    assert capsys.readouterr().out == ("[OK] Saved in preferences.yaml, under `never_use`: Co-Founder\n"
                                       "No CV, cover letter or application answer may use it from now on: the trace check fails any line that does.\n")
    assert load_profile(root).preferences.never_use == ["Co-Founder"]


@pytest.mark.parametrize("logged", [{"never_use": "--"}, {"never_use": ["Co-Founder"]}, {"never_use": "x", "writing_rule": "y"}])
def test_log_refuses_a_word_never_to_use_that_isnt_one_word_or_phrase(tmp_path, monkeypatch, capsys, logged):
    root = repo(tmp_path, monkeypatch, experience=ACME)
    capsys.readouterr()

    assert log(root, logged) == 1
    assert capsys.readouterr().out.startswith("[FAIL]")
    assert not (root / "data" / "profile" / "preferences.yaml").exists()


def test_log_says_a_writing_rule_already_saved_is_there_and_adds_nothing(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, experience=ACME)
    assert log(root, {"writing_rule": "Never call me a founder"}) == 0
    before = (root / "data" / "profile" / "preferences.yaml").read_bytes()
    capsys.readouterr()

    assert log(root, {"writing_rule": "never call me a Founder "}) == 0
    assert capsys.readouterr().out == "[OK] `Never call me a founder` is already in preferences.yaml, under `writing_rules`. Nothing was added.\n"
    assert (root / "data" / "profile" / "preferences.yaml").read_bytes() == before


def test_import_career_ops_says_which_files_it_kept_in_job_folders_and_which_it_left_where_they_are(tmp_path, monkeypatch, capsys):
    from test_career_ops import sent

    source = tmp_path / "career-ops"
    shutil.copytree(CAREER_OPS, source)
    sent(source, "Acme", {"cv.pdf": b"cv"})
    sent(source, "Wayne", {"cv.pdf": b"cv"})
    (tmp_path / "repo").mkdir()
    repo(tmp_path / "repo", monkeypatch)
    capsys.readouterr()

    assert main(["import-career-ops", str(source)]) == 0
    out = capsys.readouterr().out.splitlines()
    assert ("[KEPT] 4 files from career-ops copied into job folders: acme-backend-engineer (career-ops-report.md, sent/cv.pdf), "
            "globex-data-engineer (career-ops-report.md), initech-platform-engineer (career-ops-report.md).") in out
    assert (f"[LEFT] {source / 'output' / 'applied' / 'Wayne'}: no saved job is for that company. Copy it into the job's "
            "folder by hand, or keep it somewhere else before career-ops is removed.") in out


def test_add_feed_tracks_a_job_feed_and_scan_says_which_postings_came_from_one(tmp_path, monkeypatch, capsys):
    repo(tmp_path, monkeypatch)
    monkeypatch.setattr("jobfarming.search.fetch._urlopen",
                        lambda url, *a, **k: (200, (Path(__file__).parent / "fixtures" / "feeds" / "remotive.json").read_bytes()))
    monkeypatch.setattr("jobfarming.search.scan.time.sleep", lambda s: None)
    capsys.readouterr()

    assert main(["add-feed", "Remotive"]) == 0
    assert capsys.readouterr().out == ("[OK] Reading Remotive (https://remotive.com) in each scan. Its postings say where they "
                                       "came from: a feed's location is often broader than the employer's.\n")
    assert main(["add-feed", "remotive"]) == 0
    assert capsys.readouterr().out == "[OK] Remotive is already read in each scan; nothing was changed.\n"
    assert main(["add-feed", "LinkedIn"]) == 1
    assert "isn't a job feed jobfarming reads" in capsys.readouterr().out

    assert main(["scan"]) == 0
    out = capsys.readouterr().out.splitlines()
    assert "Reading Remotive..." in out
    assert ("[NEW] Globex: Backend Engineer (Worldwide, says Remotive) "
            "https://remotive.com/remote-jobs/software-development/backend-engineer-101") in out


def test_import_career_ops_says_which_job_feeds_it_brought_over(tmp_path, monkeypatch, capsys):
    from test_career_ops import PORTALS, fake_boards, with_search

    fake_boards(monkeypatch)

    source = tmp_path / "career-ops"
    shutil.copytree(CAREER_OPS, source)
    with_search(source, portals=PORTALS + "job_boards:\n  - {name: Remotive, provider: remotive, enabled: true}\n"
                                          "  - {name: NoDesk, provider: nodesk, enabled: true}\n")
    (tmp_path / "repo").mkdir()
    repo(tmp_path / "repo", monkeypatch)
    capsys.readouterr()

    assert main(["import-career-ops", str(source)]) == 0
    out = capsys.readouterr().out.splitlines()
    assert "[TRACK] Now reading 1 job feed career-ops reads: Remotive. `jobfarming scan` reads it after the boards." in out
    assert "[LEFT] 1 job feed career-ops reads is one jobfarming can't read yet: NoDesk." in out


def test_scan_marks_a_feed_posting_without_a_location_as_from_the_feed(tmp_path, monkeypatch, capsys):
    import json as _json
    repo(tmp_path, monkeypatch)
    data = _json.loads((Path(__file__).parent / "fixtures" / "feeds" / "remotive.json").read_text(encoding="utf-8"))
    data["jobs"] = data["jobs"][:1]
    data["jobs"][0]["candidate_required_location"] = ""
    monkeypatch.setattr("jobfarming.search.fetch._urlopen", lambda url, *a, **k: (200, _json.dumps(data).encode()))
    monkeypatch.setattr("jobfarming.search.scan.time.sleep", lambda s: None)
    assert main(["add-feed", "remotive"]) == 0
    capsys.readouterr()

    assert main(["scan"]) == 0
    assert ("[NEW] Globex: Backend Engineer (says Remotive) "
            "https://remotive.com/remote-jobs/software-development/backend-engineer-101") in capsys.readouterr().out.splitlines()


def test_scan_with_one_failing_feed_and_one_with_nothing_new_says_no_new_postings(tmp_path, monkeypatch, capsys):
    remotive = (200, (Path(__file__).parent / "fixtures" / "feeds" / "remotive.json").read_bytes())
    repo(tmp_path, monkeypatch)
    monkeypatch.setattr("jobfarming.search.scan.time.sleep", lambda s: None)
    monkeypatch.setattr("jobfarming.search.fetch._urlopen", lambda url, *a, **k: remotive)
    assert main(["add-feed", "remotive"]) == 0
    assert main(["scan"]) == 0
    assert main(["add-feed", "remoteok"]) == 0
    monkeypatch.setattr("jobfarming.search.fetch._urlopen", lambda url, *a, **k: (503, b"") if "remoteok" in url else remotive)
    capsys.readouterr()

    assert main(["scan"]) == 1
    assert capsys.readouterr().out.endswith("\nNo new postings since your last scan.\n[FAIL] RemoteOK: RemoteOK answered HTTP 503 "
                                            "instead of its postings. Run this again later.\n")  # failures together, last


def test_scan_counts_the_postings_taken_down_and_those_closed_long_ago_it_removed(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch)
    (root / "data" / "companies.yaml").write_text("- {name: Canonical, board: https://job-boards.greenhouse.io/canonical}\n", encoding="utf-8")
    entry = "- url: https://job-boards.greenhouse.io/canonical/jobs/{n}\n  company: Canonical\n  role: Role {n}\n  found: 2000-01-01\n  filter: passed\n"
    (root / "data" / "pipeline.yaml").write_text(entry.format(n=1) + entry.format(n=2) + "  closed: 2000-02-01\n", encoding="utf-8")
    boards(monkeypatch, (200, "greenhouse-board.json"))
    capsys.readouterr()

    assert main(["scan"]) == 0
    assert capsys.readouterr().out.endswith(
        "1 posting in your pipeline was taken down from its board: it is marked `closed:` in data/pipeline.yaml.\n"
        "1 posting closed 30 or more days ago was removed from data/pipeline.yaml.\n")


def test_scan_counts_the_postings_left_out_for_roles_already_saved(tmp_path, monkeypatch, capsys):
    from jobfarming.jobs import add_job
    root = repo(tmp_path, monkeypatch)
    (root / "data" / "companies.yaml").write_text("- {name: Canonical, board: https://job-boards.greenhouse.io/canonical}\n", encoding="utf-8")
    add_job(root, "Canonical", "Senior Data Engineer", "Saved earlier.\n", url="https://job-boards.greenhouse.io/canonical/jobs/1")
    boards(monkeypatch, (200, "greenhouse-board.json"))
    capsys.readouterr()

    assert main(["scan"]) == 0
    assert capsys.readouterr().out.endswith(
        "1 posting for a role you've already saved was left out: a saved job has the same company and role (`jobfarming jobs`).\n")


def test_check_open_asks_jobicy_about_a_posting_saved_from_it(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch)
    folder = saved_job(root, url="https://jobicy.com/jobs/301-backend-engineer")
    asked = []
    monkeypatch.setattr("jobfarming.search.fetch._urlopen", lambda url: asked.append(url) or (410, b""))
    capsys.readouterr()

    assert main(["check-open", str(folder)]) == 0
    assert capsys.readouterr().out == "[CLOSED] Jobicy no longer lists this posting: it expired or was taken down.\n"
    assert asked == ["https://jobicy.com/api/jobs?jobId=301"]
    assert load_job(folder)["open"] is False


def test_remove_company_stops_tracking_a_board_and_keeps_the_rest_of_the_file(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch)
    path = root / "data" / "companies.yaml"
    path.write_text("# my companies\n- {name: Canonical, board: https://job-boards.greenhouse.io/canonical}\n# gone?\n"
                    "- {name: Nobody, board: https://jobs.lever.co/nobody}\n- {name: Palantir, board: https://jobs.lever.co/palantir}\n",
                    encoding="utf-8")
    capsys.readouterr()

    assert main(["remove-company", "https://jobs.lever.co/nobody/"]) == 0
    assert capsys.readouterr().out == ("[OK] Stopped tracking Nobody (https://jobs.lever.co/nobody). Its postings stay in "
                                       "data/pipeline.yaml.\n")
    assert path.read_text(encoding="utf-8") == ("# my companies\n- {name: Canonical, board: https://job-boards.greenhouse.io/canonical}\n"
                                                "# gone?\n- {name: Palantir, board: https://jobs.lever.co/palantir}\n")

    assert main(["remove-company", "palantir"]) == 0
    assert "Palantir" not in path.read_text(encoding="utf-8")

    assert main(["remove-company", "Initech"]) == 1
    assert capsys.readouterr().out.endswith("[FAIL] No tracked company is called Initech or has that board: the closest names tracked "
                                            "are Canonical. Nothing was changed.\n")


REMOVE_PALANTIR = "- name: Palantir Technologies\n  board: https://jobs.lever.co/palantir\n"


def test_remove_company_takes_out_a_block_entry_and_keeps_every_comment(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch)
    path = root / "data" / "companies.yaml"
    path.write_text("# boards\n- name: Nobody  # dead?\n  board: https://jobs.lever.co/nobody\n# next\n" + REMOVE_PALANTIR, encoding="utf-8")

    assert main(["remove-company", "NOBODY"]) == 0
    assert path.read_text(encoding="utf-8") == "# boards\n# next\n" + REMOVE_PALANTIR


def test_remove_company_refuses_a_name_two_companies_have(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch)
    path = root / "data" / "companies.yaml"
    path.write_text(REMOVE_PALANTIR + REMOVE_PALANTIR.replace("palantir", "palantir2"), encoding="utf-8")
    before = path.read_bytes()
    capsys.readouterr()

    assert main(["remove-company", "Palantir Technologies"]) == 1
    assert "[FAIL] Two tracked companies are called Palantir Technologies: give the board link instead" in capsys.readouterr().out
    assert path.read_bytes() == before


def test_remove_company_can_remove_the_last_company_keeping_its_comments(tmp_path, monkeypatch):
    root = repo(tmp_path, monkeypatch)
    path = root / "data" / "companies.yaml"
    path.write_text("# my boards\n" + REMOVE_PALANTIR, encoding="utf-8")

    assert main(["remove-company", "Palantir Technologies"]) == 0
    assert path.read_text(encoding="utf-8") == "# my boards\n"


@pytest.mark.parametrize("text", [
    REMOVE_PALANTIR + "- name: Other\n  board: !foo https://jobs.lever.co/other\n",  # a tag
    "- &a {name: Palantir Technologies, board: https://jobs.lever.co/palantir}\n- *a\n",  # an anchor and its alias
])
def test_remove_company_refuses_a_file_whose_entries_it_cant_tell_apart_and_leaves_it(tmp_path, monkeypatch, capsys, text):
    root = repo(tmp_path, monkeypatch)
    path = root / "data" / "companies.yaml"
    path.write_text(text, encoding="utf-8")
    before = path.read_bytes()
    capsys.readouterr()

    assert main(["remove-company", "https://jobs.lever.co/palantir"]) == 1
    assert "isn't one company a line or block" in capsys.readouterr().out and path.read_bytes() == before


def test_remove_company_refuses_a_read_only_file_with_its_fix(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch)
    path = root / "data" / "companies.yaml"
    path.write_text(REMOVE_PALANTIR, encoding="utf-8")
    path.chmod(stat.S_IREAD)
    capsys.readouterr()
    try:
        assert main(["remove-company", "Palantir Technologies"]) == 1
        out = capsys.readouterr().out
        assert out.startswith("[FAIL]") and "read-only" in out and "companies.yaml" in out
    finally:
        path.chmod(stat.S_IREAD | stat.S_IWRITE)
    assert path.read_text(encoding="utf-8") == REMOVE_PALANTIR


def test_remove_company_keeps_the_files_crlf_line_endings(tmp_path, monkeypatch):
    root = repo(tmp_path, monkeypatch)
    path = root / "data" / "companies.yaml"
    path.write_bytes(("# boards\n" + REMOVE_PALANTIR + "- {name: Nobody, board: https://jobs.lever.co/nobody}\n").replace("\n", "\r\n").encode())

    assert main(["remove-company", "Nobody"]) == 0
    assert path.read_bytes() == ("# boards\n" + REMOVE_PALANTIR).replace("\n", "\r\n").encode()


def greenhouse_of(count: int) -> bytes:
    return json.dumps({"jobs": [{"id": n, "title": f"Engineer {n}", "location": {"name": "Lisbon"}, "content": "Python."}
                                for n in range(1, count + 1)]}).encode()


@pytest.mark.parametrize("count, lines", [(1500, ["  1,000 of 1,500 postings checked"]), (2000, ["  1,000 of 2,000 postings checked"])])
def test_scan_prints_progress_for_a_large_board(tmp_path, monkeypatch, capsys, count, lines):
    root = repo(tmp_path, monkeypatch)
    (root / "data" / "companies.yaml").write_text("- {name: Globex, board: https://job-boards.greenhouse.io/globex}\n", encoding="utf-8")
    body = greenhouse_of(count)
    monkeypatch.setattr("jobfarming.search.fetch._urlopen", lambda url, *a, **k: (200, body))
    monkeypatch.setattr("jobfarming.search.scan.time.sleep", lambda seconds: None)
    capsys.readouterr()

    assert main(["scan"]) == 0
    assert [line for line in capsys.readouterr().out.splitlines() if "postings checked" in line] == lines


@pytest.mark.parametrize("which", ["", "   "])
def test_remove_company_with_no_name_says_how_to_name_one(tmp_path, monkeypatch, capsys, which):
    root = repo(tmp_path, monkeypatch)
    (root / "data" / "companies.yaml").write_text(REMOVE_PALANTIR, encoding="utf-8")
    capsys.readouterr()

    assert main(["remove-company", which]) == 1
    assert capsys.readouterr().out == ("[FAIL] Name the company or paste its board link, like `jobfarming remove-company Acme`. "
                                       "The tracked companies are in data/companies.yaml.\n")


def test_remove_company_names_at_most_five_close_companies(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch)
    names = ["Globex", "Globe Inc", "Globo", "Glob", "Global Ltd", "Glow", "Acme", "Initech", "Hooli", "Umbrella"]
    (root / "data" / "companies.yaml").write_text(
        "".join(f"- {{name: {n}, board: https://jobs.lever.co/{n.lower().replace(' ', '')}}}\n" for n in names), encoding="utf-8")
    capsys.readouterr()

    assert main(["remove-company", "Globx"]) == 1
    out = capsys.readouterr().out
    listed = out.split("the closest names tracked are ")[1].split(". Nothing")[0].split(", ")
    assert len(listed) == 5 and listed[0] == "Globex" and "Umbrella" not in listed


def test_a_himalayas_posting_is_added_from_its_link_through_himalayas_api(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch)
    asked = []
    body = (FETCH_FIXTURES / "himalayas-posting.json").read_bytes()
    monkeypatch.setattr("jobfarming.search.fetch._urlopen", lambda url, *a, **k: asked.append(url) or (200, body))

    assert main(["add-job", "--url", "https://himalayas.app/companies/hooli-photonics/jobs/program-manager-apac"]) == 0

    folder = root / "data" / "jobs" / "hooli-photonics-program-manager-apac"
    assert asked == ["https://himalayas.app/jobs/api/companies/hooli-photonics/jobs/program-manager-apac"]
    assert load_job(folder)["url"] == "https://himalayas.app/companies/hooli-photonics/jobs/program-manager-apac"
    assert "This position is based in Perth, Australia" in (folder / "description.txt").read_text(encoding="utf-8")


@pytest.mark.parametrize("newline", ["\n", "\r\n"])
def test_add_company_writes_companies_yaml_with_the_files_own_line_endings(tmp_path, monkeypatch, newline):
    root = repo(tmp_path, monkeypatch)
    path = root / "data" / "companies.yaml"
    path.write_bytes(("# my boards\n" + REMOVE_PALANTIR).replace("\n", newline).encode())
    boards(monkeypatch, (200, "greenhouse-board.json"))

    assert main(["add-company", "https://job-boards.greenhouse.io/canonical"]) == 0

    written = path.read_bytes().decode()
    assert "Canonical" in written and written.count(newline) == written.count("\n") == 4
    assert ("\r\n" in written) == (newline == "\r\n")  # on every system: the file's endings, not the system's


BAD_LINKS = ["https://[bad", "https://himalayas.app:99999/companies/x/jobs/y"]


@pytest.mark.parametrize("link", BAD_LINKS)
def test_add_job_with_a_link_that_isnt_one_falls_back_with_its_fix(tmp_path, monkeypatch, capsys, link):
    repo(tmp_path, monkeypatch)
    monkeypatch.setattr("jobfarming.search.fetch._urlopen", lambda url, *a, **k: pytest.fail("nothing is asked"))
    capsys.readouterr()

    main(["add-job", "--url", link])

    assert capsys.readouterr().out.startswith("[FALLBACK]")


@pytest.mark.parametrize("link", BAD_LINKS)
def test_check_open_with_a_hand_edited_link_that_isnt_one_says_so(tmp_path, monkeypatch, capsys, link):
    root = repo(tmp_path, monkeypatch)
    folder = saved_job(root, url="https://job-boards.greenhouse.io/canonical/jobs/5861481")
    state = folder / "state.yaml"
    state.write_text(state.read_text(encoding="utf-8").replace("https://job-boards.greenhouse.io/canonical/jobs/5861481", link),
                     encoding="utf-8")
    monkeypatch.setattr("jobfarming.search.fetch._urlopen", lambda url, *a, **k: pytest.fail("nothing is asked"))
    capsys.readouterr()

    main(["check-open", str(folder)])
    assert capsys.readouterr().out.startswith("[UNKNOWN]")  # no traceback


def test_remove_company_is_not_put_off_by_words_like_an_alias_in_a_comment(tmp_path, monkeypatch):
    root = repo(tmp_path, monkeypatch)
    path = root / "data" / "companies.yaml"
    path.write_text("# *all* remote, & more\n" + REMOVE_PALANTIR + "- name: Nobody  # *maybe* gone\n  board: https://jobs.lever.co/nobody\n",
                    encoding="utf-8")

    assert main(["remove-company", "Nobody"]) == 0
    assert path.read_text(encoding="utf-8") == "# *all* remote, & more\n" + REMOVE_PALANTIR


FOUNDER_CV = {"sections": [{"heading": "Experience", "items": [{"title": {"text": "Co-Founder, Saynt AI", "cites": ["saynt"]}}]}]}


def notes_of(capsys) -> list[str]:
    return [line for line in capsys.readouterr().out.splitlines() if line.startswith("[NOTE]")]


def test_jobs_with_an_invalid_profile_notes_only_that_the_documents_werent_checked(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, experience=FOUNDER, skills=PYTHON)
    folder = add_globex(root)
    (folder / "cv.json").write_text(json.dumps(FOUNDER_CV), encoding="utf-8")
    (root / "data" / "profile" / "skills.yaml").write_text("- {id: python}\n", encoding="utf-8")  # no name
    capsys.readouterr()

    assert main(["jobs"]) == 0
    notes = notes_of(capsys)
    assert len(notes) == 1 and "profile has problems" in notes[0] and "validate" in notes[0]


def test_jobs_with_a_broken_state_file_beside_a_cv_lists_the_job_with_its_fix(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, experience=FOUNDER, skills=PYTHON)
    folder = add_globex(root)
    (folder / "cv.json").write_text(json.dumps(FOUNDER_CV), encoding="utf-8")
    (folder / "state.yaml").write_text("company: [unclosed\n", encoding="utf-8")
    capsys.readouterr()

    main(["jobs"])
    out = capsys.readouterr().out
    assert "globex-backend-engineer" in out and "state.yaml" in out and "Traceback" not in out


@pytest.mark.parametrize("cv", ["[]", '{"sections": 5}'])
def test_jobs_notes_a_cv_of_the_wrong_shape(tmp_path, monkeypatch, capsys, cv):
    root = repo(tmp_path, monkeypatch, experience=FOUNDER, skills=PYTHON)
    folder = add_globex(root)
    (folder / "cv.json").write_text(cv, encoding="utf-8")
    capsys.readouterr()

    assert main(["jobs"]) == 0
    assert any("its CV can't be checked: cv.json isn't the shape of one" in note for note in notes_of(capsys))


def test_jobs_notes_application_answers_that_no_longer_pass(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, experience=FOUNDER, skills=PYTHON)
    folder = add_globex(root)
    (folder / "answers.json").write_text(answers({"text": "I built Hooli's payments at Initech.", "cites": ["saynt"]}), encoding="utf-8")
    capsys.readouterr()

    assert main(["jobs"]) == 0
    notes = notes_of(capsys)
    assert len(notes) == 1 and "its application answers no longer pass" in notes[0] and "Rewrite them before you send them" in notes[0]


def test_jobs_notes_a_check_that_fails_and_still_notes_the_other_documents(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, experience=FOUNDER, skills=PYTHON, preferences="never_use: [Co-Founder]\n")
    folder = add_globex(root)
    (folder / "cv.json").write_text(json.dumps(FOUNDER_CV), encoding="utf-8")
    (folder / "answers.json").write_text(answers({"text": "Globex builds tools.", "cites": ["job"]}), encoding="utf-8")
    (folder / "description.txt").unlink()
    (folder / "description.txt").mkdir()  # can't be read as a file
    capsys.readouterr()

    assert main(["jobs"]) == 0
    notes = notes_of(capsys)
    assert any("its application answers can't be checked: checking it failed (" in n for n in notes)
    assert any("its CV no longer passes the trace check" in n for n in notes)


@pytest.mark.parametrize("command", ["trace", "render"])
def test_answers_whose_description_cant_be_read_are_refused_naming_it(tmp_path, monkeypatch, capsys, command):
    root = repo(tmp_path, monkeypatch, experience=FOUNDER, skills=PYTHON)
    folder = add_globex(root)
    (folder / "answers.json").write_text(answers({"text": "Globex builds tools.", "cites": ["job"]}), encoding="utf-8")
    (folder / "description.txt").unlink()
    (folder / "description.txt").mkdir()
    capsys.readouterr()

    assert main([command, "data/jobs/globex-backend-engineer/answers.json"]) == 1
    out = capsys.readouterr().out
    assert out.startswith("[FAIL]") and "description.txt" in out


def test_jobs_notes_nothing_for_a_cv_written_with_a_byte_order_mark_that_passes(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, experience=FOUNDER, skills=PYTHON)
    folder = add_globex(root)
    (folder / "cv.json").write_text(json.dumps(FOUNDER_CV), encoding="utf-8-sig")  # as Windows Notepad saves it
    assert main(["trace", "data/jobs/globex-backend-engineer/cv.json"]) == 0
    capsys.readouterr()

    assert main(["jobs"]) == 0
    assert notes_of(capsys) == []



def test_a_cv_also_comes_out_as_plain_text_for_a_forms_text_box(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, skills=PYTHON, contact="name: Maya Lin\nemail: maya@example.com\n")
    folder = add_globex(root)
    (folder / "cv.json").write_text(json.dumps(GOOD_CV), encoding="utf-8")

    assert main(["render", str(folder / "cv.json")]) == 0
    text = (folder / "cv.txt").read_text(encoding="utf-8")
    assert text.startswith("Maya Lin\nmaya@example.com\n\nSKILLS\n\nPython")
    (folder / "cv.json").write_text(json.dumps({"sections": [{"heading": "Skills", "items": [{"text": {"text": "I led 12 engineers.", "cites": ["python"]}}]}]}), encoding="utf-8")
    assert main(["render", str(folder / "cv.json")]) == 1
    assert not (folder / "cv.txt").exists()


def test_a_cv_whose_text_copy_cant_be_written_leaves_no_old_pdf_to_send(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, skills=PYTHON, contact="name: Maya Lin\n")
    folder = add_globex(root)
    (folder / "cv.json").write_text(json.dumps(GOOD_CV), encoding="utf-8")
    assert main(["render", str(folder / "cv.json")]) == 0
    (folder / ".cv.txt.rendered").unlink()
    (folder / ".cv.txt.rendered").mkdir()  # the last text copy can't be read back, so the new one can't be written
    capsys.readouterr()

    assert main(["render", str(folder / "cv.json")]) == 1
    assert not (folder / "cv.pdf").exists()
    assert "cv.txt" in capsys.readouterr().out


def test_cv_template_in_preferences_sets_the_look_of_every_cv_and_cover_letter(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, contact="name: Maya Lin\nlocation: Berlin\n", preferences="cv_template: classic\n",
                experience="- {id: acme, organization: Acme, location: Berlin, start: 2021, end: present, titles: [Tech Lead], bullets: [{id: acme-team, text: Led a team at Acme as Tech Lead}]}\n")
    job = root / "data" / "jobs" / "globex-engineer"
    job.mkdir(parents=True)
    (job / "state.yaml").write_text("company: Globex\nrole: Engineer\n", encoding="utf-8")
    role = {"title": {"text": "Tech Lead, Acme", "cites": ["acme-team"]}, "meta": {"text": "Berlin", "cites": ["acme"]}}
    (job / "cv.json").write_text(json.dumps({"sections": [{"heading": "Experience", "items": [role]}]}), encoding="utf-8")
    (job / "cover.json").write_text(json.dumps({"paragraphs": [{"text": "I lead teams.", "cites": ["acme"]}]}), encoding="utf-8")

    assert main(["render", "data/jobs/globex-engineer/cv.json"]) == 0
    assert main(["render", "data/jobs/globex-engineer/cover.json"]) == 0

    cv, cover = ((job / name).read_text(encoding="utf-8") for name in ("cv.html", "cover.html"))
    assert '<h3>Acme <span class="place">Berlin</span></h3>\n<h4>Tech Lead</h4>' in cv
    assert "The classic CV" in cv and "The classic CV" in cover
