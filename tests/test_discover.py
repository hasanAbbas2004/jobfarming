"""Finding a company's job board from its name, on the job systems jobfarming reads. Through the CLI."""

import pytest
from test_cli import repo
from test_scan import saved

from jobfarming.tools import main


@pytest.fixture(autouse=True)
def no_pauses(monkeypatch):
    """Discover pauses a second between two requests to one job system: not in a test."""
    monkeypatch.setattr("time.sleep", lambda seconds: None)


def test_discover_finds_a_companys_board_by_its_name_and_saves_nothing(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch)
    asked = []

    def answer(url, data=None, **limits):
        asked.append(url)
        if url.startswith("https://boards-api.greenhouse.io/v1/boards/globexcorp/"):
            return saved("greenhouse-board.json")
        return 404, b""

    monkeypatch.setattr("jobfarming.search.fetch._urlopen", answer)
    capsys.readouterr()

    assert main(["discover", "Globex Corp"]) == 0
    out = capsys.readouterr().out
    assert "[FOUND] Greenhouse: https://job-boards.greenhouse.io/globexcorp (" in out
    assert not (root / "data" / "companies.yaml").exists() or "globexcorp" not in (root / "data" / "companies.yaml").read_text(encoding="utf-8")
    assert any("ashbyhq.com" in u and "globex-corp" in u for u in asked) and any("lever.co" in u for u in asked)


def test_discover_says_where_to_look_when_no_board_is_found(tmp_path, monkeypatch, capsys):
    repo(tmp_path, monkeypatch)
    monkeypatch.setattr("jobfarming.search.fetch._urlopen", lambda url, data=None, **limits: (404, b""))
    capsys.readouterr()

    assert main(["discover", "Globex"]) == 1
    assert "[NONE] Found no board for Globex" in capsys.readouterr().out


def test_discover_takes_the_name_from_a_file(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch)
    monkeypatch.setattr("jobfarming.search.fetch._urlopen", lambda url, data=None, **limits: (404, b""))
    (root / "name.txt").write_text("Globex `id`\n", encoding="utf-8")
    capsys.readouterr()

    assert main(["discover", "--company-file", "name.txt"]) == 1
    assert "[NONE] Found no board for Globex `id`" in capsys.readouterr().out


def test_discover_paces_its_requests_and_says_when_a_system_is_busy(tmp_path, monkeypatch, capsys):
    repo(tmp_path, monkeypatch)
    waits = []
    monkeypatch.setattr("time.sleep", waits.append)

    def answer(url, data=None, **limits):
        return (429, b"") if "greenhouse.io" in url else (404, b"")
    monkeypatch.setattr("jobfarming.search.fetch._urlopen", answer)
    capsys.readouterr()

    assert main(["discover", "Globex Corp"]) == 1
    out = capsys.readouterr().out
    assert "[BUSY] Greenhouse is being asked too often just now: run discover again in a few minutes." in out
    assert 1.0 in waits  # a second between two names asked of one job system


def test_a_board_with_no_postings_doesnt_count_since_some_systems_answer_for_any_name(tmp_path, monkeypatch, capsys):
    repo(tmp_path, monkeypatch)

    def answer(url, data=None, **limits):
        if "ashbyhq.com" in url:
            return 200, b'{"jobs": []}'
        return 404, b""
    monkeypatch.setattr("jobfarming.search.fetch._urlopen", answer)
    capsys.readouterr()

    assert main(["discover", "Globex"]) == 1
    assert "[FOUND]" not in capsys.readouterr().out
