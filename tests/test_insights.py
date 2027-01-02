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


def test_insights_name_a_source_only_when_the_link_is_on_its_own_domain(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, skills=PYTHON)
    links = [
        "https://careers.unilever.com/jobs/1", "https://www.stratagem.com/jobs/1",
        "https://job-boards.greenhouse.io/acme/jobs/1", "https://jobs.ashbyhq.com/acme/1",
        "https://jobs.lever.co/acme/1", "https://acme.recruitee.com/o/job",
        "https://acme.teamtailor.com/jobs/1", "https://apply.workable.com/acme/j/1",
        "https://jobs.smartrecruiters.com/Acme/1", "https://acme.wd1.myworkdayjobs.com/acme/job/1",
        "https://acme.breezy.hr/p/1", "https://jobs.gem.com/acme/1",
        "https://acme.bamboohr.com/careers/1", "https://acme.jobs.personio.com/job/1",
        "https://acme.jobs.personio.de/job/1", "https://ats.rippling.com/acme/jobs/1",
        "https://acme.pinpointhq.com/jobs/1", "https://remotive.com/remote-jobs/1",
        "https://himalayas.app/jobs/1", "https://remoteok.com/remote-jobs/1",
        "https://jobicy.com/jobs/1", "https://weworkremotely.com/remote-jobs/1",
        "https://workingnomads.com/jobs/1", "https://news.ycombinator.com/item?id=1",
    ]
    for number, url in enumerate(links):
        job(root, f"Company {number}", "Go", [("Applied", 1)], url=url)
    capsys.readouterr()

    assert main(["insights"]) == 0
    out = capsys.readouterr().out
    assert "careers.unilever.com: 1 applied," in out
    assert "stratagem.com: 1 applied," in out
    for source in (
        "Greenhouse", "Ashby", "Lever", "Recruitee", "Teamtailor", "Workable",
        "SmartRecruiters", "Workday", "Breezy", "Gem", "BambooHR", "Personio",
        "Rippling", "Pinpoint", "Remotive", "Himalayas", "RemoteOK", "Jobicy",
        "We Work Remotely", "Working Nomads", "Hacker News",
    ):
        assert f"{source}: {2 if source == 'Personio' else 1} applied," in out

