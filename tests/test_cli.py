import json
import stat

from jobfarming.cli import main


def repo(tmp_path, monkeypatch, **profile_files):
    """A jobfarming checkout in a temp folder, set up, with the given profile files; the cwd is its root."""
    (tmp_path / "pyproject.toml").write_text('[project]\nname = "jobfarming"\n', encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    assert main(["setup"]) == 0
    for name, text in profile_files.items():
        (tmp_path / "data" / "profile" / f"{name}.yaml").write_text(text, encoding="utf-8")
    return tmp_path


def test_check_import_fails_and_lists_a_fact_missing_from_a_cv_text_saved_with_a_bom(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, contact="name: Maya Lin\nphone: '+1 555 0199'\n")
    source = root / "data" / "profile" / "source"
    source.mkdir()
    (source / "cv.txt").write_text("Maya Lin\n+1 555 0100\n", encoding="utf-8-sig")
    capsys.readouterr()

    assert main(["check-import"]) == 1
    flagged = [line for line in capsys.readouterr().out.splitlines() if line.startswith("[??]")]
    assert flagged == ["[??]   contact.yaml: `0199` is not in your CV."]


def test_doctor_with_no_profile_passes_and_says_how_to_import(tmp_path, monkeypatch, capsys):
    repo(tmp_path, monkeypatch)
    capsys.readouterr()

    assert main(["doctor"]) == 0
    assert "No profile yet. In Claude Code, type `/jobfarming import`" in capsys.readouterr().out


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
    (root / "data" / "master-cv" / "cv.json").write_text(json.dumps(document), encoding="utf-8")
    monkeypatch.chdir(root / "data" / "profile")

    assert main(["render", "data/master-cv/cv.json"]) == 0
    assert (root / "data" / "master-cv" / "cv.html").is_file()


def test_add_job_then_fit_writes_the_report_and_adding_it_again_reuses_it(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, skills="- {id: python, name: Python}\n", preferences="locations: [Remote]\n")
    (root / "pasted.txt").write_text("Backend Engineer at Globex. Python. Remote.\n", encoding="utf-8")
    assert main(["add-job", "--company", "Globex", "--role", "Backend Engineer", "--description-file", "pasted.txt"]) == 0
    folder = root / "data" / "jobs" / "globex-backend-engineer"
    report = {
        "requirements": [{"requirement": "Python", "evidence": {"text": "Python", "cites": ["python"]}}],
        "deal_breakers": [],
        "verdict": "Go",
        "reason": {"text": "Every requirement has evidence.", "cites": ["python"]},
    }
    (folder / "fit.json").write_text(json.dumps(report), encoding="utf-8-sig")  # as some Windows editors save it
    capsys.readouterr()

    assert main(["fit", "data/jobs/globex-backend-engineer"]) == 0
    assert capsys.readouterr().out.startswith("Verdict: Go. Written to ")
    assert (folder / "fit.html").is_file()
    assert "fit-report" in (folder / "state.yaml").read_text(encoding="utf-8")

    capsys.readouterr()
    assert main(["add-job", "--company", "Globex", "--role", "Backend Engineer", "--description-file", "pasted.txt"]) == 0
    assert capsys.readouterr().out == f"This job is already saved in {folder}; nothing was changed. It already has a fit report: reuse it.\n"


def test_fit_refuses_a_report_with_a_failing_line(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, skills="- {id: python, name: Python}\n")
    (root / "pasted.txt").write_text("Backend Engineer at Globex. Python.\n", encoding="utf-8")
    main(["add-job", "--company", "Globex", "--role", "Backend Engineer", "--description-file", "pasted.txt"])
    folder = root / "data" / "jobs" / "globex-backend-engineer"
    report = {
        "requirements": [{"requirement": "Python", "evidence": {"text": "Python and Kafka", "cites": ["python"]}}],
        "deal_breakers": [],
        "verdict": "Go",
        "reason": {"text": "Every requirement has evidence.", "cites": ["python"]},
    }
    (folder / "fit.json").write_text(json.dumps(report), encoding="utf-8")
    capsys.readouterr()

    assert main(["fit", str(folder)]) == 1
    assert "requirements[0].evidence" in capsys.readouterr().out
    assert not (folder / "fit.html").exists()


def test_fit_explains_a_missing_or_broken_file_instead_of_crashing(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, skills="- {id: python, name: Python}\n")
    (root / "pasted.txt").write_text("Backend Engineer at Globex. Python.\n", encoding="utf-8")
    main(["add-job", "--company", "Globex", "--role", "Backend Engineer", "--description-file", "pasted.txt"])
    folder = root / "data" / "jobs" / "globex-backend-engineer"
    state = (folder / "state.yaml").read_text(encoding="utf-8")
    good = json.dumps({
        "requirements": [{"requirement": "Python", "evidence": {"text": "Python", "cites": ["python"]}}],
        "deal_breakers": [],
        "verdict": "Go",
        "reason": {"text": "Every requirement has evidence.", "cites": []},
    })

    for fit_json, state_yaml, says in [
        (None, state, "doesn't exist"),
        ("{not json", state, "as JSON"),
        ("[]", state, "one JSON object"),
        (good, "company: [unclosed\n", "add the job again"),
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
    assert saved.read_bytes().startswith(b"Backend Engineer at Globex.")  # no BOM carried into the saved text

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
    (root / "pasted.txt").write_text("Backend Engineer at Globex.\n", encoding="utf-8")
    add = ["add-job", "--company", "Globex", "--role", "Backend Engineer", "--description-file", "pasted.txt"]
    main(add)
    (root / "data" / "jobs" / "globex-backend-engineer" / "fit.json").write_text("{}", encoding="utf-8")
    capsys.readouterr()

    assert main(add) == 0
    out = capsys.readouterr().out
    assert "hasn't passed the check" in out and "reuse it" not in out


def test_a_fit_report_that_fails_a_later_check_no_longer_counts_as_done(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, skills="- {id: python, name: Python}\n")
    (root / "pasted.txt").write_text("Backend Engineer at Globex. Python.\n", encoding="utf-8")
    add = ["add-job", "--company", "Globex", "--role", "Backend Engineer", "--description-file", "pasted.txt"]
    main(add)
    folder = root / "data" / "jobs" / "globex-backend-engineer"
    report = {
        "requirements": [{"requirement": "Python", "evidence": {"text": "Python", "cites": ["python"]}}],
        "deal_breakers": [],
        "verdict": "Go",
        "reason": {"text": "Every requirement has evidence.", "cites": []},
    }
    (folder / "fit.json").write_text(json.dumps(report), encoding="utf-8")
    assert main(["fit", str(folder)]) == 0
    (folder / "fit.json").write_text(json.dumps({**report, "verdict": "Perhaps"}), encoding="utf-8")
    assert main(["fit", str(folder)]) == 1
    capsys.readouterr()

    main(add)

    assert "hasn't passed the check" in capsys.readouterr().out


def test_fit_explains_a_state_file_it_cant_update_instead_of_crashing(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, skills="- {id: python, name: Python}\n")
    (root / "pasted.txt").write_text("Backend Engineer at Globex. Python.\n", encoding="utf-8")
    main(["add-job", "--company", "Globex", "--role", "Backend Engineer", "--description-file", "pasted.txt"])
    folder = root / "data" / "jobs" / "globex-backend-engineer"
    (folder / "fit.json").write_text(json.dumps({
        "requirements": [{"requirement": "Python", "evidence": {"text": "Python", "cites": ["python"]}}],
        "deal_breakers": [],
        "verdict": "Go",
        "reason": {"text": "Every requirement has evidence.", "cites": []},
    }), encoding="utf-8")
    state = folder / "state.yaml"
    state.chmod(stat.S_IREAD)
    capsys.readouterr()
    try:
        assert main(["fit", str(folder)]) == 1
    finally:
        state.chmod(stat.S_IREAD | stat.S_IWRITE)
    assert capsys.readouterr().out.startswith(f"[FAIL] Can't write {state}")
