"""Finding jobs at companies nobody tracks yet: `jobfarming find`, through the CLI. The public job list is a folder of small
Parquet files here, read by the real DuckDB, so only the network is left out."""

import json
import shutil
import time
from datetime import date, timedelta

import duckdb
from test_cli import repo
from test_scan import pipeline as entries_of

from jobfarming.jobs import add_job
from jobfarming.search import find, public_list
from jobfarming.search.scan import scan
from jobfarming.tools import main

COLUMNS = {"title": "VARCHAR", "company": "VARCHAR", "location": "VARCHAR", "country_iso": "VARCHAR", "is_remote": "BOOLEAN",
           "workplace_type": "VARCHAR", "posted_at": "VARCHAR", "url": "VARCHAR", "is_stale": "BOOLEAN"}


def ago(days):
    return (date.today() - timedelta(days=days)).isoformat() + "T09:00:00+00:00"


def job(title, company, n=1, **more):
    return {"title": title, "company": company, "location": "Berlin", "country_iso": "DE", "is_remote": False, "workplace_type": None,
            "posted_at": ago(2), "url": f"https://jobs.lever.co/{company.lower()}/{n}", "is_stale": False} | more


def published(tmp_path, monkeypatch, companies=(), **systems):
    """The public job list, holding these jobs for each system named and none for the others, and these companies, each
    (system, name, link, open jobs)."""
    source = tmp_path / "public-list"
    source.mkdir(exist_ok=True)
    db = duckdb.connect()

    def write(rows, file):
        db.execute(f"create or replace table jobs ({', '.join(f'{name} {kind}' for name, kind in COLUMNS.items())})")
        for row in rows:
            db.execute(f"insert into jobs values ({', '.join('?' * len(COLUMNS))})", [row[name] for name in COLUMNS])
        db.execute(f"copy jobs to '{file.as_posix()}' (format parquet)")

    write([], source / "none.parquet")
    for system in public_list.SYSTEMS:
        (source / system).mkdir(exist_ok=True)
        if system in systems:
            write(systems[system], source / system / "jobs.parquet")
        else:
            shutil.copyfile(source / "none.parquet", source / system / "jobs.parquet")
    db.execute("create table companies (ats varchar, name varchar, url varchar, jobs bigint)")
    for company in companies:
        db.execute("insert into companies values (?, ?, ?, ?)", company)
    db.execute(f"copy (select ats, name, url from companies) to '{(source / 'companies.parquet').as_posix()}' (format parquet)")
    db.execute(f"copy companies to '{(source / 'tenant_status.parquet').as_posix()}' (format parquet)")
    monkeypatch.setattr(public_list, "SOURCE", source.as_posix() + "/")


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

    assert "1 more was ruled out by your search filters: 1 by" in capsys.readouterr().out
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
    monkeypatch.setattr(public_list, "SOURCE", (tmp_path / "nowhere").as_posix() + "/")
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
    assert "1 more was ruled out by your search filters: 1 by" in capsys.readouterr().out  # Acme's role, once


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


def test_a_title_asked_for_brings_back_a_job_a_scan_skipped_only_for_its_title(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, preferences="title_keywords: [Product Manager]\n")
    track_globex(root)
    scan(root, lever_board(("1", "Product Owner", "Berlin")), wait=lambda s: None)
    with (root / "data" / "pipeline.yaml").open("a", encoding="utf-8") as file:
        file.write("- {url: https://jobs.lever.co/hooli/1, company: Hooli, role: Product Owner, found: 2026-12-01, filter: skipped, reason: not them}\n")
    published(tmp_path, monkeypatch, lever=[job("Product Owner", company) for company in ("Globex", "Hooli", "Acme")])
    capsys.readouterr()

    assert ask(root, titles=["Product Owner"]) == 0

    out = capsys.readouterr().out
    assert "[PASSES NOW] Globex: Product Owner" in out and "[NEW] Acme: Product Owner" in out and "Hooli" not in out
    assert {e["company"]: e["filter"] for e in entries_of(root)} == {"Globex": "passed", "Hooli": "skipped", "Acme": "passed"}
    scan(root, lever_board(("1", "Product Owner", "Berlin")), wait=lambda s: None)  # and it stays
    assert next(e["filter"] for e in entries_of(root) if e["company"] == "Globex") == "passed"
    capsys.readouterr()
    assert main(["matches"]) == 0
    assert "Globex: Product Owner" in capsys.readouterr().out


def test_a_remote_job_open_worldwide_fits_any_country_asked_for(tmp_path, monkeypatch):
    root = repo(tmp_path, monkeypatch, preferences="title_keywords: [Engineer]\n")
    published(tmp_path, monkeypatch, lever=[job("Engineer", "Globex", location="Anywhere in the World", country_iso="US", is_remote=True),
                                            job("Engineer", "Initech", location="Remote - Worldwide", country_iso="US"),
                                            job("Engineer", "Hooli", location="Anywhere", country_iso="US", is_remote=True),
                                            job("Engineer", "Acme", location="Anywhere in the US", country_iso="US", is_remote=True)])

    assert ask(root, remote=True, countries=["PK"]) == 0
    assert {e["company"] for e in entries_of(root)} == {"Globex", "Initech", "Hooli"}


def test_the_edges_of_a_search(tmp_path, monkeypatch):
    root = repo(tmp_path, monkeypatch)
    published(tmp_path, monkeypatch, lever=[job("Intern", "Lastday", country_iso="GB", posted_at=ago(30)), job("Intern", "Dayolder", country_iso="GB", posted_at=ago(31)),
                                            job("Intern", "Nocountry", country_iso=None), job("International Lead", "Startsso", country_iso="GB"),
                                            job("Paintern", "Midword", country_iso="GB")])

    assert ask(root, titles=["Intern"], countries=["GB"]) == 0
    # A title matches from the start of a word, as title_keywords do, never from its middle.
    assert {e["company"] for e in entries_of(root)} == {"Lastday", "Startsso"}


def test_jobs_seen_or_saved_before_dont_take_the_place_of_new_ones(tmp_path, monkeypatch):
    root = repo(tmp_path, monkeypatch)
    published(tmp_path, monkeypatch, lever=[*(job("Engineer", f"Seen{n}", posted_at=ago(1)) for n in range(50)),
                                            *(job("Engineer", f"Saved{n}", posted_at=ago(1)) for n in range(50)), job("Engineer", "Older", posted_at=ago(9))])
    (root / "data" / "seen.txt").write_text("".join(f"https://jobs.lever.co/seen{n}/1\n" for n in range(50)), encoding="utf-8")
    for n in range(50):
        add_job(root, f"Saved{n}", "Engineer", "A job.")

    assert ask(root, titles=["Engineer"]) == 0
    assert [e["company"] for e in entries_of(root)] == ["Older"]


def test_a_system_that_takes_too_long_is_named_and_the_rest_are_kept(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch)
    published(tmp_path, monkeypatch, lever=[job("Engineer", "Globex")])
    monkeypatch.setattr(find, "LONGEST_SECONDS", 8)
    listed = find._listed
    published_ashby = tmp_path / "public-list" / "ashby" / "jobs.parquet"
    db = duckdb.connect()
    published_ashby.unlink()
    db.execute(f"copy (select 'Engineer' as title, 'Slow' as company, 'Berlin' as location, 'DE' as country_iso, false as is_remote, null::varchar as workplace_type, "
               f"'{ago(2)}' as posted_at, 'https://jobs.ashbyhq.com/slow/1' as url, false as is_stale) to '{published_ashby.as_posix()}' (format parquet)")

    def slow(system, row):
        if row[1] == "Slow":
            time.sleep(12)
        return listed(system, row)
    monkeypatch.setattr(find, "_listed", slow)
    capsys.readouterr()

    assert ask(root, titles=["Engineer"]) == 0

    out = capsys.readouterr().out
    assert "[NOTE] Ashby couldn't be searched this time" in out
    assert [e["company"] for e in entries_of(root)] == ["Globex"]


SKIPPED_FOR_ITS_TITLE = "The title has none of your title keywords."


def in_pipeline(root, *entries):
    lines = [json.dumps({"role": "Product Owner", "found": "2026-12-01", "filter": "skipped", "reason": SKIPPED_FOR_ITS_TITLE} | e) for e in entries]
    (root / "data" / "pipeline.yaml").write_text("".join(f"- {line}\n" for line in lines), encoding="utf-8")


def test_the_same_role_in_another_place_is_added_and_the_one_skipped_there_stays_skipped(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, preferences="title_keywords: [Product Manager]\n")
    in_pipeline(root, {"company": "Globex", "url": "https://jobs.lever.co/globex/1", "location": "Berlin"})
    published(tmp_path, monkeypatch, lever=[job("Product Owner", "Globex", 1), job("Product Owner", "Globex", 2, location="London", country_iso="GB")])
    capsys.readouterr()

    assert ask(root, titles=["Product Owner"], countries=["GB"]) == 0

    assert "[NEW] Globex: Product Owner (London, United Kingdom) https://jobs.lever.co/globex/2" in capsys.readouterr().out
    assert [(e["url"][-1], e["filter"]) for e in entries_of(root)] == [("1", "skipped"), ("2", "passed")]


def test_a_job_from_a_feed_brought_back_for_its_title_still_meets_the_other_filters(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, preferences="title_keywords: [Product Manager]\nmax_years_required: 2\n")
    link = "https://jobs.lever.co/globex/6ed76ce8-4156-4b60-b120-403538bd66cd"
    in_pipeline(root, {"company": "Globex", "url": link, "via": "Himalayas"})
    published(tmp_path, monkeypatch, lever=[job("Product Owner", "Globex", url=link)])
    assert ask(root, titles=["Product Owner"]) == 0
    assert [(e["filter"], e["via"]) for e in entries_of(root)] == [("passed", "Himalayas")]
    posting = {"id": link[-36:], "text": "Product Owner", "hostedUrl": link, "categories": {}, "lists": [], "additional": "", "additionalPlain": "",
               "description": "<p>Must have 10+ years of experience.</p>", "descriptionPlain": "Must have 10+ years of experience."}
    monkeypatch.setattr("jobfarming.search.fetch._urlopen", lambda *a, **k: (200, json.dumps(posting).encode()))
    (root / "picks.json").write_text(json.dumps([link]), encoding="utf-8")
    capsys.readouterr()

    assert main(["add-jobs", "--file", "picks.json"]) == 0
    assert "[SKIP] Globex: Product Owner" in capsys.readouterr().out


def test_a_job_saved_without_its_link_isnt_brought_back(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, preferences="title_keywords: [Product Manager]\n")
    in_pipeline(root, {"company": "Globex", "url": "https://jobs.lever.co/globex/1"})
    add_job(root, "Globex", "Product Owner", "A job.")
    published(tmp_path, monkeypatch, lever=[job("Product Owner", "Globex")])
    capsys.readouterr()

    assert ask(root, titles=["Product Owner"]) == 0
    assert "Globex" not in capsys.readouterr().out and entries_of(root)[0]["filter"] == "skipped"


def test_fifty_at_a_time_counts_those_brought_back(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, preferences="title_keywords: [Product Manager]\n")
    in_pipeline(root, *({"company": f"Old{n}", "url": f"https://jobs.lever.co/old{n}/1"} for n in range(45)))
    published(tmp_path, monkeypatch, lever=[job("Product Owner", f"{kind}{n}") for kind in ("Old", "New") for n in range(45)])
    capsys.readouterr()

    assert ask(root, titles=["Product Owner"]) == 0

    out = capsys.readouterr().out
    assert out.count("[PASSES NOW]") + out.count("[NEW]") == 50 and "40 more match" in out
    assert ask(root, titles=["Product Owner"]) == 0
    assert sum(e["filter"] == "passed" for e in entries_of(root)) == 90


def test_global_in_a_place_that_names_another_country_isnt_worldwide(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, preferences="title_keywords: [Engineer]\n")
    places = ["US - Anywhere", "Remote US, Anywhere", "Remote - US (Global team)", "Remote, Global Business Center, Dallas", "Global, Remote", "Remote (Worldwide)"]
    published(tmp_path, monkeypatch, lever=[job("Engineer", f"Co{n}", location=place, country_iso="US", is_remote=True) for n, place in enumerate(places)])

    assert ask(root, remote=True, countries=["PK"]) == 0
    assert {e["company"] for e in entries_of(root)} == {"Co4", "Co5"}


def test_a_job_a_scan_skipped_for_its_text_too_isnt_brought_back(tmp_path, monkeypatch):
    root = repo(tmp_path, monkeypatch, preferences="title_keywords: [Product Manager]\nmax_years_required: 2\n")
    years = "The job asks for 8+ years of experience; your limit is 2."
    in_pipeline(root, {"company": "Globex", "url": "https://jobs.lever.co/globex/1", "reason": years},
                {"company": "Acme", "url": "https://jobs.lever.co/acme/1", "reason": f"{years} {SKIPPED_FOR_ITS_TITLE}"})
    published(tmp_path, monkeypatch, lever=[job("Product Owner", "Globex"), job("Product Owner", "Acme")])

    assert ask(root, titles=["Product Owner"]) == 0
    assert {e["filter"] for e in entries_of(root)} == {"skipped"}


REGIONS = "title_keywords: [Product Manager]\nremote_regions: [Pakistan]\nonly_remote_regions: true\n"


def test_a_country_asked_for_wins_over_the_remote_regions_and_stays_asked_for(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, preferences=REGIONS)
    published(tmp_path, monkeypatch, lever=[job("Product Manager", "Globex", location="Leeds", country_iso="GB"),
                                            job("Product Manager", "Acme", location="Remote, US", country_iso="GB", is_remote=True)])
    assert ask(root, countries=["GB"]) == 0
    out = capsys.readouterr().out
    assert "[NEW] Globex: Product Manager (Leeds, United Kingdom)" in out
    entry = next(e for e in entries_of(root) if e["company"] == "Globex")
    assert entry["asked_in"] == "United Kingdom"
    assert main(["matches"]) == 0
    assert "Globex: Product Manager" in capsys.readouterr().out


def test_a_job_skipped_for_its_place_is_brought_back_when_its_country_is_asked_for(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, preferences=REGIONS)
    (root / "data" / "pipeline.yaml").write_text(
        "- url: https://jobs.lever.co/globex/1\n  company: Globex\n  role: Product Manager\n  location: Leeds, United Kingdom\n  found: 2026-12-01\n"
        "  filter: skipped\n  reason: The posting's location, Leeds, United Kingdom, names none of your remote regions.\n", encoding="utf-8")
    published(tmp_path, monkeypatch, lever=[job("Product Manager", "Globex", location="Leeds", country_iso="GB")])
    assert ask(root, countries=["GB"]) == 0
    assert "[PASSES NOW] Globex: Product Manager" in capsys.readouterr().out
    entry = entries_of(root)[0]
    assert (entry["filter"], entry["asked_in"], "asked_for" in entry) == ("passed", "United Kingdom", False)


def test_the_filters_that_ruled_jobs_out_are_named(tmp_path, monkeypatch, capsys):
    repo(tmp_path, monkeypatch, preferences=REGIONS + "blocked_companies: [{name: Acme, reason: No}]\n")
    published(tmp_path, monkeypatch, lever=[job("Product Manager", "Globex"), job("Product Manager", "Initech"), job("Product Manager", "Acme")])
    assert main(["find"]) == 0
    assert "3 more were ruled out by your search filters: 2 by their place (remote_regions), 1 by their company (blocked_companies)." in capsys.readouterr().out


def test_jobs_where_the_user_can_work_come_first_and_those_that_dont_say_where_last(tmp_path, monkeypatch, capsys):
    repo(tmp_path, monkeypatch, preferences="title_keywords: [Product Manager]\nremote_regions: [Pakistan]\n")
    published(tmp_path, monkeypatch, lever=[
        job("Product Manager", "Blank", location=None, country_iso=None, posted_at=ago(1)), job("Product Manager", "Remotely", location="Remote", country_iso=None, posted_at=ago(1)),
        job("Product Manager", "Berliner", posted_at=ago(2)), job("Product Manager", "Karachi", location="Karachi", country_iso="PK", posted_at=None)])
    assert main(["find"]) == 0
    out = capsys.readouterr().out
    assert [line.split()[1].rstrip(":") for line in out.splitlines() if line.startswith("[NEW]")] == ["Karachi", "Berliner", "Blank", "Remotely"]
    assert "[NEW] Blank: Product Manager (no location given)" in out
    assert "[NOTE] 1 of these has no date on the list, so it may be older than 30 days." in out


def test_a_title_no_open_job_has_says_so(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch)
    published(tmp_path, monkeypatch, lever=[job("Accountant", "Acme")])
    assert ask(root, titles=["Dragon Tamer"], countries=["GB"]) == 0
    assert "No open job on the list matches Dragon Tamer there. Try other names for the title, more countries." in capsys.readouterr().out


def test_a_request_with_a_part_find_doesnt_take_names_it(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch)
    assert ask(root, titles=["PM"], country="GB") == 1
    assert "What's wrong: it takes no country." in capsys.readouterr().out


def test_one_company_with_many_jobs_doesnt_fill_the_answer(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch)
    published(tmp_path, monkeypatch, lever=[*(job(f"Engineer {n}", "Globex", n, posted_at=ago(1)) for n in range(5)), job("Engineer", "Acme", posted_at=ago(9))])
    assert ask(root, titles=["Engineer"]) == 0
    assert [line.split()[1] for line in capsys.readouterr().out.splitlines() if line.startswith("[NEW]")] == ["Globex:"] * 3 + ["Acme:"] + ["Globex:"] * 2


def test_a_blocked_location_in_a_country_asked_for_is_still_ruled_out(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, preferences=REGIONS + "blocked_locations: [Berlin]\n")
    published(tmp_path, monkeypatch, lever=[job("Product Manager", "Globex"), job("Product Manager", "Acme", location="Bonn")])
    assert ask(root, countries=["DE"]) == 0
    assert "ruled out by your search filters: 1 by their place (blocked_locations)" in capsys.readouterr().out
    assert [e["company"] for e in entries_of(root)] == ["Acme"]
