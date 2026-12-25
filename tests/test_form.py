"""Reading a saved job's application form, for its questions, from its job system's public API. Through the CLI."""

import json
from pathlib import Path

from test_cli import repo

from jobfarming.jobs import add_job
from jobfarming.tools import main

FORM = Path(__file__).parent / "fixtures" / "form"


def test_the_form_questions_of_a_greenhouse_job_are_saved_with_the_job(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch)
    folder = add_job(root, "Canonical", "Junior Project Manager", "text\n", url="https://job-boards.greenhouse.io/canonical/jobs/5861481").folder
    asked = []
    monkeypatch.setattr("jobfarming.search.fetch._urlopen",
                        lambda url, **limits: asked.append(url) or (200, (FORM / "greenhouse-questions.json").read_bytes()))
    capsys.readouterr()

    assert main(["form", "canonical"]) == 0
    assert asked == ["https://boards-api.greenhouse.io/v1/boards/canonical/jobs/5861481?questions=true"]
    saved = json.loads((folder / "form.json").read_text(encoding="utf-8"))
    assert saved == [
        {"question": "First Name", "required": True, "kind": "text"},
        {"question": "Resume/CV", "required": True, "kind": "file"},
        {"question": "Why do you want to work at Canonical?", "required": True, "kind": "long text"},
        {"question": "Do you need visa sponsorship?", "required": False, "kind": "choice", "options": ["Yes", "No"]},
    ]
    out = capsys.readouterr().out
    assert "4 questions" in out and "Why do you want to work at Canonical? (required)" in out and "Yes / No" in out


def test_a_form_jobfarming_cant_read_says_to_paste_its_questions(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch)
    add_job(root, "Acme", "Engineer", "text\n", url="https://jobs.lever.co/acme/abc")
    add_job(root, "Initech", "Engineer", "text\n")
    capsys.readouterr()

    assert main(["form", "acme"]) == 1
    assert "[FALLBACK] Lever doesn't publish its application forms" in capsys.readouterr().out
    assert main(["form", "initech"]) == 1
    assert "[FALLBACK] This job was saved without a link" in capsys.readouterr().out


def test_a_question_with_only_hidden_fields_is_left_out(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch)
    folder = add_job(root, "Canonical", "Junior Project Manager", "text\n", url="https://job-boards.greenhouse.io/canonical/jobs/5861481").folder
    data = json.loads((FORM / "greenhouse-questions.json").read_text(encoding="utf-8"))
    data["questions"].append({"label": "Tracking", "required": False, "fields": [{"name": "a", "type": "input_hidden"},
                                                                                {"name": "b", "type": "input_hidden"}]})
    monkeypatch.setattr("jobfarming.search.fetch._urlopen", lambda url, **limits: (200, json.dumps(data).encode()))

    assert main(["form", "canonical"]) == 0
    assert "Tracking" not in (folder / "form.json").read_text(encoding="utf-8")


def test_a_long_list_of_options_is_saved_whole_and_shown_short(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch)
    folder = add_job(root, "Canonical", "Junior Project Manager", "text\n", url="https://job-boards.greenhouse.io/canonical/jobs/5861481").folder
    data = json.loads((FORM / "greenhouse-questions.json").read_text(encoding="utf-8"))
    countries = [f"Country {i}" for i in range(200)]
    data["questions"].append({"label": "Country", "required": True, "fields": [
        {"name": "country", "type": "multi_value_single_select", "values": [{"label": c, "value": i} for i, c in enumerate(countries)]}]})
    monkeypatch.setattr("jobfarming.search.fetch._urlopen", lambda url, **limits: (200, json.dumps(data).encode()))
    capsys.readouterr()

    assert main(["form", "canonical"]) == 0
    out = capsys.readouterr().out
    assert "Country 0 / Country 1 / Country 2 / Country 3 / Country 4 and 195 more (all in form.json)" in out
    assert "Country 199" not in out
    assert json.loads((folder / "form.json").read_text(encoding="utf-8"))[-1]["options"] == countries
