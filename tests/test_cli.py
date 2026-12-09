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
