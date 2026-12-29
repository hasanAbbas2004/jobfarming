"""Checking the best matches in one go: `matches` lists what is waiting in the pipeline, `add-jobs` saves several at once.
Both through the CLI; job systems' answers replace `jobfarming.search.fetch._urlopen`, the network boundary."""

import json
from datetime import date, timedelta

import pytest
from test_cli import repo
from test_scan import pipeline as entries_of
from test_scan import saved, tracked

from jobfarming.tools import main

LEVER = "https://jobs.lever.co/{}/6ed76ce8-4156-4b60-b120-403538bd66cd"
GONE = "https://boards.greenhouse.io/gone/jobs/1"
TODAY = date.today().isoformat()


def waiting(root, *entries):
    lines = [json.dumps({"url": LEVER.format(e["company"].lower()), "role": "Engineer", "found": TODAY, "filter": "passed"} | e) for e in entries]
    (root / "data" / "pipeline.yaml").write_text("".join(f"- {line}\n" for line in lines), encoding="utf-8")


def pick(root, *links):
    (root / "data" / "_picks.json").write_text(json.dumps(links), encoding="utf-8")
    return main(["add-jobs", "--file", "data/_picks.json"])


def posting(**changes):
    """Lever's answer for one posting."""
    one = json.loads(saved("lever-board.json")[1])[0] | changes
    return 200, json.dumps(one).encode()


def answers(monkeypatch, **by_company):
    def opener(url, *_, **limits):
        return next(answer for company, answer in by_company.items() if f"/{company}/" in url)
    monkeypatch.setattr("jobfarming.search.fetch._urlopen", opener)


def test_matches_lists_what_is_waiting_newest_first(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, preferences="title_keywords: [Engineer]\nblocked_title_words: [Intern]\nmax_posting_age_days: 30\n")
    old = (date.today() - timedelta(days=3)).isoformat()
    waiting(root, {"company": "Older", "found": old}, {"company": "Newer", "location": "Berlin"},
            {"company": "Skipped", "filter": "skipped", "reason": "no thanks"}, {"company": "Closed", "closed": TODAY},
            {"company": "Nowout", "role": "Engineer, Intern"}, {"company": "Othertitle", "role": "Owner"},
            {"company": "Askedfor", "role": "Owner", "via": "Stapply", "found": old},
            {"company": "Stale", "found": "2020-01-01"}, {"company": "Byhand", "role": "Owner", "reason": "my own pick", "found": old},
            {"company": "Newer", "location": "Paris", "url": LEVER.format("again")})
    capsys.readouterr()

    assert main(["matches"]) == 0

    out = capsys.readouterr().out
    assert [line.split(":")[0] for line in out.splitlines() if line.startswith("- ")] == ["- Newer", "- Older", "- Askedfor", "- Byhand", "- Stale"]  # its age is the scan's to judge
    assert f"- Newer: Engineer (Berlin) {LEVER.format('newer')}" in out


def test_matches_leaves_out_saved_jobs_and_says_when_none_wait(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch)
    waiting(root, {"company": "Globex"})
    (root / "job.txt").write_text("An engineer.", encoding="utf-8")
    assert main(["add-job", "--company", "Globex", "--role", "Engineer", "--description-file", "job.txt"]) == 0
    capsys.readouterr()

    assert main(["matches"]) == 0
    assert "No matches are waiting" in capsys.readouterr().out


def test_matches_shows_a_hundred_and_counts_the_rest(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch)
    waiting(root, *({"company": f"Co{n}"} for n in range(103)))
    capsys.readouterr()

    assert main(["matches"]) == 0
    out = capsys.readouterr().out
    assert out.count("\n- ") + out.startswith("- ") == 100 and "3 more" in out


def test_several_picks_are_saved_in_one_go_with_the_pipelines_company_names(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch)
    waiting(root, {"company": "Globex"}, {"company": "Acme"})
    answers(monkeypatch, globex=posting(text="Engineer"), acme=posting(text="Designer"))
    capsys.readouterr()

    assert pick(root, LEVER.format("globex"), LEVER.format("acme"), LEVER.format("globex")) == 0

    out = capsys.readouterr().out
    assert out.count("[SAVED]") == 2
    assert {p.name for p in (root / "data" / "jobs").iterdir() if p.is_dir()} == {"globex-engineer", "acme-designer"}
    assert pick(root, LEVER.format("globex")) == 0  # again: nothing is read or changed
    assert "already saved" in capsys.readouterr().out


def test_a_pick_that_cant_be_saved_says_why_and_the_rest_go_on(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, preferences="max_years_required: 2\n")
    waiting(root, {"company": "Gone", "url": GONE}, {"company": "Senior"}, {"company": "Globex"})
    asks = {"text": "Engineer", "lists": [], "additional": "", "additionalPlain": ""}
    body = {"description": "<p>Must have 8+ years of experience.</p>", "descriptionPlain": "Must have 8+ years of experience."}
    answers(monkeypatch, gone=(404, b"{}"), senior=posting(**asks, **body), nameless=posting(),
            globex=posting(**asks, description="<p>A job.</p>", descriptionPlain="A job."))
    capsys.readouterr()

    assert pick(root, GONE, *(LEVER.format(c) for c in ("senior", "nameless", "globex")), "https://careers.initech.com/jobs/1") == 0

    out = capsys.readouterr().out
    assert "[CLOSED] Gone: Engineer" in out and "[SKIP] Senior: Engineer" in out and "8" in out
    assert "[NAME] " in out and "[FALLBACK] https://careers.initech.com/jobs/1" in out and out.count("[SAVED]") == 1
    assert [p.name for p in (root / "data" / "jobs").iterdir() if p.is_dir()] == ["globex-engineer"]
    now = {e["company"]: e for e in entries_of(root)}  # neither is offered again
    assert str(now["Gone"]["closed"]) == TODAY and now["Senior"]["filter"] == "skipped" and "8" in now["Senior"]["reason"]
    capsys.readouterr()
    assert main(["matches"]) == 0
    assert "No matches are waiting" in capsys.readouterr().out


@pytest.mark.parametrize(("picks", "said"), [
    ([], "a JSON list of links"), ({"links": []}, "a JSON list of links"), ([5], "a JSON list of links"), (["not a link"], "a JSON list of links"),
    ([LEVER.format(f"co{n}") for n in range(11)], "at most 10")])
def test_picks_that_arent_a_short_list_of_links_are_refused(tmp_path, monkeypatch, capsys, picks, said):
    root = repo(tmp_path, monkeypatch)
    monkeypatch.setattr("jobfarming.search.fetch._urlopen", lambda *a, **k: pytest.fail("nothing should be read"))
    (root / "data" / "_picks.json").write_text(json.dumps(picks), encoding="utf-8")
    capsys.readouterr()

    assert main(["add-jobs", "--file", "data/_picks.json"]) == 1
    out = capsys.readouterr().out
    assert "[FAIL]" in out and said in out


EIGHT_YEARS = {"text": "Engineer", "lists": [], "additional": "", "additionalPlain": "", "description": "<p>Must have 8+ years of experience.</p>",
               "descriptionPlain": "Must have 8+ years of experience."}


def test_a_posting_the_user_passed_by_hand_is_saved_with_a_warning_and_still_marked_when_closed(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, preferences="max_years_required: 2\n")
    waiting(root, {"company": "Senior", "reason": "I want it anyway"}, {"company": "Gone", "url": GONE, "reason": "I want it anyway"})
    answers(monkeypatch, senior=posting(**EIGHT_YEARS), gone=(404, b"{}"))
    capsys.readouterr()

    assert pick(root, LEVER.format("senior"), GONE) == 0

    out = capsys.readouterr().out
    assert "[SAVED] Senior" in out and "[WARN]" in out and "[SKIP]" not in out
    now = {e["company"]: e for e in entries_of(root)}
    assert now["Senior"]["filter"] == "passed" and str(now["Gone"]["closed"]) == TODAY


def test_a_posting_ruled_out_by_its_text_stays_so_when_a_scan_gets_no_text(tmp_path):
    from jobfarming.search.scan import rule_out, scan
    root = tracked(tmp_path, "- {name: Globex, board: https://jobs.smartrecruiters.com/Globex}\n", preferences="max_years_required: 2\n")
    url = "https://jobs.smartrecruiters.com/Globex/744000012345678"
    waiting(root, {"company": "Globex", "url": url})
    reason = "The job asks for 8+ years of experience; your limit is 2."
    rule_out(root, {url: reason}, [], date.today())
    listed = {"totalFound": 1, "content": [{"id": "744000012345678", "name": "Engineer", "company": {"identifier": "Globex", "name": "Globex"},
                                            "location": {"city": "Berlin", "country": "de"}}]}

    report = scan(root, lambda *a: (200, json.dumps(listed).encode()), wait=lambda s: None)

    assert report.read == 1 and not report.rechecked
    assert [(e["filter"], e["reason"]) for e in entries_of(root)] == [("skipped", reason)]


@pytest.mark.parametrize("command", [["matches"], ["add-jobs", "--file", "data/_picks.json"]])
def test_a_pipeline_that_cant_be_read_is_said_with_a_fix(tmp_path, monkeypatch, capsys, command):
    root = repo(tmp_path, monkeypatch)
    (root / "data" / "_picks.json").write_text(json.dumps([GONE]), encoding="utf-8")
    (root / "data" / "pipeline.yaml").mkdir()  # reading a folder as a file fails, as a locked file does
    capsys.readouterr()

    assert main(command) == 1
    assert "[FAIL]" in capsys.readouterr().out
