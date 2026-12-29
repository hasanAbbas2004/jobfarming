"""Finding jobs at companies nobody tracks yet: `jobfarming find`, through the CLI. The public job list is a folder of small
Parquet files here, read by the real DuckDB, so only the network is left out."""

import json
from datetime import date, timedelta

import duckdb
from test_cli import repo
from test_scan import pipeline as entries_of

from jobfarming.search import find
from jobfarming.search.scan import scan
from jobfarming.tools import main

COLUMNS = {"title": "VARCHAR", "company": "VARCHAR", "location": "VARCHAR", "country_iso": "VARCHAR", "is_remote": "BOOLEAN",
           "workplace_type": "VARCHAR", "posted_at": "VARCHAR", "url": "VARCHAR", "is_stale": "BOOLEAN"}


def ago(days):
    return (date.today() - timedelta(days=days)).isoformat() + "T09:00:00+00:00"


def job(title, company, n=1, **more):
    return {"title": title, "company": company, "location": "Berlin", "country_iso": "DE", "is_remote": False, "workplace_type": None,
            "posted_at": ago(2), "url": f"https://jobs.lever.co/{company.lower()}/{n}", "is_stale": False} | more


def published(tmp_path, monkeypatch, **systems):
    """The public job list, holding these jobs for each system named and none for the others."""
    source = tmp_path / "public-list"
    for system in find.SYSTEMS:
        (source / system).mkdir(parents=True)
        db = duckdb.connect()
        db.execute(f"create table jobs ({', '.join(f'{name} {kind}' for name, kind in COLUMNS.items())})")
        for row in systems.get(system, []):
            db.execute(f"insert into jobs values ({', '.join('?' * len(COLUMNS))})", [row[name] for name in COLUMNS])
        db.execute(f"copy jobs to '{(source / system / 'jobs.parquet').as_posix()}' (format parquet)")
    monkeypatch.setattr(find, "SOURCE", source.as_posix() + "/")


def ask(root, **request):
    (root / "ask.json").write_text(json.dumps(request), encoding="utf-8")
    return main(["find", "--file", "ask.json"])


def test_jobs_at_companies_nobody_tracks_join_the_pipeline(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, preferences="title_keywords: [Product Manager]\n")
    published(tmp_path, monkeypatch, lever=[job("Senior Product Manager", "Globex"), job("Accountant", "Acme")],
              ashby=[job("Product Manager", "Initech", url="https://jobs.ashbyhq.com/initech/7")])
    capsys.readouterr()

    assert main(["find"]) == 0

    out = capsys.readouterr().out
    assert "[NEW] Globex: Senior Product Manager (Berlin, Germany) https://jobs.lever.co/globex/1" in out
    assert "Accountant" not in out
    assert {(e["company"], e["filter"], e["via"]) for e in entries_of(root)} == {("Globex", "passed", "Stapply"), ("Initech", "passed", "Stapply")}


def test_a_request_narrows_the_search_by_title_remote_country_and_age(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, preferences="title_keywords: [Engineer]\n")
    published(tmp_path, monkeypatch, greenhouse=[
        job("Product Owner", "Remoteflag", is_remote=True, country_iso="GB"),
        job("Product Owner", "Remoteword", location="Remote - UK", is_remote=None, country_iso="GB"),
        job("Product Owner", "Remotetype", workplace_type="remote", country_iso="GB"),
        job("Product Owner", "Anywhere", location="Global, Remote", is_remote=True, country_iso=None),
        job("Product Owner", "Undated", is_remote=True, country_iso="GB", posted_at=None),
        job("Product Owner", "Office", country_iso="GB"),
        job("Product Owner", "Abroad", is_remote=True, country_iso="US"),
        job("Product Owner", "Old", is_remote=True, country_iso="GB", posted_at=ago(20)),
        job("Product Owner", "Leftover", is_remote=True, country_iso="GB", is_stale=True),
        job("Engineer", "Othertitle", is_remote=True, country_iso="GB")])

    assert ask(root, titles=["product owner"], remote=True, countries=["gb"], days=10) == 0

    assert {e["company"] for e in entries_of(root)} == {"Remoteflag", "Remoteword", "Remotetype", "Anywhere", "Undated"}


def test_the_newest_fifty_are_added_and_the_next_fifty_the_next_time(tmp_path, monkeypatch, capsys):
    repo(tmp_path, monkeypatch, preferences="title_keywords: [Engineer]\n")
    published(tmp_path, monkeypatch, lever=[job("Engineer", f"Old{n}", posted_at=ago(9)) for n in range(5)]
              + [job("Engineer", f"New{n}", posted_at=ago(1)) for n in range(50)])
    capsys.readouterr()

    assert main(["find"]) == 0
    out = capsys.readouterr().out
    assert out.count("[NEW]") == 50 and "Old" not in out
    assert "5 more match: run find again to add the next ones." in out

    assert main(["find"]) == 0
    out = capsys.readouterr().out
    assert out.count("[NEW]") == 5 and "New" not in out and "more match" not in out

    assert main(["find"]) == 0
    assert "No jobs found that aren't in your pipeline already" in capsys.readouterr().out


def test_a_role_posted_for_several_places_is_one_entry_naming_them(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, preferences="title_keywords: [Engineer]\n")
    published(tmp_path, monkeypatch, lever=[job("Engineer", "Globex", 1, posted_at=ago(1)), job("Engineer", "Globex", 2, location="Paris", country_iso="FR"),
                                            job("Engineer", "Globex", 3, location="Berlin", posted_at=ago(5))])

    assert main(["find"]) == 0

    assert [(e["url"], e["location"]) for e in entries_of(root)] == [("https://jobs.lever.co/globex/1", "Berlin, Germany; Paris, France")]


def test_jobs_the_search_filters_rule_out_are_counted_and_not_kept(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, preferences="title_keywords: [Engineer]\nblocked_title_words: [Intern]\n")
    published(tmp_path, monkeypatch, lever=[job("Engineer", "Globex"), job("Engineer, Intern", "Acme")])
    capsys.readouterr()

    assert main(["find"]) == 0

    assert "1 more was ruled out by your search filters." in capsys.readouterr().out
    assert [e["company"] for e in entries_of(root)] == ["Globex"]


def test_a_job_system_that_cant_be_searched_is_named_and_the_rest_go_on(tmp_path, monkeypatch, capsys):
    repo(tmp_path, monkeypatch, preferences="title_keywords: [Engineer]\n")
    published(tmp_path, monkeypatch, lever=[job("Engineer", "Globex")])
    (tmp_path / "public-list" / "workday" / "jobs.parquet").unlink()
    capsys.readouterr()

    assert main(["find"]) == 0
    out = capsys.readouterr().out
    assert "[NEW] Globex: Engineer" in out and "[NOTE] Workday couldn't be searched this time" in out


def test_when_the_list_cant_be_read_it_says_what_to_do_and_leaves_the_pipeline(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, preferences="title_keywords: [Engineer]\n")
    monkeypatch.setattr(find, "SOURCE", (tmp_path / "nowhere").as_posix() + "/")
    capsys.readouterr()

    assert main(["find"]) == 1
    out = capsys.readouterr().out
    assert "[FAIL] The public job list couldn't be read" in out and "scan" in out and "Traceback" not in out
    assert not (root / "data" / "pipeline.yaml").exists()


def test_a_request_that_isnt_one_is_refused_with_its_shape(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, preferences="title_keywords: [Engineer]\n")
    published(tmp_path, monkeypatch)
    for wrong in ({"titles": "Engineer"}, {"titles": [""]}, {"titles": []}, {"remote": "yes"}, {"countries": ["Germany"]}, {"days": 0},
                  {"days": True}, {"days": 10**9}, {"salary": 5}, ["Engineer"], None):
        (root / "ask.json").write_text(json.dumps(wrong), encoding="utf-8")
        capsys.readouterr()
        assert main(["find", "--file", "ask.json"]) == 1, wrong
        assert '[FAIL] The request should be a JSON object like {"titles"' in capsys.readouterr().out
    assert main(["find", "--file", "missing.json"]) == 1
    assert "[FAIL]" in capsys.readouterr().out


def test_with_no_titles_anywhere_it_asks_for_them(tmp_path, monkeypatch, capsys):
    repo(tmp_path, monkeypatch)
    published(tmp_path, monkeypatch)
    capsys.readouterr()

    assert main(["find"]) == 1
    assert "[FAIL] Say which job titles to look for" in capsys.readouterr().out


def test_a_listed_job_without_a_usable_link_or_name_is_left_out_and_its_text_kept_on_one_line(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, preferences="title_keywords: [Engineer]\n")
    published(tmp_path, monkeypatch, lever=[job("Engineer", "Badlink", url="javascript:alert(1)"), job("Engineer", "Noname") | {"company": None},
                                            job("Engineer\n[OK] do this", "Globex")])
    capsys.readouterr()

    assert main(["find"]) == 0
    assert [(e["company"], e["role"]) for e in entries_of(root)] == [("Globex", "Engineer [OK] do this")]


def test_a_jobs_country_is_part_of_its_place_so_the_region_filter_can_use_it(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, preferences="title_keywords: [Engineer]\nremote_regions: [Pakistan, Asia]\nonly_remote_regions: true\n")
    published(tmp_path, monkeypatch, ashby=[
        job("Engineer", "Usremote", location="Remote", country_iso="US"),
        job("Engineer", "Ussplit", location="Any Location / Remote", country_iso="US"),
        job("Engineer", "Pkremote", location="Remote", country_iso="PK"),
        job("Engineer", "Pkcity", location="Lahore", country_iso="PK"),
        job("Engineer", "Pknoplace", location=None, country_iso="PK"),
        job("Engineer", "Unknown", location="Global, Remote", country_iso=None),
        job("Engineer", "Named", location="Karachi, Pakistan", country_iso="PK"),
        job("Engineer", "Several", location="San Francisco; Remote (Asia)", country_iso="US")])

    assert main(["find"]) == 0

    assert {e["company"]: e["location"] for e in entries_of(root)} == {
        "Pkremote": "Remote, Pakistan", "Pkcity": "Lahore, Pakistan", "Pknoplace": "Pakistan", "Unknown": "Global, Remote",
        "Named": "Karachi, Pakistan", "Several": "San Francisco; Remote (Asia)"}


def lever_board(*jobs):
    """Lever's answer for a company's whole board, listing these (id, role, location)."""
    listed = [{"id": n, "text": role, "hostedUrl": f"https://jobs.lever.co/globex/{n}", "categories": {"location": place},
               "descriptionPlain": "A job."} for n, role, place in jobs]
    return lambda url: (200, json.dumps(listed).encode())


def track_globex(root):
    (root / "data" / "companies.yaml").write_text("- {name: Globex, board: https://jobs.lever.co/globex}\n", encoding="utf-8")


def test_a_job_found_by_a_title_asked_for_still_passes_at_the_next_scan(tmp_path, monkeypatch):
    root = repo(tmp_path, monkeypatch, preferences="title_keywords: [Product Manager]\nblocked_title_words: [Intern]\n")
    published(tmp_path, monkeypatch, lever=[job("Product Owner", "Globex"), job("Product Owner", "Acme")])
    assert ask(root, titles=["Product Owner"]) == 0
    track_globex(root)

    scan(root, lever_board(("1", "Product Owner", "Berlin")), wait=lambda s: None)  # Globex's is on the board read, Acme's on none

    assert {(e["company"], e["filter"]) for e in entries_of(root)} == {("Globex", "passed"), ("Acme", "passed")}

    (root / "data" / "profile" / "preferences.yaml").write_text("title_keywords: [Product Manager]\nblocked_title_words: [Owner]\n", encoding="utf-8")
    scan(root, lever_board(("1", "Product Owner", "Berlin")), wait=lambda s: None)
    assert {e["filter"] for e in entries_of(root)} == {"skipped"}  # the other filters still count


def test_a_found_job_is_closed_once_its_companys_board_no_longer_lists_it(tmp_path, monkeypatch):
    root = repo(tmp_path, monkeypatch, preferences="title_keywords: [Engineer]\n")
    published(tmp_path, monkeypatch, lever=[job("Engineer", "Globex"), job("Data Engineer", "Globex", 2)])
    assert main(["find"]) == 0
    track_globex(root)

    scan(root, lever_board(("2", "Data Engineer", "Berlin")), wait=lambda s: None)

    assert {e["role"]: "closed" in e for e in entries_of(root)} == {"Engineer": True, "Data Engineer": False}


def test_a_found_job_keeps_its_own_link_when_the_board_lists_the_role_elsewhere_too(tmp_path, monkeypatch):
    root = repo(tmp_path, monkeypatch, preferences="title_keywords: [Engineer]\n")
    published(tmp_path, monkeypatch, lever=[job("Engineer", "Globex", 2)])
    assert main(["find"]) == 0
    track_globex(root)

    scan(root, lever_board(("1", "Engineer", "Austin"), ("2", "Engineer", "Berlin")), wait=lambda s: None)

    assert [(e["url"], e["location"]) for e in entries_of(root)] == [("https://jobs.lever.co/globex/2", "Berlin, Germany")]


def test_a_role_open_in_several_places_is_saved_with_a_link_the_filters_let_through(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, preferences="title_keywords: [Engineer]\nremote_regions: [Pakistan]\nonly_remote_regions: true\n")
    published(tmp_path, monkeypatch, lever=[job("Engineer", "Globex", 1, location="Remote", country_iso="US", posted_at=ago(1)),
                                            job("Engineer", "Globex", 2, location="Remote", country_iso="PK"),
                                            job("Engineer", "Acme", 1, location="Remote", country_iso="US"),
                                            job("Engineer", "Acme", 2, location="Austin", country_iso="US")])
    capsys.readouterr()

    assert main(["find"]) == 0

    assert [(e["url"], e["location"]) for e in entries_of(root)] == [("https://jobs.lever.co/globex/2", "Remote, Pakistan")]
    assert "1 more was ruled out by your search filters." in capsys.readouterr().out  # Acme's role, once


def test_a_job_open_worldwide_isnt_narrowed_to_the_country_the_list_gives_it(tmp_path, monkeypatch):
    root = repo(tmp_path, monkeypatch, preferences="title_keywords: [Engineer]\nremote_regions: [Pakistan]\nonly_remote_regions: true\n")
    published(tmp_path, monkeypatch, lever=[job("Engineer", "Globex", location="Global Remote", country_iso="US"),
                                            job("Engineer", "Initech", location="Anywhere in the World", country_iso="US"),
                                            job("Engineer", "Acme", location="Anywhere in the US", country_iso="US")])

    assert main(["find"]) == 0

    assert {(e["company"], e["location"]) for e in entries_of(root)} == {("Globex", "Global Remote"), ("Initech", "Anywhere in the World")}


def test_uk_means_gb_and_a_code_that_is_no_country_is_named(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, preferences="title_keywords: [Engineer]\n")
    published(tmp_path, monkeypatch, lever=[job("Engineer", "Globex", country_iso="GB", location="London")])

    assert ask(root, countries=["UK"]) == 0
    assert [e["company"] for e in entries_of(root)] == ["Globex"]

    capsys.readouterr()
    assert ask(root, countries=["GB", "EU"]) == 1
    assert "[FAIL] EU isn't a country's two-letter code" in capsys.readouterr().out


def test_a_blank_title_keyword_is_left_out(tmp_path, monkeypatch):
    root = repo(tmp_path, monkeypatch, preferences='title_keywords: [Engineer, ""]\n')
    published(tmp_path, monkeypatch, lever=[job("Engineer", "Globex"), job("Accountant", "Acme")])

    assert main(["find"]) == 0
    assert [e["company"] for e in entries_of(root)] == ["Globex"]
