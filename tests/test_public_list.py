"""Tracking companies through the public job list: `companies` by name and by title, `add-company`, `add-companies` and `scan`,
through the CLI. The list is a folder of small Parquet files (see test_find.py), so only the network is left out."""

import json
import os
import time
from datetime import date, timedelta

import pytest
from test_cli import repo
from test_companies import ask, shown, tracked_names
from test_find import ago, job, lever_board, published
from test_scan import pipeline as entries_of

from jobfarming.search import public_list
from jobfarming.search.job_systems import SYSTEMS
from jobfarming.search.scan import scan
from jobfarming.tools import main

SAP = ("successfactors", "Globex", "https://careers.globex.com", 3)
SHARED = "https://recruiting.paylocity.com/recruiting/jobs/all"
COMPANIES = [SAP, ("lever", "Globex Labs", "https://jobs.lever.co/globexlabs", 40), ("personio", "globex", "https://globex.jobs.personio.com", 0),
             ("paylocity", "Initech", f"{SHARED}/1a2b", 5), ("paylocity", "Hooli", f"{SHARED}/3c4d", 7),
             ("rippling", "Umbrella", "https://ats.rippling.com/umbrella/jobs", 9)]


def sf(title, n, company="Globex", **more):
    return job(title, company, url=f"https://careers.globex.com/job/{n}/", **more)


@pytest.fixture
def root(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, preferences="title_keywords: [Engineer]\n")
    published(tmp_path, monkeypatch, COMPANIES, successfactors=[sf("Engineer", 1), sf("Accountant", 2)],
              paylocity=[job("Engineer", "Initech", url="https://recruiting.paylocity.com/Recruiting/Jobs/Details/7"),
                         job("Engineer", "Hooli", url="https://recruiting.paylocity.com/Recruiting/Jobs/Details/8")])
    capsys.readouterr()
    return root


def test_a_company_is_found_by_its_name_those_hiring_first(root, capsys):
    assert ask(root, "companies", {"name": "globex"}) == 0
    assert capsys.readouterr().out.splitlines() == [
        "Downloading the list of companies, which takes a minute or two the first time...",
        "- Globex (SuccessFactors, 3 open jobs) https://careers.globex.com",
        "- Globex Labs (Lever, 40 open jobs) https://jobs.lever.co/globexlabs",
        "- globex (Personio, 0 open jobs) https://globex.jobs.personio.com"]
    assert ask(root, "companies", {"name": "Umbrella"}) == 0  # on Rippling only
    assert "No company of that name" in capsys.readouterr().out
    assert ask(root, "companies", {"name": "Google"}) == 0
    assert "- Google (Google) https://www.google.com/about/careers/applications" in capsys.readouterr().out


def test_a_company_on_a_system_without_a_reader_is_tracked_by_its_careers_page_and_scanned(root, capsys):
    assert main(["add-company", "https://careers.globex.com/search?q=engineer"]) == 0
    out = capsys.readouterr().out
    assert "[OK] Tracking Globex (https://careers.globex.com): 2 open postings right now." in out and "[NOTE] Its jobs are on SuccessFactors" in out
    assert main(["add-company", "careers.globex.com"]) == 0
    assert "already tracked" in capsys.readouterr().out

    assert main(["scan"]) == 0

    assert "[NEW] Globex: Engineer (Berlin, Germany) https://careers.globex.com/job/1/" in capsys.readouterr().out
    assert {(e["role"], e["filter"]) for e in entries_of(root)} == {("Engineer", "passed"), ("Accountant", "skipped")}
    assert main(["remove-company", "https://careers.globex.com/"]) == 0
    assert tracked_names(root) == []


def test_companies_that_share_a_site_are_told_apart(root, capsys):
    assert main(["add-company", f"{SHARED}/3C4D/Hooli-Inc"]) == 0
    assert tracked_names(root) == ["Hooli"]
    assert main(["scan"]) == 0
    assert [(e["company"], e["url"][-1]) for e in entries_of(root)] == [("Hooli", "8")]
    capsys.readouterr()
    assert main(["add-company", SHARED]) == 1  # everyone's
    assert "Nothing was saved" in capsys.readouterr().out


def test_jobs_under_another_name_are_found_by_their_site(root, tmp_path, monkeypatch):
    published(tmp_path, monkeypatch, [SAP], successfactors=[sf("Engineer", 1, "Globex Deutschland GmbH"), sf("Engineer", 2, "Globex France"),
                                                            job("Engineer", "Other", url="https://careers.globex.com.evil.example/job/3")])
    assert main(["add-company", "https://careers.globex.com"]) == 0
    assert main(["scan"]) == 0
    assert [(e["company"], e["url"]) for e in entries_of(root)] == [("Globex", "https://careers.globex.com/job/1/")]


def test_a_job_the_list_no_longer_has_is_closed_and_another_companys_isnt(root, tmp_path, monkeypatch):
    for link in ("https://careers.globex.com", f"{SHARED}/1a2b"):
        assert main(["add-company", link]) == 0
    assert main(["scan"]) == 0
    with (root / "data" / "pipeline.yaml").open("a", encoding="utf-8") as file:
        file.write("- {url: https://recruiting.paylocity.com/Recruiting/Jobs/Details/8, company: Hooli, role: Engineer, found: 2026-12-01, filter: passed}\n")
    published(tmp_path, monkeypatch, COMPANIES, successfactors=[sf("Accountant", 2)], paylocity=[job("Welder", "Initech", url="https://recruiting.paylocity.com/Recruiting/Jobs/Details/9")])

    assert main(["scan"]) == 0

    assert {(e["company"], e["role"]): "closed" in e for e in entries_of(root)} == {
        ("Globex", "Engineer"): True, ("Globex", "Accountant"): False, ("Initech", "Engineer"): True, ("Initech", "Welder"): False, ("Hooli", "Engineer"): False}


def test_jobs_on_another_site_than_the_careers_page_close_when_the_list_drops_them_and_wait_while_it_is_down(root, tmp_path, monkeypatch):
    (root / "data" / "profile" / "preferences.yaml").write_text("title_keywords: [Engineer]\nmax_posting_age_days: 30\n", encoding="utf-8")
    elsewhere = [job("Engineer", "Globex", url="https://apply.globex-jobs.example/1"), job("Data Engineer", "Globex", 7)]
    published(tmp_path, monkeypatch, COMPANIES, successfactors=elsewhere)
    assert main(["add-company", "https://careers.globex.com"]) == 0
    assert main(["scan"]) == 0
    up = public_list.SOURCE
    monkeypatch.setattr(public_list, "SOURCE", (tmp_path / "gone").as_posix() + "/")

    scan(root, wait=lambda s: None, today=date.today() + timedelta(days=60))
    assert {e["filter"] for e in entries_of(root)} == {"passed"}

    monkeypatch.setattr(public_list, "SOURCE", up)
    published(tmp_path, monkeypatch, COMPANIES, successfactors=[sf("Welder", 9)])
    assert main(["scan"]) == 0
    assert {e["role"]: "closed" in e for e in entries_of(root)} == {"Engineer": True, "Data Engineer": True, "Welder": False}


def test_a_job_find_added_is_closed_with_its_companys_others(root, tmp_path, monkeypatch):
    assert main(["find"]) == 0
    assert main(["add-company", "https://careers.globex.com"]) == 0
    assert main(["scan"]) == 0
    published(tmp_path, monkeypatch, COMPANIES, successfactors=[sf("Welder", 9)])
    assert main(["scan"]) == 0
    assert {e["url"][-2] for e in entries_of(root) if e["company"] == "Globex" and "closed" in e} == {"1", "2"}


def test_every_system_jobfarming_reads_by_link_is_on_the_list_by_its_name():
    assert {system.name for system in SYSTEMS} <= set(public_list.SYSTEMS.values())


def test_a_company_with_no_job_on_the_list_is_said_and_closes_nothing(root, tmp_path, monkeypatch, capsys):
    assert main(["add-company", "https://careers.globex.com"]) == 0
    assert main(["scan"]) == 0
    published(tmp_path, monkeypatch, COMPANIES)
    capsys.readouterr()

    assert main(["scan"]) == 0

    assert "[NOTE] Globex: The public job list has no open job for it now. Open https://careers.globex.com" in capsys.readouterr().out
    assert not [e for e in entries_of(root) if "closed" in e]


def test_when_the_list_is_down_the_other_boards_are_still_read(root, tmp_path, monkeypatch, capsys):
    assert main(["add-company", "https://careers.globex.com"]) == 0
    with (root / "data" / "companies.yaml").open("a", encoding="utf-8") as file:
        file.write("- {name: Acme, board: https://jobs.lever.co/globex}\n")
    monkeypatch.setattr(public_list, "SOURCE", (tmp_path / "gone").as_posix() + "/")

    report = scan(root, lever_board(("1", "Engineer", "Berlin")), wait=lambda s: None)

    assert [found.company for found in report.added] == ["Acme"]
    assert [(name, "public job list" in message) for name, message in report.failed] == [("Globex", True)]
    capsys.readouterr()
    assert main(["add-company", "https://careers.initech.example"]) == 1
    assert "[FAIL]" in capsys.readouterr().out


def test_the_list_of_companies_is_kept_a_week_and_an_old_copy_used_when_it_cant_be_reached(root, tmp_path, monkeypatch, capsys):
    assert ask(root, "companies", {"name": "Hooli"}) == 0
    kept = root / "data" / "cache" / "companies.csv"
    monkeypatch.setattr(public_list, "SOURCE", (tmp_path / "gone").as_posix() + "/")
    capsys.readouterr()

    for age in (1, 30):
        os.utime(kept, (time.time() - age * 86400,) * 2)
        assert ask(root, "companies", {"name": "Hooli"}) == 0
        assert shown(capsys) == ["Hooli"]
    kept.write_text("damaged", encoding="utf-8")
    assert ask(root, "companies", {"name": "Hooli"}) == 1
    assert "[FAIL] The public job list couldn't be read" in capsys.readouterr().out


def test_companies_hiring_for_a_title_now_are_listed_and_tracked_together(root, tmp_path, monkeypatch, capsys):
    published(tmp_path, monkeypatch, [*COMPANIES, ("lever", "Acme", "https://jobs.lever.co/acme", 1)], successfactors=[sf("Engineer", 1), sf("Data Engineer", 2), sf("Engineer", 3, country_iso="GB")],
              lever=[job("Engineer", "Acme")], paylocity=[job("Engineer", "Hooli", url="https://recruiting.paylocity.com/Recruiting/Jobs/Details/8")])

    assert ask(root, "companies", {"titles": ["Engineer"], "countries": ["DE"]}) == 0
    out = capsys.readouterr().out
    assert "- Globex (2 jobs: Engineer; Data Engineer) https://careers.globex.com" in out
    assert "- Acme (1 job: Engineer) https://jobs.lever.co/acme" in out and f"- Hooli (1 job: Engineer) {SHARED}/3c4d" in out

    assert ask(root, "add-companies", ["https://careers.globex.com", f"{SHARED}/3c4d"]) == 0
    assert tracked_names(root) == ["Globex", "Hooli"]
    capsys.readouterr()
    assert ask(root, "companies", {"titles": ["Engineer"], "countries": ["DE"]}) == 0
    assert shown(capsys) == ["Acme"]


@pytest.mark.parametrize("request_", [{"name": ""}, {"name": 5}, {"name": "Globex", "kinds": ["product"]}, {"titles": []}, {"titles": ["x"], "kinds": ["product"]},
                                      {"titles": ["x"], "skip": -1}])
def test_a_request_that_isnt_one_is_refused(root, capsys, request_):
    assert ask(root, "companies", request_) == 1
    assert "[FAIL] The request should be" in capsys.readouterr().out


def test_a_national_job_service_is_searched_only_for_its_country(root, tmp_path, monkeypatch, capsys):
    published(tmp_path, monkeypatch, bundesagentur=[job("Engineer", "Amtlich", url="https://www.arbeitsagentur.de/1")])
    (root / "f.json").write_text(json.dumps({"titles": ["Engineer"]}), encoding="utf-8")
    assert main(["find", "--file", "f.json"]) == 0
    assert "No open job on the list matches Engineer" in capsys.readouterr().out
    (root / "f.json").write_text(json.dumps({"titles": ["Engineer"], "countries": ["DE"]}), encoding="utf-8")
    assert main(["find", "--file", "f.json"]) == 0
    assert "[NEW] Amtlich" in capsys.readouterr().out


def test_a_very_large_company_is_read_in_part_newest_first(root, tmp_path, monkeypatch):
    monkeypatch.setattr(public_list, "MOST_POSTINGS", 2)
    published(tmp_path, monkeypatch, COMPANIES, successfactors=[sf("Engineer C", 3, posted_at=ago(9)), sf("Engineer A", 1, posted_at=ago(1)), sf("Engineer B", 2)])
    assert main(["add-company", "https://careers.globex.com"]) == 0
    report = scan(root, wait=lambda s: None, today=date.today())
    assert [found.role for found in report.added] == ["Engineer A", "Engineer B"]
    assert "Read the newest 2 of 3 postings" in report.partial[0][1]

    same_day = [sf(f"Engineer {n}", n) for n in range(9)]
    published(tmp_path, monkeypatch, COMPANIES, successfactors=same_day)
    scan(root, wait=lambda s: None)
    published(tmp_path, monkeypatch, COMPANIES, successfactors=same_day[::-1])
    assert scan(root, wait=lambda s: None).added == []  # the same ones each time


def test_a_role_on_two_sites_keeps_the_link_jobfarming_can_read(root, tmp_path, monkeypatch):
    link = "https://jobs.lever.co/globex/6ed76ce8-4156-4b60-b120-403538bd66cd"
    published(tmp_path, monkeypatch, successfactors=[sf("Engineer", 1, posted_at=ago(1))], lever=[job("Engineer", "Globex", url=link)])
    assert main(["find"]) == 0
    assert [e["url"] for e in entries_of(root)] == [link]


def test_two_companies_of_one_name_keep_their_own_jobs(root, tmp_path, monkeypatch, capsys):
    pages = [("careerplug", "APS Hire", f"https://{name}.careerplug.com", 1) for name in ("burgers", "wings")]
    published(tmp_path, monkeypatch, [*pages, *(("paylocity", "Twin", f"{SHARED}/{n}", 1) for n in ("5e", "6f"))],
              careerplug=[job(f"Engineer, {name}", "APS Hire", url=f"https://{name}.careerplug.com/jobs/1") for name in ("burgers", "wings")],
              paylocity=[job("Engineer", "Twin", url="https://recruiting.paylocity.com/Recruiting/Jobs/Details/7")])
    assert ask(root, "companies", {"titles": ["Engineer"]}) == 0
    out = capsys.readouterr().out
    assert "https://burgers.careerplug.com" in out and "https://wings.careerplug.com" in out and "Twin" not in out
    assert ask(root, "add-companies", ["https://burgers.careerplug.com", f"{SHARED}/5e"]) == 0

    report = scan(root, wait=lambda s: None)

    assert [found.url for found in report.added] == ["https://burgers.careerplug.com/jobs/1", "https://recruiting.paylocity.com/Recruiting/Jobs/Details/7"]
    assert "can't tell" in dict(report.partial)["Twin"]


def test_a_companys_jobs_under_its_name_and_others_are_all_its_own(root, tmp_path, monkeypatch):
    published(tmp_path, monkeypatch, [SAP], successfactors=[sf("Engineer", 1, "Globex France"), sf("Data Engineer", 2, "Globex GmbH")])
    assert main(["add-company", "https://careers.globex.com"]) == 0
    assert main(["scan"]) == 0
    published(tmp_path, monkeypatch, [SAP], successfactors=[sf("Engineer", 1, "Globex France"), sf("Data Engineer", 2, "Globex GmbH"), sf("AI Engineer", 3)])
    assert main(["scan"]) == 0
    assert {e["role"]: "closed" in e for e in entries_of(root)} == {"Engineer": False, "Data Engineer": False, "AI Engineer": False}


def test_a_job_its_text_ruled_out_on_a_feed_stays_out(root):
    (root / "data" / "profile" / "preferences.yaml").write_text("title_keywords: [Engineer]\nmax_years_required: 3\n", encoding="utf-8")
    (root / "data" / "pipeline.yaml").write_text(
        "- {url: https://remotive.com/remote-jobs/x/engineer-1, company: Globex, role: Engineer, found: 2026-12-28, filter: skipped, "
        "reason: The job asks for 8 years of experience; your limit is 3., via: Remotive}\n", encoding="utf-8")
    assert main(["add-company", "https://careers.globex.com"]) == 0
    assert main(["scan"]) == 0
    assert [(e["filter"], e["url"]) for e in entries_of(root) if e["role"] == "Engineer"] == [("skipped", "https://careers.globex.com/job/1/")]


def test_jobvite_jobs_whose_ids_differ_only_by_case_are_two(root, tmp_path, monkeypatch):
    published(tmp_path, monkeypatch, jobvite=[job("Engineer", "Globex", url="https://jobs.jobvite.com/globex/job/oDO9BfwV"),
                                              job("Data Engineer", "Globex", url="https://jobs.jobvite.com/globex/job/odO9Bfwv")])
    assert main(["find"]) == 0
    assert len(entries_of(root)) == 2


def test_the_companies_hiring_come_in_one_order_and_only_those_that_can_be_tracked(root, tmp_path, monkeypatch, capsys):
    boards = [("lever", name, f"https://jobs.lever.co/{name.lower()}", 1) for name in ("Zeta", "Alpha", "Mid")]
    published(tmp_path, monkeypatch, boards, lever=[job("Engineer", name) for name in ("Zeta", "Unlisted", "Alpha", "Mid")])
    assert ask(root, "companies", {"titles": ["Engineer"]}) == 0
    assert shown(capsys) == ["Alpha", "Mid", "Zeta"]


@pytest.mark.parametrize(("link", "found"), [
    ("https://jobs.adp.example/r.html?cid=aa&ccId=1&lang=en_US&menu=x", "Globex"), ("https://jobs.adp.example/r.html?lang=fr&cid=bb", "Initech"),
    ("https://jobs.adp.example/r.html?ccId=1&lang=en_US", None), ("https://jobs.adp.example/r.html?cid=zz&ccId=1", None)])
def test_a_careers_page_told_apart_by_its_query_is_found_however_the_query_is_written(root, tmp_path, monkeypatch, link, found):
    published(tmp_path, monkeypatch, [("adp", name, f"https://jobs.adp.example/r.html?cid={cid}&ccId=1&lang=en_US", 1) for name, cid in (("Globex", "aa"), ("Initech", "bb"))],
              adp=[job("Engineer", name, url=f"https://jobs.adp.example/{name}") for name in ("Globex", "Initech")])
    assert main(["add-company", link]) == (0 if found else 1)
    assert not found or tracked_names(root) == [found]


def test_a_list_that_is_down_is_asked_once_a_scan(root, tmp_path, monkeypatch):
    (root / "data" / "companies.yaml").write_text("".join(f"- {{name: Co{n}, board: https://careers.co{n}.example}}\n" for n in range(6)), encoding="utf-8")
    tried = []

    def down(*a):
        tried.append(1)
        raise public_list.PublicListError(public_list.UNREADABLE)
    monkeypatch.setattr(public_list, "connect", down)

    assert len(scan(root, wait=lambda s: None).failed) == 6
    assert len(tried) == 1


def test_a_job_first_found_on_a_feed_closes_with_its_careers_page(root, tmp_path, monkeypatch):
    (root / "data" / "pipeline.yaml").write_text(
        "- {url: https://remotive.com/remote-jobs/x/engineer-1, company: Globex, role: Engineer, found: 2026-12-28, filter: passed, via: Remotive, board: mine}\n",
        encoding="utf-8")
    assert main(["add-company", "https://careers.globex.com"]) == 0
    assert main(["scan"]) == 0
    published(tmp_path, monkeypatch, COMPANIES, successfactors=[sf("Welder", 9)])
    assert main(["scan"]) == 0
    entry = next(e for e in entries_of(root) if e["role"] == "Engineer")
    assert "closed" in entry and entry["board"] == "mine"  # the user's own field stays


def test_stale_jobs_arent_listed(root, tmp_path, monkeypatch):
    published(tmp_path, monkeypatch, COMPANIES, successfactors=[sf("Engineer", 1), sf("Data Engineer", 2, is_stale=True)])
    assert main(["add-company", "https://careers.globex.com"]) == 0
    assert main(["scan"]) == 0
    assert [e["role"] for e in entries_of(root)] == ["Engineer"]


def test_a_page_belongs_to_the_company_whose_own_page_holds_it(root, tmp_path, monkeypatch, capsys):
    pages = [("ukg", "Group", "https://shared.example/group", 1), ("ukg", "Unit", "https://shared.example/group/unit", 1), ("ukg", "Solo", "https://solo.example/careers/solo", 1),
             ("ukg", "Evil", "https://evil.example/$(calc)", 1)]
    published(tmp_path, monkeypatch, [*pages, ("ukg", "Old name", "https://solo.example/careers/solo/", 0)], ukg=[job("Engineer", "Unit"), job("Engineer", "Solo")])
    for link, code in (("https://shared.example/group/unit/7", 0), ("https://solo.example/another", 1), ("https://solo.example", 0)):
        assert main(["add-company", link]) == code
    assert tracked_names(root) == ["Unit", "Solo"]
    capsys.readouterr()
    assert ask(root, "companies", {"name": "Evil"}) == 0
    assert "No company of that name" in capsys.readouterr().out


def test_blocked_companies_arent_suggested_and_one_tracked_already_isnt_left_out(root, tmp_path, monkeypatch, capsys):
    assert ask(root, "add-companies", ["https://careers.globex.com"]) == 0
    (root / "data" / "profile" / "preferences.yaml").write_text(
        "blocked_companies:\n  - {name: Hooli Inc, reason: No}\n  - {name: Globex, reason: No}\n", encoding="utf-8")
    capsys.readouterr()
    assert ask(root, "companies", {"titles": ["Engineer"]}) == 0
    assert shown(capsys) == ["Initech"]
    assert ask(root, "add-companies", ["https://careers.globex.com"]) == 0
    out = capsys.readouterr().out
    assert "[LEFT]" not in out and "1 was tracked already" in out


def test_a_copy_older_than_a_week_or_damaged_is_downloaded_again(root, tmp_path, monkeypatch, capsys):
    assert ask(root, "companies", {"name": "Hooli"}) == 0
    kept = root / "data" / "cache" / "companies.csv"
    published(tmp_path, monkeypatch, [("ukg", "Newcomer", "https://new.example", 1)])
    os.utime(kept, (time.time() - 6 * 86400,) * 2)
    capsys.readouterr()
    assert ask(root, "companies", {"name": "Newcomer"}) == 0
    assert shown(capsys) == []
    os.utime(kept, (time.time() - 8 * 86400,) * 2)
    assert ask(root, "companies", {"name": "Newcomer"}) == 0
    assert shown(capsys) == ["Newcomer"]
    kept.write_text("lever,Hooli,notalink,3\n", encoding="utf-8")
    assert main(["add-company", "https://new.example"]) == 0


def test_a_job_in_several_places_is_one_posting_and_leaves_room_for_the_others(root, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(public_list, "MOST_POSTINGS", 3)
    published(tmp_path, monkeypatch, COMPANIES, successfactors=[sf("Engineer", 1, location=place) for place in ("Berlin", "Bonn", "Ulm")]
              + [sf("Data Engineer", 2, posted_at=ago(3)), sf("AI Engineer", 3, posted_at=ago(4)), sf("ML Engineer", 4, posted_at=ago(5))])
    assert main(["add-company", "https://careers.globex.com"]) == 0
    assert "4 open postings right now" in capsys.readouterr().out
    assert main(["scan"]) == 0
    assert "Read the newest 3 of 4 postings" in capsys.readouterr().out
    assert {e["role"]: e["location"] for e in entries_of(root)} == {"Engineer": "Berlin; Bonn; Ulm", "Data Engineer": "Berlin, Germany", "AI Engineer": "Berlin, Germany"}


def test_a_board_the_list_counts_in_part_is_asked_how_many_jobs_it_has(root, tmp_path, monkeypatch, capsys):
    board = "https://jobs.smartrecruiters.com"
    published(tmp_path, monkeypatch, [("careerplug", "Wise Corp Group Inc", "https://wise.careerplug.com", 5), ("smartrecruiters", "Wise", f"{board}/Wise", 2),
                                      *(("smartrecruiters", f"Wise {n}", f"{board}/Wise{n}", 2) for n in range(3))])
    monkeypatch.setattr("jobfarming.search.fetch._urlopen", lambda url, *a, **k: (200, json.dumps({"totalFound": 262, "content": [
        {"id": "1", "name": "Engineer", "company": {"identifier": "Wise", "name": "Wise"}}]}).encode()) if "/Wise/" in url else (500, b""))
    assert ask(root, "companies", {"name": "wise"}) == 0
    lines = [line for line in capsys.readouterr().out.splitlines() if line.startswith("- ")]
    assert lines[0] == f"- Wise (SmartRecruiters, 262 open jobs) {board}/Wise"
    assert "(SmartRecruiters, at least 2 open jobs)" in "".join(lines)


def test_a_name_written_with_other_spaces_is_found(root, tmp_path, monkeypatch, capsys):
    published(tmp_path, monkeypatch, [("oracle", "JPMorgan", "https://jpm.example/jobs", 9)])
    assert ask(root, "companies", {"name": "J.P. Morgan"}) == 0
    assert shown(capsys) == ["JPMorgan"]
    assert ask(root, "companies", {"name": "JP Morgan"}) == 0
    assert shown(capsys) == ["JPMorgan"]


def test_one_link_that_cant_be_tracked_doesnt_stop_the_rest(root, capsys):
    assert ask(root, "add-companies", ["https://careers.globex.com", "https://ats.rippling.com/x/jobs", "https://nowhere.example"]) == 0
    out = capsys.readouterr().out
    assert "[LEFT] https://ats.rippling.com/x/jobs: Rippling's terms" in out and "[LEFT] https://nowhere.example isn't on the list" in out
    assert tracked_names(root) == ["Globex"]


def test_tracking_a_blocked_company_says_a_scan_skips_it(root, capsys):
    (root / "data" / "profile" / "preferences.yaml").write_text("blocked_companies:\n  - {name: Globex, reason: Too far}\n", encoding="utf-8")
    assert main(["add-company", "https://careers.globex.com"]) == 0
    assert "[NOTE] You blocked Globex (Too far)" in capsys.readouterr().out
