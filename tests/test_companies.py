"""The companies jobfarming suggests tracking: `companies` and `add-companies`, through the CLI, and the shipped list itself."""

import json

import pytest
from ruamel.yaml import YAML
from test_cli import repo

from jobfarming.basics import one_line
from jobfarming.search import companies
from jobfarming.search.countries import COUNTRIES
from jobfarming.search.job_systems import find_board
from jobfarming.tools import main

LISTED = """name,board,kinds,countries
Globex,https://jobs.lever.co/globex,"engineering:US product:US,GB",US GB
Acme,https://acme.recruitee.com,sales:NL,NL
Initech,https://jobs.ashbyhq.com/initech,product:PK design,PK
Hooli,https://jobs.lever.co/hooli,product:US,US
"""


@pytest.fixture
def listed(tmp_path, monkeypatch):
    file = tmp_path / "companies.csv"
    file.write_text(LISTED, encoding="utf-8")
    monkeypatch.setattr(companies, "FILE", file)
    companies.suggested.cache_clear()
    yield
    companies.suggested.cache_clear()


def ask(root, command, request):
    (root / "ask.json").write_text(json.dumps(request), encoding="utf-8")
    return main([command, "--file", "ask.json"])


def shown(capsys):
    return [line[2:].split(" (")[0] for line in capsys.readouterr().out.splitlines() if line.startswith("- ")]


def tracked_names(root):
    return [c["name"] for c in YAML(typ="safe").load((root / "data" / "companies.yaml").read_text(encoding="utf-8")) or []]


def test_companies_lists_those_hiring_for_the_kind_and_country_asked_for(tmp_path, monkeypatch, capsys, listed):
    root = repo(tmp_path, monkeypatch)
    capsys.readouterr()

    assert ask(root, "companies", {"kinds": ["product"]}) == 0
    assert shown(capsys) == ["Globex", "Initech", "Hooli"]
    assert ask(root, "companies", {"kinds": ["product", "sales"], "countries": ["uk", "PK", "NL"]}) == 0
    out = capsys.readouterr().out
    assert "- Globex (product in GB, US; also engineering) https://jobs.lever.co/globex" in out and "Hooli" not in out and "Acme" in out
    assert main(["companies"]) == 0
    assert len(shown(capsys)) == 4


def test_picked_companies_are_tracked_together_and_no_longer_suggested(tmp_path, monkeypatch, capsys, listed):
    root = repo(tmp_path, monkeypatch)
    monkeypatch.setattr("jobfarming.search.fetch._urlopen", lambda *a, **k: pytest.fail("a scan reads the boards, not this"))
    capsys.readouterr()

    assert ask(root, "add-companies", ["https://jobs.lever.co/globex", "https://acme.recruitee.com/"]) == 0
    assert "[OK] Tracking 2 more companies: Globex, Acme." in capsys.readouterr().out
    assert tracked_names(root) == ["Globex", "Acme"]

    assert main(["companies"]) == 0
    assert shown(capsys) == ["Initech", "Hooli"]
    assert ask(root, "add-companies", ["https://jobs.lever.co/globex", "https://jobs.lever.co/hooli"]) == 0
    out = capsys.readouterr().out
    assert "[OK] Tracking 1 more company: Hooli." in out and "1 was tracked already" in out
    assert tracked_names(root) == ["Globex", "Acme", "Hooli"]


def test_tracking_picked_companies_keeps_the_files_comments_and_entries(tmp_path, monkeypatch, listed):
    root = repo(tmp_path, monkeypatch)
    file = root / "data" / "companies.yaml"
    mine = "# My shortlist\n- {name: Umbrella, board: https://jobs.lever.co/umbrella}  # ask Dana first\n"
    file.write_text(mine, encoding="utf-8")

    assert ask(root, "add-companies", ["https://jobs.lever.co/globex"]) == 0
    assert file.read_text(encoding="utf-8").startswith(mine)
    assert tracked_names(root) == ["Umbrella", "Globex"]


def test_a_long_list_shows_fifty_and_counts_the_rest(tmp_path, monkeypatch, capsys, listed):
    repo(tmp_path, monkeypatch)
    companies.FILE.write_text("name,board,kinds,countries\n" + "".join(f"Co{n},https://jobs.lever.co/co{n},sales,US\n" for n in range(60)), encoding="utf-8")
    capsys.readouterr()

    assert main(["companies"]) == 0
    out = capsys.readouterr().out
    assert out.count("\n- ") + out.startswith("- ") == 50 and "10 more fit" in out


def test_nothing_that_fits_is_said_with_what_to_do(tmp_path, monkeypatch, capsys, listed):
    root = repo(tmp_path, monkeypatch)
    capsys.readouterr()

    assert ask(root, "companies", {"kinds": ["legal"]}) == 0
    assert "No company on the list" in capsys.readouterr().out


@pytest.mark.parametrize(("command", "request_", "said"), [
    ("companies", {"kinds": ["plumbing"]}, "product, engineering"), ("companies", {"countries": ["Germany"]}, "two-letter"), ("companies", ["product"], "JSON"),
    ("companies", {"countries": ["EU"]}, "EU isn't a country's"), ("add-companies", [], "JSON list"), ("add-companies", {"a": 1}, "JSON list"),
    ("add-companies", ["https://jobs.lever.co/unknown"], "add-company"), ("add-companies", ["nonsense"], "add-company"),
    ("add-companies", [f"https://jobs.lever.co/co{n}" for n in range(101)], "at most 100")])
def test_a_request_that_cant_be_followed_says_why_and_tracks_nothing(tmp_path, monkeypatch, capsys, listed, command, request_, said):
    root = repo(tmp_path, monkeypatch)
    capsys.readouterr()

    assert ask(root, command, request_) == 1
    out = capsys.readouterr().out
    assert "[FAIL]" in out and said in out
    assert not (root / "data" / "companies.yaml").exists() or not tracked_names(root)


def test_the_shipped_list_holds_boards_jobfarming_reads_each_once():
    companies.suggested.cache_clear()
    all_of_them = companies.suggested()

    assert len(all_of_them) >= 500
    assert not [c.name for c in all_of_them if "personio" in c.name or c.name.casefold() == "jobs" or "VAT" in c.name]
    assert {code for c in all_of_them for code in c.countries} <= COUNTRIES.keys()
    assert all(set(where) <= set(c.countries) for c in all_of_them for where in c.kinds.values())
    for company in all_of_them:
        found = find_board(company.board)
        assert found and found[1].name and found[1].link == company.board, company
        assert company.name and company.name == one_line(company.name) and set(company.kinds) <= set(companies.KINDS), company
        assert all(len(code) == 2 and code.isupper() for code in company.countries), company
    assert len({company.board.lower() for company in all_of_them}) == len(all_of_them)


def test_the_next_companies_can_be_asked_for_and_blocked_ones_are_never_suggested(tmp_path, monkeypatch, capsys, listed):
    root = repo(tmp_path, monkeypatch, preferences="blocked_companies:\n  - {name: Co3 Inc, reason: Not for me}\n")
    companies.FILE.write_text("name,board,kinds,countries\n" + "".join(f"Co{n},https://jobs.lever.co/co{n},sales,US\n" for n in range(60)), encoding="utf-8")
    capsys.readouterr()

    assert main(["companies"]) == 0
    out = capsys.readouterr().out
    assert "Co3 " not in out and '9 more fit. For the next ones, add "skip": 50 to the request.' in out
    assert ask(root, "companies", {"kinds": ["sales"], "skip": 50}) == 0
    assert shown(capsys) == [f"Co{n}" for n in range(51, 60)]
    assert ask(root, "companies", {"skip": -1}) == 1


@pytest.mark.parametrize(("title", "kind"), [("VP, Product", "product"), ("VP Product", "product"), ("Senior Product Managers", "product"),
    ("Staff Engineer, Payments", "engineering"), ("C++ Engineer", "engineering"), ("Accounts Payable Clerk", "finance"), ("Data Analysts", "data")])
def test_a_title_written_another_common_way_counts_as_its_kind(title, kind):
    assert companies.KINDS[kind].search(title)


def test_a_company_hiring_in_many_countries_shows_a_few_and_is_found_by_any(tmp_path, monkeypatch, capsys, listed):
    root = repo(tmp_path, monkeypatch)
    companies.FILE.write_text("name,board,kinds,countries\nGlobex,https://jobs.lever.co/globex,sales,US GB DE FR ES IT NL PL PT SE PK\n", encoding="utf-8")
    capsys.readouterr()

    assert ask(root, "companies", {"countries": ["PK"]}) == 0
    assert "- Globex (sales; PK, US, GB, DE, FR, ES, IT, NL and 3 more) https" in capsys.readouterr().out


def test_a_company_with_the_kind_in_one_country_and_other_jobs_in_another_doesnt_fit(tmp_path, monkeypatch, capsys, listed):
    root = repo(tmp_path, monkeypatch)
    capsys.readouterr()

    assert ask(root, "companies", {"kinds": ["engineering"], "countries": ["GB"]}) == 0  # Globex has engineers in the US only
    assert "No company on the list" in capsys.readouterr().out
    assert ask(root, "companies", {"kinds": ["engineering", "product"], "countries": ["GB"]}) == 0
    assert "- Globex (product in GB, US; also engineering) https" in capsys.readouterr().out


def test_tracking_some_companies_doesnt_hide_any_of_the_next_ones(tmp_path, monkeypatch, capsys, listed):
    root = repo(tmp_path, monkeypatch)
    companies.FILE.write_text("name,board,kinds,countries\n" + "".join(f"Co{n},https://jobs.lever.co/co{n},sales:US,US\n" for n in range(70)), encoding="utf-8")
    assert ask(root, "add-companies", [f"https://jobs.lever.co/co{n}" for n in (3, 55)]) == 0
    capsys.readouterr()

    assert main(["companies"]) == 0
    out = capsys.readouterr().out
    assert '18 more fit. For the next ones, add "skip": 51 to the request.' in out  # Co0 to Co50, without Co3
    assert ask(root, "add-companies", [f"https://jobs.lever.co/co{n}" for n in range(10, 20)]) == 0
    capsys.readouterr()
    assert ask(root, "companies", {"skip": 51}) == 0
    assert shown(capsys) == [f"Co{n}" for n in range(51, 70) if n != 55]


def test_a_blocked_company_isnt_tracked_by_its_link_either(tmp_path, monkeypatch, capsys, listed):
    root = repo(tmp_path, monkeypatch, preferences="blocked_companies:\n  - {name: Globex Inc, reason: Not for me}\n")
    capsys.readouterr()

    assert ask(root, "add-companies", ["https://jobs.lever.co/globex", "https://jobs.lever.co/hooli"]) == 0

    out = capsys.readouterr().out
    assert "[LEFT] Globex: you blocked it (Not for me)" in out and "blocked_companies" in out
    assert tracked_names(root) == ["Hooli"]


def test_a_hundred_companies_can_be_tracked_at_once(tmp_path, monkeypatch, capsys, listed):
    root = repo(tmp_path, monkeypatch)
    companies.FILE.write_text("name,board,kinds,countries\n" + "".join(f"Co{n},https://jobs.lever.co/co{n},sales:US,US\n" for n in range(100)), encoding="utf-8")

    assert ask(root, "add-companies", [f"https://jobs.lever.co/co{n}" for n in range(100)]) == 0
    assert len(tracked_names(root)) == 100
