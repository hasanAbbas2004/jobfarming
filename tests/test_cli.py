import json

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
    (folder / "fit.json").write_text(json.dumps(report), encoding="utf-8")
    capsys.readouterr()

    assert main(["fit", "data/jobs/globex-backend-engineer"]) == 0
    assert (folder / "fit.html").is_file()
    assert "fit-report" in (folder / "state.yaml").read_text(encoding="utf-8")

    capsys.readouterr()
    assert main(["add-job", "--company", "Globex", "--role", "Backend Engineer", "--description-file", "pasted.txt"]) == 0
    assert "already saved" in capsys.readouterr().out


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
