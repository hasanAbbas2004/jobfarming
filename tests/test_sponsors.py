"""Whether an employer is on the UK's register of licensed visa sponsors, read from the
register gov.uk publishes. A name not found means unconfirmed, never "doesn't sponsor". Through the CLI."""

import json

from test_cli import repo

from jobfarming.tools import main

CONTENT = {"details": {"attachments": [
    {"url": "https://assets.publishing.service.gov.uk/media/x/notes.pdf", "content_type": "application/pdf"},
    {"url": "https://assets.publishing.service.gov.uk/media/x/2026-12-20_-_Worker_and_Temporary_Worker.csv", "content_type": "text/csv"}]}}
REGISTER = ('"Organisation Name","Town/City","County","Type & Rating","Route"\n'
            '"Globex Ltd","London","","Worker (A rating)","Skilled Worker"\n'
            '"Globex Ltd","London","","Worker (A rating)","Global Business Mobility: Senior or Specialist Worker"\n'
            '"Initech Limited","Leeds","West Yorkshire","Temporary Worker (A rating)","Creative Worker"\n')


def network(monkeypatch, asked):
    def answer(url, data=None, **limits):
        asked.append(url)
        if url.startswith("https://www.gov.uk/api/content/"):
            return 200, json.dumps(CONTENT).encode()
        if url.endswith(".csv"):
            return 200, REGISTER.encode("utf-8")
        return 404, b""
    monkeypatch.setattr("jobfarming.search.fetch._urlopen", answer)


def test_a_company_on_the_register_is_listed_with_its_routes_and_the_register_is_kept_for_a_week(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch)
    asked = []
    network(monkeypatch, asked)
    capsys.readouterr()

    assert main(["sponsor", "Globex"]) == 0
    out = capsys.readouterr().out
    assert "[LICENSED] Globex Ltd (London): Skilled Worker; Global Business Mobility: Senior or Specialist Worker" in out
    assert main(["sponsor", "Initech"]) == 0
    out = capsys.readouterr().out
    assert "[LICENSED] Initech Limited (Leeds): Creative Worker" in out and "not for Skilled Worker" in out
    assert len([u for u in asked if u.endswith(".csv")]) == 1
    assert (root / "data" / "cache" / "uk-sponsors.csv").exists()


def test_a_company_not_on_the_register_is_unconfirmed_never_a_no(tmp_path, monkeypatch, capsys):
    repo(tmp_path, monkeypatch)
    network(monkeypatch, [])
    capsys.readouterr()

    assert main(["sponsor", "Hooli"]) == 0
    assert "[UNCONFIRMED] Hooli isn't on the register under that name" in capsys.readouterr().out


def test_the_name_can_come_from_a_file_so_a_postings_text_never_reaches_a_shell(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch)
    network(monkeypatch, [])
    (root / "name.txt").write_text("Globex $(whoami)\n", encoding="utf-8")
    capsys.readouterr()

    assert main(["sponsor", "--company-file", "name.txt"]) == 0
    assert "[UNCONFIRMED] Globex $(whoami) isn't on the register" in capsys.readouterr().out


def test_an_answer_that_isnt_the_register_is_never_kept(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch)

    def answer(url, data=None, **limits):
        if url.startswith("https://www.gov.uk/api/content/"):
            return 200, json.dumps(CONTENT).encode()
        return 200, b"<html>Sign in to the wifi</html>"
    monkeypatch.setattr("jobfarming.search.fetch._urlopen", answer)
    capsys.readouterr()

    assert main(["sponsor", "Globex"]) == 1
    assert "[FAIL] gov.uk's register file isn't the list of sponsors it should be" in capsys.readouterr().out
    assert not (root / "data" / "cache" / "uk-sponsors.csv").exists()


def test_a_register_link_off_gov_uk_is_never_downloaded(tmp_path, monkeypatch, capsys):
    repo(tmp_path, monkeypatch)
    asked = []

    def answer(url, data=None, **limits):
        asked.append(url)
        if url.startswith("https://www.gov.uk/api/content/"):
            return 200, json.dumps({"details": {"attachments": [{"url": "https://evil.example/register.csv", "content_type": "text/csv"}]}}).encode()
        return 200, REGISTER.encode("utf-8")
    monkeypatch.setattr("jobfarming.search.fetch._urlopen", answer)
    capsys.readouterr()

    assert main(["sponsor", "Globex"]) == 1
    assert "no longer links a CSV" in capsys.readouterr().out
    assert not any("evil.example" in u for u in asked)
