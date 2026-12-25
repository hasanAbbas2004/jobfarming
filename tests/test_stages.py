"""Prep for the interview stages beyond the technical one: a recruiter screen, the hiring manager, behavioural, final.
Each stage has its own file in the job's folder. Through the CLI."""

import json

from test_cli import GOOD_PREP, GOOD_REPORT, PYTHON, add_globex, repo

from jobfarming.jobs import load_job
from jobfarming.tools import main

GAP_REPORT = {**GOOD_REPORT, "requirements": [*GOOD_REPORT["requirements"], {"requirement": "Backend", "gap": True}],
              "verdict": "Maybe"}


def test_each_stage_has_its_own_prep_file_and_page(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, skills=PYTHON)
    folder = add_globex(root, GAP_REPORT)
    assert main(["fit", "globex"]) == 0
    (folder / "prep-behavioural.json").write_text(json.dumps(GOOD_PREP), encoding="utf-8")
    capsys.readouterr()

    assert main(["prep", "globex", "--stage", "behavioural"]) == 0
    page = (folder / "prep-behavioural.html").read_text(encoding="utf-8")
    assert "Interview prep: behavioural stage" in page
    assert not (folder / "prep.html").exists()
    assert "prep-behavioural" in load_job(folder)["outputs"]


def test_a_stage_other_than_the_technical_may_leave_the_gaps_out_but_never_invent_one(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, skills=PYTHON)
    folder = add_globex(root, GAP_REPORT)
    assert main(["fit", "globex"]) == 0
    (folder / "prep-hr.json").write_text(json.dumps(GOOD_PREP), encoding="utf-8")
    (folder / "prep.json").write_text(json.dumps(GOOD_PREP), encoding="utf-8")
    capsys.readouterr()

    assert main(["prep", "globex", "--stage", "hr"]) == 0
    assert main(["prep", "globex"]) == 1  # the technical stage lists every gap
    assert "leaves out a gap of the fit report: `Backend`" in capsys.readouterr().out
    (folder / "prep-hr.json").write_text(json.dumps({**GOOD_PREP, "learn": [{"gap": "Kafka", "advice": "Read."}]}), encoding="utf-8")
    assert main(["prep", "globex", "--stage", "hr"]) == 1


def test_an_unknown_stage_is_refused_with_the_stages(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, skills=PYTHON)
    add_globex(root, GOOD_REPORT)
    capsys.readouterr()

    assert main(["prep", "globex", "--stage", "lunch"]) == 1
    assert "technical, hr, hiring-manager, behavioural, final" in capsys.readouterr().out
