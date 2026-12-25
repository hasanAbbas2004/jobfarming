"""Postings found anywhere else (a LinkedIn alert email, a link a friend sent, a site jobfarming can't read) added to the
pipeline through the search filters, as a scan adds its own. Through the CLI."""

import json

from test_cli import repo
from test_scan import pipeline as load_pipeline_entries

from jobfarming.tools import main


def test_postings_from_a_file_join_the_pipeline_checked_by_the_filters_once_each(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, preferences="title_keywords: [Engineer]\n")
    found = [
        {"url": "https://www.linkedin.com/jobs/view/4100000001/?trackingId=abc", "company": "Globex", "role": "Backend Engineer",
         "location": "Berlin", "via": "LinkedIn"},
        {"url": "https://www.linkedin.com/jobs/view/4100000002", "company": "Acme", "role": "Office Manager", "via": "LinkedIn"},
        {"url": "not a link", "company": "Initech", "role": "Engineer"},
    ]
    (root / "found.json").write_text(json.dumps(found), encoding="utf-8")
    capsys.readouterr()

    assert main(["add-postings", "--file", "found.json"]) == 0
    out = capsys.readouterr().out
    assert "[NEW] Globex: Backend Engineer (Berlin)" in out
    assert "1 posting skipped by your search filters" in out
    assert "[LEFT] Initech, Engineer: `not a link` isn't a web address" in out
    entries = load_pipeline_entries(root)
    assert [(e["company"], e["filter"], e.get("via")) for e in entries] == [("Globex", "passed", "LinkedIn"), ("Acme", "skipped", "LinkedIn")]
    assert entries[0]["url"] == "https://www.linkedin.com/jobs/view/4100000001"

    assert main(["add-postings", "--file", "found.json"]) == 0
    assert "2 were already in your pipeline" in capsys.readouterr().out
    assert len(load_pipeline_entries(root)) == 2


def test_a_postings_file_that_isnt_a_list_of_postings_is_refused_with_its_shape(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch)
    (root / "found.json").write_text('{"url": "x"}', encoding="utf-8")
    capsys.readouterr()

    assert main(["add-postings", "--file", "found.json"]) == 1
    assert '"company"' in capsys.readouterr().out


def test_a_posting_for_a_job_already_saved_or_seen_before_is_not_new(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch)
    (root / "pasted.txt").write_text("Backend Engineer at Globex.\n", encoding="utf-8")
    assert main(["add-job", "--company", "Globex Inc.", "--role", "Backend Engineer", "--description-file", "pasted.txt"]) == 0
    (root / "data" / "seen.txt").write_text("https://jobs.example.com/acme/42\n", encoding="utf-8")
    found = [{"url": "https://www.linkedin.com/jobs/view/4100000001", "company": "Globex", "role": "Backend Engineer"},
             {"url": "https://jobs.example.com/acme/42", "company": "Acme", "role": "Engineer"}]
    (root / "found.json").write_text(json.dumps(found), encoding="utf-8")
    capsys.readouterr()

    assert main(["add-postings", "--file", "found.json"]) == 0
    out = capsys.readouterr().out
    assert "[NEW]" not in out and "2 were already in your pipeline or saved as jobs" in out
    assert not (root / "data" / "pipeline.yaml").exists()


def test_an_alert_links_sign_in_tokens_are_never_saved(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch)
    found = [{"url": "https://www.linkedin.com/comm/jobs/view/4100000001?trackingId=x&refId=y&midToken=SECRET&otpToken=SECRET",
              "company": "Globex", "role": "Backend Engineer"},
             {"url": "https://uk.indeed.com/rc/clk?jk=abc123def&from=ja&alid=SECRET&tk=SECRET", "company": "Acme", "role": "Engineer"}]
    (root / "found.json").write_text(json.dumps(found), encoding="utf-8")

    assert main(["add-postings", "--file", "found.json"]) == 0
    assert [e["url"] for e in load_pipeline_entries(root)] == ["https://www.linkedin.com/jobs/view/4100000001",
                                                                "https://uk.indeed.com/viewjob?jk=abc123def"]
    assert "SECRET" not in (root / "data" / "pipeline.yaml").read_text(encoding="utf-8")


def test_an_empty_postings_list_says_so(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch)
    (root / "found.json").write_text("[]", encoding="utf-8")
    capsys.readouterr()

    assert main(["add-postings", "--file", "found.json"]) == 1
    assert "[FAIL] The postings file lists no postings" in capsys.readouterr().out
