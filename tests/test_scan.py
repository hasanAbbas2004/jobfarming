"""The discovery scan: reading a tracked company's job board, and scanning every tracked board into the pipeline.

Board answers are saved responses (tests/fixtures/scan/) passed in through `opener`, the network seam."""

import json
from datetime import date
from pathlib import Path

import pytest
from ruamel.yaml import YAML

from jobfarming.jobs import add_job
from jobfarming.scan import Board, BoardFailure, ScanError, read_board, scan

FIXTURES = Path(__file__).parent / "fixtures" / "scan"


def answering(*answers):
    """An opener that gives each request the next (status, body), and records the URLs asked for."""
    queue, asked = list(answers), []

    def opener(url: str) -> tuple[int, bytes]:
        asked.append(url)
        answer = queue.pop(0) if len(queue) > 1 else queue[0]
        if isinstance(answer, Exception):
            raise answer
        return answer

    opener.asked = asked
    return opener


def saved(name: str, status: int = 200) -> tuple[int, bytes]:
    return status, (FIXTURES / name).read_bytes()


def test_a_greenhouse_board_gives_each_posting_with_its_link_role_company_location_and_text():
    opener = answering(saved("greenhouse-board.json"))

    board = read_board("https://job-boards.greenhouse.io/canonical", opener)

    assert opener.asked == ["https://boards-api.greenhouse.io/v1/boards/canonical/jobs?content=true"]
    assert isinstance(board, Board)
    assert [(p.url, p.role, p.company, p.location) for p in board.postings] == [
        ("https://job-boards.greenhouse.io/canonical/jobs/5861481", "Junior Project Manager", "Canonical",
         "Home Based - Americas; Home Based - APAC"),
        ("https://job-boards.greenhouse.io/canonical/jobs/5900001", "Senior Data Engineer", "Canonical", "Remote - EMEA"),
    ]
    assert "8+ years of experience in data engineering" in board.postings[1].description
    assert board.link == "https://job-boards.greenhouse.io/canonical"
    assert not isinstance(board, BoardFailure)


def test_a_lever_board_gives_each_posting_with_its_link_role_and_location():
    opener = answering(saved("lever-board.json"))

    board = read_board("jobs.lever.co/palantir/", opener)

    assert opener.asked == ["https://api.lever.co/v0/postings/palantir?mode=json"]
    assert board.link == "https://jobs.lever.co/palantir"
    assert [(p.url, p.role, p.company, p.location) for p in board.postings] == [
        ("https://jobs.lever.co/palantir/6ed76ce8-4156-4b60-b120-403538bd66cd", "Administrative Business Partner", None, "Singapore, Singapore"),
        ("https://jobs.lever.co/palantir/0b7c1d52-1111-4a7e-9a2b-5f0e2c3d4e5f", "Program Manager, Partnerships", None, "Singapore, Singapore"),
    ]
    assert "At least three years" in board.postings[0].description


def test_an_ashby_board_gives_its_listed_postings_only():
    board_json = json.loads((FIXTURES / "ashby-board.json").read_text(encoding="utf-8"))
    board_json["jobs"][1]["isListed"] = False
    opener = answering((200, json.dumps(board_json).encode()))

    board = read_board("https://jobs.ashbyhq.com/Ashby/7458d4e9-da2e-47bd-98cb-adfda43d42b2", opener)

    assert opener.asked == ["https://api.ashbyhq.com/posting-api/job-board/Ashby"]
    assert board.link == "https://jobs.ashbyhq.com/Ashby"
    assert [(p.url, p.role, p.company, p.location) for p in board.postings] == [
        ("https://jobs.ashbyhq.com/Ashby/7458d4e9-da2e-47bd-98cb-adfda43d42b2", "Engineering Manager - EU", None, "Remote - European Union"),
    ]


@pytest.mark.parametrize("link, answer, message", [
    ("https://acme.example/careers", (200, b"{}"),
     "`https://acme.example/careers` isn't a Greenhouse, Ashby or Lever job board. Give the link of the company's list of jobs, like "
     "https://job-boards.greenhouse.io/acme, https://jobs.ashbyhq.com/acme or https://jobs.lever.co/acme."),
    ("https://job-boards.greenhouse.io/nobody", (404, b""),
     "Greenhouse has no board called `nobody` (HTTP 404). Open the company's careers page, follow it to its list of jobs, and use that link."),
    ("https://jobs.lever.co/nobody", (404, b""),
     "Lever has no board called `nobody` (HTTP 404). Open the company's careers page, follow it to its list of jobs, and use that link."),
    ("https://jobs.ashbyhq.com/nobody", (404, b""),
     "Ashby has no public board called `nobody` (HTTP 404). Open the company's careers page, follow it to its list of jobs, and use that link."),
    ("https://jobs.lever.co/acme", (503, b""), "Lever answered HTTP 503 instead of the board. Run this again later."),
    ("https://jobs.lever.co/acme", OSError("timed out"), "Couldn't reach Lever (timed out). Check the internet connection, then run this again."),
    ("https://jobs.lever.co/acme", (200, b"<html>busy</html>"),
     "Lever's answer isn't a job board jobfarming can read. Open the link in a browser: if it lists jobs, the board's format has changed."),
    ("https://jobs.lever.co/acme", (200, b'{"jobs": "none"}'),
     "Lever's answer isn't a job board jobfarming can read. Open the link in a browser: if it lists jobs, the board's format has changed."),
])
def test_a_board_that_cant_be_read_says_why_and_how_to_fix_it(link, answer, message):
    board = read_board(link, answering(answer))

    assert board == BoardFailure(message)


def test_a_closed_blank_or_oddly_linked_posting_is_left_out_and_the_rest_of_the_board_still_reads():
    board_json = json.loads((FIXTURES / "greenhouse-board.json").read_text(encoding="utf-8"))
    good = board_json["jobs"][1]
    board_json["jobs"] = [
        {**good, "id": 1, "application_deadline": "2020-01-01T00:00:00Z"},
        {**good, "id": 2, "title": "  "},
        {**good, "id": 3, "absolute_url": "javascript:alert(1)"},
        {**good, "id": 4, "absolute_url": "https://evil.example/canonical/jobs/4"},
        good,
    ]

    board = read_board("https://job-boards.greenhouse.io/canonical", answering((200, json.dumps(board_json).encode())))

    assert [p.url for p in board.postings] == ["https://job-boards.greenhouse.io/canonical/jobs/5900001"]


def tracked(root: Path, companies: str, preferences: str | None = None) -> Path:
    """A data folder tracking the given companies (companies.yaml text), with preferences if given."""
    (root / "data" / "profile").mkdir(parents=True, exist_ok=True)
    (root / "data" / "companies.yaml").write_text(companies, encoding="utf-8")
    if preferences is not None:
        (root / "data" / "profile" / "preferences.yaml").write_text(preferences, encoding="utf-8")
    return root


CANONICAL = "- name: Canonical\n  board: https://job-boards.greenhouse.io/canonical\n"
TODAY = date(2026, 12, 17)


def pipeline(root: Path) -> list[dict]:
    return YAML(typ="safe").load((root / "data" / "pipeline.yaml").read_text(encoding="utf-8"))


def test_a_scan_adds_each_new_posting_to_the_pipeline(tmp_path):
    root = tracked(tmp_path, CANONICAL)

    report = scan(root, answering(saved("greenhouse-board.json")), wait=lambda s: None, today=TODAY)

    assert pipeline(root) == [
        {"url": "https://job-boards.greenhouse.io/canonical/jobs/5861481", "company": "Canonical", "role": "Junior Project Manager",
         "location": "Home Based - Americas; Home Based - APAC", "found": "2026-12-17", "filter": "passed"},
        {"url": "https://job-boards.greenhouse.io/canonical/jobs/5900001", "company": "Canonical", "role": "Senior Data Engineer",
         "location": "Remote - EMEA", "found": "2026-12-17", "filter": "passed"},
    ]
    assert [e.role for e in report.added] == ["Junior Project Manager", "Senior Data Engineer"]
    assert report.failed == []


def test_a_posting_already_in_the_pipeline_or_saved_as_a_job_is_not_added_again(tmp_path):
    root = tracked(tmp_path, CANONICAL)
    add_job(root, "Canonical", "Senior Data Engineer", "Saved earlier.", url="job-boards.greenhouse.io/canonical/jobs/5900001/?gh_src=abc")

    first = scan(root, answering(saved("greenhouse-board.json")), wait=lambda s: None, today=TODAY)
    second = scan(root, answering(saved("greenhouse-board.json")), wait=lambda s: None, today=date(2026, 12, 18))

    assert [e.role for e in first.added] == ["Junior Project Manager"]
    assert second.added == []
    assert [e["role"] for e in pipeline(root)] == ["Junior Project Manager"]


PALANTIR = "- name: Palantir Technologies\n  board: https://jobs.lever.co/palantir\n"
FILTERS = "title_keywords: [manager]\nmax_years_required: 5\nblocked_companies:\n  - {name: Palantir, reason: Not for me}\n"


def test_a_posting_the_search_filters_reject_is_kept_as_skipped_with_the_reason(tmp_path):
    root = tracked(tmp_path, CANONICAL + PALANTIR, FILTERS)
    opener = answering(saved("greenhouse-board.json"), saved("lever-board.json"))

    report = scan(root, opener, wait=lambda s: None, today=TODAY)

    assert [(e["role"], e["filter"], e.get("reason")) for e in pipeline(root)] == [
        ("Junior Project Manager", "passed", None),
        ("Senior Data Engineer", "skipped",
         "The job asks for 8+ years of experience; your limit is 5. The title has none of your title keywords: manager."),
        ("Administrative Business Partner", "skipped", "You blocked Palantir Technologies: Not for me. "
         "The title has none of your title keywords: manager."),
        ("Program Manager, Partnerships", "skipped", "You blocked Palantir Technologies: Not for me."),
    ]
    assert [e.filter for e in report.added] == ["passed", "skipped", "skipped", "skipped"]


def test_a_board_that_fails_is_reported_with_its_fix_and_the_rest_of_the_scan_goes_on(tmp_path):
    root = tracked(tmp_path, "- name: Nobody\n  board: https://job-boards.greenhouse.io/nobody\n" + PALANTIR)
    opener = answering((404, b""), saved("lever-board.json"))

    report = scan(root, opener, wait=lambda s: None, today=TODAY)

    assert report.failed == [("Nobody", "Greenhouse has no board called `nobody` (HTTP 404). Open the company's careers page, "
                                        "follow it to its list of jobs, and use that link.")]
    assert [e["company"] for e in pipeline(root)] == ["Palantir Technologies", "Palantir Technologies"]


def test_requests_to_the_same_job_system_wait_a_second_between_them(tmp_path):
    acme = "- name: Acme\n  board: https://boards.greenhouse.io/acme\n"
    root = tracked(tmp_path, CANONICAL + PALANTIR + acme)
    log = []
    board = answering(saved("greenhouse-board.json"), saved("lever-board.json"), saved("greenhouse-board.json"))

    def opener(url):
        log.append(url)
        return board(url)

    scan(root, opener, wait=lambda seconds: log.append(seconds), today=TODAY)

    assert log == ["https://boards-api.greenhouse.io/v1/boards/canonical/jobs?content=true",
                   "https://api.lever.co/v0/postings/palantir?mode=json",
                   1.0,
                   "https://boards-api.greenhouse.io/v1/boards/acme/jobs?content=true"]


ENTRY_FIX = "Write each company with its name and board link, like `- {name: Acme, board: https://jobs.lever.co/acme}`."


def test_a_wrong_company_entry_is_reported_with_its_fix_and_the_others_are_scanned(tmp_path):
    root = tracked(tmp_path, "- {name: Initech}\n- Acme\n- {board: https://jobs.lever.co/hooli}\n" + PALANTIR)

    report = scan(root, answering(saved("lever-board.json")), wait=lambda s: None, today=TODAY)

    assert report.failed == [("Initech", ENTRY_FIX), ("Acme", ENTRY_FIX), ("https://jobs.lever.co/hooli", ENTRY_FIX)]
    assert len(report.added) == 2


@pytest.mark.parametrize("text, message", [
    (None, "No company is tracked yet. Add one with `jobfarming add-company <board link>`."),
    ("", "No company is tracked yet. Add one with `jobfarming add-company <board link>`."),
    ("name: Acme\n", "data/companies.yaml should be a list of companies. " + ENTRY_FIX),
    ("- {name: Acme\n", "data/companies.yaml isn't valid YAML at line 2. Check that every opened bracket or quote is closed. " + ENTRY_FIX),
])
def test_a_missing_empty_or_unreadable_companies_file_stops_the_scan_with_its_fix(tmp_path, text, message):
    root = tracked(tmp_path, text or "")
    if text is None:
        (root / "data" / "companies.yaml").unlink()

    with pytest.raises(ScanError) as e:
        scan(root, answering(saved("lever-board.json")), wait=lambda s: None, today=TODAY)

    assert str(e.value) == message
    assert not (root / "data" / "pipeline.yaml").exists()


def test_the_pipeline_keeps_its_comments_and_is_left_untouched_when_nothing_is_new(tmp_path):
    root = tracked(tmp_path, CANONICAL)
    path = root / "data" / "pipeline.yaml"
    path.write_text("# my notes\n- url: https://job-boards.greenhouse.io/canonical/jobs/5861481  # applied by email\n"
                    "  company: Canonical\n  role: Junior Project Manager\n", encoding="utf-8")

    scan(root, answering(saved("greenhouse-board.json")), wait=lambda s: None, today=TODAY)
    text = path.read_text(encoding="utf-8")
    assert text.startswith("# my notes\n- url: https://job-boards.greenhouse.io/canonical/jobs/5861481  # applied by email\n")
    assert "Senior Data Engineer" in text

    path.write_bytes(path.read_bytes().replace(b"\n", b"\r\n"))
    before = path.read_bytes()
    assert scan(root, answering(saved("greenhouse-board.json")), wait=lambda s: None, today=TODAY).added == []
    assert path.read_bytes() == before


@pytest.mark.parametrize("text, message", [
    ("- url: [x\n", "data/pipeline.yaml isn't valid YAML at line 2. Fix that line, or move the file away to start a new pipeline."),
    ("url: x\n", "data/pipeline.yaml should be a list of postings. Fix it, or move the file away to start a new pipeline."),
])
def test_an_unreadable_pipeline_stops_the_scan_and_is_not_overwritten(tmp_path, text, message):
    root = tracked(tmp_path, CANONICAL)
    (root / "data" / "pipeline.yaml").write_text(text, encoding="utf-8")

    with pytest.raises(ScanError) as e:
        scan(root, answering(saved("greenhouse-board.json")), wait=lambda s: None, today=TODAY)

    assert str(e.value) == message
    assert (root / "data" / "pipeline.yaml").read_text(encoding="utf-8") == text
