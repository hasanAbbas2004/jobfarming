"""What the whole search shows: how far applications get, whether the verdicts predict the answers, where the answers come
from, how long they take, and the gaps that come up most. Through the CLI."""

import json
from datetime import date, timedelta

from test_cli import PYTHON, repo

from jobfarming.jobs import record_output, set_status
from jobfarming.tools import main

TODAY = date.today()


def job(root, company, verdict, statuses, url=None, gaps=()):
    """A saved job with a checked fit report of `verdict` listing `gaps`, moved through `statuses`, each (status, days ago)."""
    (root / "p.txt").write_text("Python. Kubernetes. Go. Terraform.\n", encoding="utf-8")
    args = ["add-job", "--company", company, "--role", "Engineer", "--description-file", "p.txt"] + (["--link", url] if url else [])
    assert main(args) == 0
    folder = root / "data" / "jobs" / f"{company.lower()}-engineer"
    requirements = [{"requirement": "Python", "evidence": {"text": "Python", "cites": ["python"]}}]
    requirements += [{"requirement": g, "gap": True} for g in gaps]
    (folder / "fit.json").write_text(json.dumps({"requirements": requirements, "deal_breakers": [], "verdict": verdict,
                                                 "reason": {"text": "Fine.", "cites": []}}), encoding="utf-8")
    record_output(folder, "fit-report", verdict=verdict)
    for status, ago in statuses:
        set_status(folder, status, today=TODAY - timedelta(days=ago))
    return folder


def test_insights_show_the_funnel_the_verdicts_against_the_answers_and_the_top_gaps(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, skills=PYTHON)
    job(root, "Globex", "Go", [("Applied", 20), ("Interview", 10)], url="https://job-boards.greenhouse.io/globex/jobs/1", gaps=["Kubernetes"])
    job(root, "Acme", "Go", [("Applied", 20), ("Rejected", 16)], url="https://jobs.ashbyhq.com/acme/1", gaps=["Kubernetes", "Go"])
    job(root, "Initech", "Maybe", [("Applied", 15)], gaps=["Kubernetes", "Terraform"])
    job(root, "Hooli", "Skip", [("Discarded", 3)], gaps=["Go"])
    capsys.readouterr()

    assert main(["insights"]) == 0
    out = capsys.readouterr().out
    assert "4 jobs saved, 3 applied to." in out
    assert "Answered: 2 of 3 (67%)" in out
    assert "Interviews: 1 of 3 (33%)" in out
    assert "Go: 2 applied, 2 answered, 1 interview" in out
    assert "Maybe: 1 applied, 0 answered, 0 interviews" in out
    assert "Greenhouse: 1 applied, 1 answered" in out and "Pasted: 1 applied, 0 answered" in out
    assert "First answer after 7 days on the median" in out
    gaps = out[out.index("Gaps"):]
    assert gaps.index("Kubernetes (3 jobs)") < gaps.index("Go (2 jobs)") < gaps.index("Terraform (1 job)")


def test_insights_with_no_jobs_say_there_is_nothing_yet(tmp_path, monkeypatch, capsys):
    repo(tmp_path, monkeypatch, skills=PYTHON)
    capsys.readouterr()

    assert main(["insights"]) == 0
    assert "No jobs saved yet" in capsys.readouterr().out


def test_a_gap_written_two_ways_counts_once_per_job(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, skills=PYTHON)
    job(root, "Globex", "Maybe", [], gaps=["Kubernetes", "kubernetes "])
    capsys.readouterr()

    main(["insights"])
    assert "Kubernetes (1 job)" in capsys.readouterr().out
