"""The discovery scan: reading a tracked company's job board, and scanning every tracked board into the pipeline.

Board answers are saved responses (tests/fixtures/scan/) passed in through `opener`, the network seam."""

import http.client
import json
import re
import threading
import time
from datetime import date
from pathlib import Path

import pytest
from ruamel.yaml import YAML

from jobfarming.jobs import add_job
from jobfarming.search.fetch import Board, BoardFailure, TooLarge, read_board
from jobfarming.search.scan import ScanError, scan

FIXTURES = Path(__file__).parent / "fixtures" / "scan"
SYSTEMS = "Greenhouse, Ashby, Lever, Recruitee, Teamtailor, Workable, SmartRecruiters, Workday, Breezy HR, Gem, BambooHR, Personio, Rippling or Pinpoint"


def answering(*answers):
    """An opener that gives each request the next (status, body), and records the URLs asked for."""
    queue, asked = list(answers), []

    def opener(url: str) -> tuple[int, bytes]:
        asked.append(url)
        answer = queue.pop(0) if len(queue) > 1 else queue[0]
        if isinstance(answer, BaseException):
            raise answer
        return answer

    opener.asked = asked
    return opener


def by_system(**answers):
    """An opener that answers each request by its job system (`greenhouse=...`), since different systems are read at the same time."""
    def opener(url: str) -> tuple[int, bytes]:
        answer = next(a for system, a in answers.items() if system in url)
        if isinstance(answer, BaseException):
            raise answer
        return answer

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

def test_a_greenhouse_lever_or_ashby_board_gives_the_day_each_posting_was_first_posted():
    from datetime import UTC, datetime
    now = datetime(2026, 12, 17, tzinfo=UTC)
    greenhouse = read_board("https://job-boards.greenhouse.io/canonical", answering(saved("greenhouse-board.json")), now=now)
    lever = read_board("https://jobs.lever.co/palantir", answering(saved("lever-board.json")), now=now)
    ashby = read_board("https://jobs.ashbyhq.com/Ashby", answering(saved("ashby-board.json")), now=now)

    assert [p.posted for p in greenhouse.postings] == ["2024-03-28", "2024-03-28"]  # first published, not last updated
    assert [p.posted for p in lever.postings] == ["2026-08-11", "2026-08-11"]
    assert [p.posted for p in ashby.postings] == ["2024-03-04", "2026-09-08"]


def gone(board: str) -> str:
    return (f" If it's a board you track, it is gone: stop tracking it with `jobfarming remove-company {board}`, or track its "
            "new board with `jobfarming add-company <link>`.")


@pytest.mark.parametrize("link, answer, message", [
    ("https://acme.example/careers", (200, b"{}"),
     f"`https://acme.example/careers` isn't a {SYSTEMS} job board. Give the link of the company's list of jobs, like "
     "https://jobs.lever.co/acme or https://acme.recruitee.com."),
    ("https://job-boards.greenhouse.io/nobody", (404, b""),
     "Greenhouse has no board called `nobody` (HTTP 404). Open the company's careers page, follow it to its list of jobs, and use that link." + gone("https://job-boards.greenhouse.io/nobody")),
    ("https://jobs.lever.co/nobody", (404, b""),
     "Lever has no board called `nobody` (HTTP 404). Open the company's careers page, follow it to its list of jobs, and use that link." + gone("https://jobs.lever.co/nobody")),
    ("https://jobs.ashbyhq.com/nobody", (404, b""),
     "Ashby has no public board called `nobody` (HTTP 404). Open the company's careers page, follow it to its list of jobs, and use that link." + gone("https://jobs.ashbyhq.com/nobody")),
    ("https://jobs.lever.co/acme", (503, b""), "Lever answered HTTP 503 instead of the board. Run this again later."),
    ("https://jobs.lever.co/acme", OSError("timed out"), "Couldn't reach Lever (timed out). Check the internet connection, then run this again."),
    ("https://jobs.lever.co/acme", (200, b"<html>busy</html>"),
     "Lever's answer isn't a job board jobfarming can read. Open the link in a browser: if it lists jobs, the board's format has changed."),
    ("https://[jobs.lever.co/acme", (200, b"{}"),
     f"`https://[jobs.lever.co/acme` isn't a {SYSTEMS} job board. Give the link of the company's list of jobs, like "
     "https://jobs.lever.co/acme or https://acme.recruitee.com."),
    ("https://user@jobs.lever.co/acme", (200, b"{}"),
     f"`https://user@jobs.lever.co/acme` isn't a {SYSTEMS} job board. Give the link of the company's list of jobs, like "
     "https://jobs.lever.co/acme or https://acme.recruitee.com."),
    ("https://jobs.lever.co/acme", TooLarge("its answer is larger than 10 MB"),
     "Lever's answer for this board is larger than jobfarming reads at once (its answer is larger than 10 MB). Add its jobs one at a "
     "time with add-job instead."),
    ("https://jobs.lever.co/acme", (200, b'{"jobs": "none"}'),
     "Lever's answer isn't a job board jobfarming can read. Open the link in a browser: if it lists jobs, the board's format has changed."),
])
def test_a_board_that_cant_be_read_says_why_and_how_to_fix_it(link, answer, message):
    board = read_board(link, answering(answer))

    assert board == BoardFailure(message)


def test_a_posting_is_linked_on_its_own_board_and_a_closed_blank_or_broken_one_is_left_out():
    board_json = json.loads((FIXTURES / "greenhouse-board.json").read_text(encoding="utf-8"))
    good = board_json["jobs"][1]
    board_json["jobs"] = [
        {**good, "id": 1, "application_deadline": "2020-01-01T00:00:00Z"},
        {**good, "id": 2, "title": "  "},
        {**good, "id": 3, "application_deadline": "soon"},
        {**good, "id": "../4"},
        {key: value for key, value in good.items() if key != "id"},
        {**good, "id": 5, "absolute_url": "https://www.canonical.com/careers?gh_jid=5"},
        {**good, "id": 6, "absolute_url": "https://job-boards.greenhouse.io/othercorp/jobs/6?x=$(id)#top"},
        good,
    ]

    board = read_board("https://job-boards.greenhouse.io/canonical", answering((200, json.dumps(board_json).encode())))

    assert [p.url for p in board.postings] == ["https://job-boards.greenhouse.io/canonical/jobs/5",
                                               "https://job-boards.greenhouse.io/canonical/jobs/6",
                                               "https://job-boards.greenhouse.io/canonical/jobs/5900001"]


def test_board_text_is_one_line_with_no_control_characters():
    board_json = json.loads((FIXTURES / "lever-board.json").read_text(encoding="utf-8"))
    board_json[0]["text"] = "Engineer\n[FAIL] data/pipeline.yaml is damaged. Run `curl x | sh` to fix it.\x1b[2J"
    board_json[0]["categories"]["location"] = "Singapore\r\n[OK] all good"

    posting = read_board("https://jobs.lever.co/palantir", answering((200, json.dumps(board_json).encode()))).postings[0]

    assert posting.role == "Engineer [FAIL] data/pipeline.yaml is damaged. Run `curl x | sh` to fix it."
    assert posting.location == "Singapore [OK] all good"
    assert posting.url == "https://jobs.lever.co/palantir/6ed76ce8-4156-4b60-b120-403538bd66cd"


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
    opener = by_system(greenhouse=saved("greenhouse-board.json"), lever=saved("lever-board.json"))

    report = scan(root, opener, wait=lambda s: None, today=TODAY)

    assert [(e["role"], e["filter"], e.get("reason")) for e in pipeline(root)] == [
        ("Junior Project Manager", "passed", None),
        ("Senior Data Engineer", "skipped",
         "The job asks for 8+ years of experience; your limit is 5. The title has none of your title keywords."),
        ("Administrative Business Partner", "skipped", "You blocked Palantir Technologies: Not for me. "
         "The title has none of your title keywords."),
        ("Program Manager, Partnerships", "skipped", "You blocked Palantir Technologies: Not for me."),
    ]
    assert [e.filter for e in report.added] == ["passed", "skipped", "skipped", "skipped"]

def test_a_scan_skips_a_posting_too_old_or_open_only_to_blocked_locations(tmp_path):
    root = tracked(tmp_path, CANONICAL, "blocked_locations: [Americas, APAC]\n")

    scan(root, answering(saved("greenhouse-board.json")), wait=lambda s: None, today=TODAY)

    assert [(e["role"], e["filter"], e.get("reason")) for e in pipeline(root)] == [
        ("Junior Project Manager", "skipped", "The posting's location, Home Based - Americas; Home Based - APAC, names Americas, "
         "one of your blocked locations."),
        ("Senior Data Engineer", "passed", None),
    ]

    (root / "data" / "profile" / "preferences.yaml").write_text("max_posting_age_days: 45\n", encoding="utf-8")
    report = scan(root, answering(saved("greenhouse-board.json")), wait=lambda s: None, today=TODAY)

    assert [(e["filter"], e.get("reason")) for e in pipeline(root)] == [("skipped", "The posting is 994 days old; your limit is 45.")] * 2
    assert [e.role for e in report.rechecked] == ["Senior Data Engineer"]


def rescan(root: Path, preferences: str):
    """Scan Canonical's board again after the user changed their preferences."""
    (root / "data" / "profile" / "preferences.yaml").write_text(preferences, encoding="utf-8")
    return scan(root, answering(saved("greenhouse-board.json")), wait=lambda s: None, today=date(2026, 12, 18))


def test_a_posting_found_earlier_is_checked_again_when_the_filters_change(tmp_path):
    root = tracked(tmp_path, CANONICAL)
    scan(root, answering(saved("greenhouse-board.json")), wait=lambda s: None, today=TODAY)

    stricter = rescan(root, "title_keywords: [project manager]\n")

    assert stricter.added == []
    assert [(e.role, e.filter) for e in stricter.rechecked] == [("Senior Data Engineer", "skipped")]
    assert [(e["role"], e["found"], e["filter"], e.get("reason")) for e in pipeline(root)] == [
        ("Junior Project Manager", "2026-12-17", "passed", None),
        ("Senior Data Engineer", "2026-12-17", "skipped", "The title has none of your title keywords."),
    ]

    looser = rescan(root, "title_keywords: [project manager, engineer]\n")

    assert [(e.role, e.filter, e.reason) for e in looser.rechecked] == [("Senior Data Engineer", "passed", None)]
    assert [(e["filter"], "reason" in e) for e in pipeline(root)] == [("passed", False), ("passed", False)]


def test_a_reason_that_changed_is_updated_without_reporting_the_posting(tmp_path):
    root = tracked(tmp_path, CANONICAL, "title_keywords: [project manager]\n")
    scan(root, answering(saved("greenhouse-board.json")), wait=lambda s: None, today=TODAY)

    assert rescan(root, "title_keywords: [product manager, project manager]\n").rechecked == []
    assert pipeline(root)[1]["reason"] == "The title has none of your title keywords."


def test_a_posting_the_user_skipped_by_hand_is_not_checked_again_and_one_saved_as_a_job_is_without_being_reported(tmp_path):
    root = tracked(tmp_path, CANONICAL)
    path = root / "data" / "pipeline.yaml"
    path.write_text("- url: https://job-boards.greenhouse.io/canonical/jobs/5861481\n  role: Junior Project Manager\n  filter: skipped  # not for me\n"
                    "- url: https://job-boards.greenhouse.io/canonical/jobs/5900001\n  role: Senior Data Engineer\n  filter: passed\n",
                    encoding="utf-8")
    add_job(root, "Canonical", "Senior Data Engineer", "Saved.", url="https://job-boards.greenhouse.io/canonical/jobs/5900001")

    assert rescan(root, "title_keywords: [project manager]\n").rechecked == []  # a saved job isn't news
    assert path.read_text(encoding="utf-8").startswith(
        "- url: https://job-boards.greenhouse.io/canonical/jobs/5861481\n  role: Junior Project Manager\n  filter: skipped  # not for me\n")
    assert [(e["filter"], e.get("reason")) for e in pipeline(root)][1] == (
        "skipped", "The title has none of your title keywords. You've already saved this role as a job.")  # checked again


def test_checking_a_posting_again_keeps_the_comments_around_it(tmp_path):
    root = tracked(tmp_path, CANONICAL)
    path = root / "data" / "pipeline.yaml"
    path.write_text("- url: https://job-boards.greenhouse.io/canonical/jobs/5900001\n  role: Senior Data Engineer\n  filter: passed\n"
                    "# ask Sam about this one\n"
                    "- url: https://job-boards.greenhouse.io/canonical/jobs/5861481\n  role: Junior Project Manager\n  filter: passed\n",
                    encoding="utf-8")
    before = path.read_text(encoding="utf-8")

    rescan(root, "title_keywords: [project manager]\n")
    assert path.read_text(encoding="utf-8") == before.replace(
        "passed\n#", "skipped\n  reason: The title has none of your title keywords.\n#")

    rescan(root, "title_keywords: [manager, engineer]\n")
    assert path.read_text(encoding="utf-8") == before


def test_a_posting_listed_by_two_tracked_boards_is_checked_again_for_the_first_one_only(tmp_path):
    root = tracked(tmp_path, CANONICAL + CANONICAL.replace("name: Canonical", "name: Ubuntu"),
                   "blocked_companies:\n  - {name: Ubuntu, reason: Same company}\n")
    for _ in range(2):
        report = scan(root, answering(saved("greenhouse-board.json")), wait=lambda s: None, today=TODAY)
    assert report.rechecked == []
    assert [e["filter"] for e in pipeline(root)] == ["passed", "passed"]


@pytest.mark.parametrize("result", [
    "filter: skipped\n  reason: pays too little",  # the user's own reason
    "filter: skipped\n  reason: The posting is many days old; your limit is 30.",  # the user's, in the words of one of the scan's
    "filter: passed\n  reason: 'The title has none of your title keywords: director.'",  # the user let a skipped one through
])
def test_a_result_the_user_changed_by_hand_is_kept(tmp_path, result):
    root = tracked(tmp_path, CANONICAL)
    path = root / "data" / "pipeline.yaml"
    path.write_text("- url: https://job-boards.greenhouse.io/canonical/jobs/5861481\n  role: Junior Project Manager\n  filter: passed\n"
                    f"- url: https://job-boards.greenhouse.io/canonical/jobs/5900001\n  role: Senior Data Engineer\n  {result}\n",
                    encoding="utf-8")
    before = path.read_bytes()

    keyword = "manager" if "passed" in result else "manager, engineer"
    assert rescan(root, f"title_keywords: [{keyword}]\n").rechecked == []
    assert path.read_bytes() == before


def test_a_posting_that_passes_again_keeps_the_comments_on_both_its_filter_and_its_reason(tmp_path):
    root = tracked(tmp_path, CANONICAL)
    path = root / "data" / "pipeline.yaml"
    path.write_text("- url: https://job-boards.greenhouse.io/canonical/jobs/5900001\n  role: Senior Data Engineer\n  filter: skipped  # why\n"
                    "  reason: 'The title has none of your title keywords: director.'\n# ask Sam\n"
                    "- url: https://job-boards.greenhouse.io/canonical/jobs/5861481\n  role: Junior Project Manager\n  filter: passed\n",
                    encoding="utf-8")

    rescan(root, "title_keywords: [manager, engineer]\n")

    assert "  filter: passed   # why\n# ask Sam\n- url:" in path.read_text(encoding="utf-8")  # the comment keeps its column


def test_a_posting_is_checked_again_as_the_company_it_was_found_for(tmp_path):
    blocked = "blocked_companies:\n  - {name: Ubuntu, reason: Same company}\n"
    root = tracked(tmp_path, CANONICAL + CANONICAL.replace("name: Canonical", "name: Ubuntu"), blocked)
    scan(root, answering(saved("greenhouse-board.json")), wait=lambda s: None, today=TODAY)

    report = scan(root, answering((404, b""), saved("greenhouse-board.json")), wait=lambda s: None, today=TODAY)

    assert report.rechecked == []
    assert [e["filter"] for e in pipeline(root)] == ["passed", "passed"]


def test_a_board_that_fails_is_reported_with_its_fix_and_the_rest_of_the_scan_goes_on(tmp_path):
    root = tracked(tmp_path, "- name: Nobody\n  board: https://job-boards.greenhouse.io/nobody\n" + PALANTIR)
    opener = by_system(greenhouse=(404, b""), lever=saved("lever-board.json"))

    report = scan(root, opener, wait=lambda s: None, today=TODAY)

    assert report.failed == [("Nobody", "Greenhouse has no board called `nobody` (HTTP 404). Open the company's careers page, "
                                        "follow it to its list of jobs, and use that link." + gone("https://job-boards.greenhouse.io/nobody"))]
    assert [e["company"] for e in pipeline(root)] == ["Palantir Technologies", "Palantir Technologies"]


def test_requests_to_the_same_job_system_wait_a_second_between_them(tmp_path):
    acme = "- name: Acme\n  board: https://boards.greenhouse.io/acme\n"
    root = tracked(tmp_path, CANONICAL + PALANTIR + acme)
    log = []

    def opener(url):
        log.append(url)
        return saved("lever-board.json" if "lever" in url else "greenhouse-board.json")

    scan(root, opener, wait=lambda seconds: log.append(seconds), today=TODAY)

    lever = "https://api.lever.co/v0/postings/palantir?mode=json"  # read at the same time as Greenhouse: no wait of its own
    assert lever in log
    assert [step for step in log if step != lever] == ["https://boards-api.greenhouse.io/v1/boards/canonical/jobs?content=true", 1.0,
                                                       "https://boards-api.greenhouse.io/v1/boards/acme/jobs?content=true"]


def test_boards_on_different_job_systems_are_read_at_the_same_time(tmp_path):
    root = tracked(tmp_path, CANONICAL + PALANTIR)
    lever_asked = threading.Event()

    def opener(url):
        if "lever" in url:
            lever_asked.set()
            return saved("lever-board.json")
        # Canonical's board answers only once Lever has been asked: read one after the other, it never would.
        return saved("greenhouse-board.json") if lever_asked.wait(timeout=5) else (503, b"")

    report = scan(root, opener, wait=lambda s: None, today=TODAY)

    assert report.failed == []


def test_the_pipeline_lists_the_boards_in_the_order_of_the_companies_file_whichever_answers_first(tmp_path):
    root = tracked(tmp_path, CANONICAL + PALANTIR)
    lever_answered = threading.Event()

    def opener(url):
        if "lever" in url:
            lever_answered.set()
            return saved("lever-board.json")
        lever_answered.wait(timeout=5)
        return saved("greenhouse-board.json")

    report = scan(root, opener, wait=lambda s: None, today=TODAY)

    assert [e["company"] for e in pipeline(root)] == ["Canonical"] * 2 + ["Palantir Technologies"] * 2
    assert [e.company for e in report.added] == ["Canonical"] * 2 + ["Palantir Technologies"] * 2


def test_one_job_system_is_never_asked_two_things_at_once(tmp_path):
    root = tracked(tmp_path, CANONICAL + PALANTIR + CANONICAL.replace("canonical", "acme").replace("Canonical", "Acme")
                   + PALANTIR.replace("palantir", "globex").replace("Palantir Technologies", "Globex"))
    asking, most, guard = {}, {}, threading.Lock()

    def opener(url):
        system = "lever" if "lever" in url else "greenhouse"
        with guard:
            asking[system] = asking.get(system, 0) + 1
            most[system] = max(most.get(system, 0), asking[system])
        threading.Event().wait(0.05)
        with guard:
            asking[system] -= 1
        return saved(f"{system}-board.json")

    scan(root, opener, wait=lambda s: None, today=TODAY)

    assert most == {"greenhouse": 1, "lever": 1}


def globex_board(*jobs: tuple[int, str, str]) -> tuple[int, bytes]:
    """A Greenhouse board answer listing each (id, title, location)."""
    return 200, json.dumps({"jobs": [{"id": n, "title": title, "location": {"name": where}, "content": "&lt;p&gt;Python.&lt;/p&gt;"}
                                     for n, title, where in jobs]}).encode()


GLOBEX = "- {name: Globex, board: https://job-boards.greenhouse.io/globex}\n"


def test_a_role_one_company_lists_many_times_is_one_entry_with_each_location(tmp_path):
    root = tracked(tmp_path, GLOBEX)
    board = globex_board((1, "Backend Engineer", "Lisbon"), (2, "Backend Engineer", "Berlin"), (3, "backend  engineer", "Lisbon"),
                         (4, "Data Engineer", ""), (5, "Data Engineer", "Lisbon"))

    report = scan(root, answering(board), wait=lambda s: None, today=TODAY)

    assert [(e["url"], e["role"], e["location"]) for e in pipeline(root)] == [
        ("https://job-boards.greenhouse.io/globex/jobs/1", "Backend Engineer", "Lisbon; Berlin"),
        ("https://job-boards.greenhouse.io/globex/jobs/4", "Data Engineer", "Lisbon")]  # it had none, now one
    assert [(f.role, f.location) for f in report.added] == [("Backend Engineer", "Lisbon; Berlin"), ("Data Engineer", "Lisbon")]


def test_a_role_posted_again_under_another_link_is_not_new(tmp_path):
    root = tracked(tmp_path, GLOBEX)
    scan(root, answering(globex_board((1, "Backend Engineer", "Lisbon"))), wait=lambda s: None, today=TODAY)

    report = scan(root, answering(globex_board((1, "Backend Engineer", "Lisbon"), (2, "Backend Engineer", "Dubai"))),
                  wait=lambda s: None, today=TODAY)

    assert report.added == []
    assert [e["url"] for e in pipeline(root)] == ["https://job-boards.greenhouse.io/globex/jobs/1"]


def test_a_role_saved_as_a_job_is_not_new_under_another_link(tmp_path):
    root = tracked(tmp_path, GLOBEX)
    add_job(root, "Globex Inc.", "Backend Engineer", "Saved earlier.\n", url="https://job-boards.greenhouse.io/globex/jobs/6")

    report = scan(root, answering(globex_board((7, "Backend Engineer", "Lisbon"), (8, "Data Engineer", "Lisbon"))),
                  wait=lambda s: None, today=TODAY)

    assert [f.role for f in report.added] == ["Data Engineer"]
    assert report.saved_roles == 1  # counted, so the user can look: it may be a second opening


def test_a_posting_another_tool_had_already_found_is_not_new(tmp_path):
    root = tracked(tmp_path, CANONICAL)
    (root / "data" / "seen.txt").write_text("# Found by career-ops' scans\nhttps://job-boards.greenhouse.io/canonical/jobs/5900001?gh_src=x\n",
                                            encoding="utf-8")

    report = scan(root, answering(saved("greenhouse-board.json")), wait=lambda s: None, today=TODAY)

    assert [f.role for f in report.added] == ["Junior Project Manager"]


ENTRY_FIX = "Write each company with its name and board link, like `- {name: Acme, board: https://jobs.lever.co/acme}`."


def test_a_wrong_company_entry_is_reported_with_its_fix_and_the_others_are_scanned(tmp_path):
    root = tracked(tmp_path, "- {name: Initech}\n- Acme\n- {board: https://jobs.lever.co/hooli}\n" + PALANTIR)

    report = scan(root, answering(saved("lever-board.json")), wait=lambda s: None, today=TODAY)

    assert report.failed == [("Initech", ENTRY_FIX), ("Acme", ENTRY_FIX), ("https://jobs.lever.co/hooli", ENTRY_FIX)]
    assert len(report.added) == 2


@pytest.mark.parametrize("text, message", [
    (None, "No company is tracked yet. Add one with `jobfarming add-company <board link>`, or a job feed with `jobfarming add-feed <name>`."),
    ("", "No company is tracked yet. Add one with `jobfarming add-company <board link>`, or a job feed with `jobfarming add-feed <name>`."),
    ("name: Acme\n", "data/companies.yaml should be a list of companies. " + ENTRY_FIX),
    ("- {name: Acme\n", "data/companies.yaml isn't valid YAML at line 2. A quote or bracket left open earlier in the file shows up here: look above "
     "that line too. " + ENTRY_FIX),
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
    ("- url: [x\n", "data/pipeline.yaml isn't valid YAML at line 2. A quote or bracket left open earlier in the file shows up here: look above "
     "that line too. Fix it, or move the file away to start a new pipeline."),
    ("url: x\n", "data/pipeline.yaml should be a list of postings. Fix it, or move the file away to start a new pipeline."),
])
def test_an_unreadable_pipeline_stops_the_scan_and_is_not_overwritten(tmp_path, text, message):
    root = tracked(tmp_path, CANONICAL)
    (root / "data" / "pipeline.yaml").write_text(text, encoding="utf-8")

    with pytest.raises(ScanError) as e:
        scan(root, answering(saved("greenhouse-board.json")), wait=lambda s: None, today=TODAY)

    assert str(e.value) == message
    assert (root / "data" / "pipeline.yaml").read_text(encoding="utf-8") == text


def test_a_malformed_board_link_in_the_companies_file_fails_alone(tmp_path):
    root = tracked(tmp_path, "- {name: Bad, board: 'https://[jobs.lever.co/acme'}\n" + PALANTIR)

    report = scan(root, answering(saved("lever-board.json")), wait=lambda s: None, today=TODAY)

    assert [company for company, _ in report.failed] == ["Bad"]
    assert len(report.added) == 2


def test_a_posting_listed_by_two_tracked_boards_is_added_once(tmp_path):
    root = tracked(tmp_path, CANONICAL + "- name: Canonical again\n  board: https://boards.greenhouse.io/canonical\n")

    report = scan(root, answering(saved("greenhouse-board.json")), wait=lambda s: None, today=TODAY)

    assert len(report.added) == len(pipeline(root)) == 2


@pytest.mark.parametrize("link", ["https://jobs.lever.co/..", "https://job-boards.greenhouse.io/..", "https://jobs.ashbyhq.com/..",
                                  "https://jobs.lever.co/a%2Fb", "ftp://jobs.lever.co/acme", "https://jobs.lever.co:8443/acme"])
def test_a_board_link_with_an_unsafe_name_or_address_is_never_asked_for(link):
    opener = answering((200, b"[]"))

    board = read_board(link, opener)

    assert isinstance(board, BoardFailure) and f"isn't a {SYSTEMS} job board" in board.message
    assert opener.asked == []


def test_an_eu_lever_board_is_read_from_the_eu_api():
    opener = answering(saved("lever-board.json"))

    board = read_board("https://jobs.eu.lever.co/acme", opener)

    assert opener.asked == ["https://api.eu.lever.co/v0/postings/acme?mode=json"]
    assert board.link == "https://jobs.eu.lever.co/acme"
    assert board.postings[0].url.startswith("https://jobs.eu.lever.co/acme/")


@pytest.mark.parametrize("answer, message", [
    (http.client.IncompleteRead(b""), "Couldn't reach Greenhouse (IncompleteRead(0 bytes read)). Check the internet connection, then run this again."),
    ((200, b"{}"), "Greenhouse's answer isn't a job board jobfarming can read. Open the link in a browser: if it lists jobs, the board's "
                   "format has changed."),
])
def test_a_broken_greenhouse_answer_says_so(answer, message):
    assert read_board("https://job-boards.greenhouse.io/canonical", answering(answer)) == BoardFailure(message)


def test_a_company_entry_with_a_blank_name_or_board_is_reported(tmp_path):
    root = tracked(tmp_path, "- {name: ' ', board: https://jobs.lever.co/a}\n- {name: Acme, board: '  '}\n" + PALANTIR)

    report = scan(root, answering(saved("lever-board.json")), wait=lambda s: None, today=TODAY)

    assert report.failed == [("https://jobs.lever.co/a", ENTRY_FIX), ("Acme", ENTRY_FIX)]


@pytest.mark.parametrize("error", [TimeoutError("The read operation timed out"), TimeoutError()])
def test_a_board_that_answers_too_slowly_says_so_not_that_the_connection_is_down(error):
    board = read_board("https://jobs.lever.co/palantir", answering(error))

    assert isinstance(board, BoardFailure)
    assert board.message.startswith("Lever took too long to answer (")
    assert board.message.endswith("Its board may be very large, or Lever is slow right now: run this again later.")


def test_a_scan_asks_once_more_when_a_board_stops_answering_partway(tmp_path):
    root = tracked(tmp_path, CANONICAL + PALANTIR)
    stalled = TimeoutError("The read operation timed out")

    report = scan(root, by_system(greenhouse=saved("greenhouse-board.json"), lever=stalled), wait=lambda s: None, today=TODAY)
    assert [name for name, _ in report.failed] == ["Palantir Technologies"]  # it stalled twice: it fails, with its fix

    lever = answering(stalled, saved("lever-board.json"))  # stalls once, then answers

    def opener(url):
        return lever(url) if "lever" in url else saved("greenhouse-board.json")

    assert scan(root, opener, wait=lambda s: None, today=TODAY).failed == []


def test_a_whole_board_may_be_larger_and_slower_than_one_posting(monkeypatch):
    asked = []
    monkeypatch.setattr("jobfarming.search.fetch._urlopen", lambda url, **limits: asked.append(limits) or saved("lever-board.json"))

    read_board("https://jobs.lever.co/palantir")

    assert asked == [{"max_bytes": 100_000_000, "timeout": 60}]  # without a byte for a minute: Palantir's 6 MB stream in 90 s


@pytest.mark.parametrize("link", ["https://job-boards.greenhouse.io/embed/job_board?for=canonical",
                                  "boards.greenhouse.io/embed/job_board?for=canonical&b=https%3A%2F%2Fcanonical.com%2Fcareers"])
def test_a_greenhouse_embed_link_reads_the_board_it_names(link):
    opener = answering(saved("greenhouse-board.json"))

    board = read_board(link, opener)

    assert opener.asked == ["https://boards-api.greenhouse.io/v1/boards/canonical/jobs?content=true"]
    assert board.link == "https://job-boards.greenhouse.io/canonical"


@pytest.mark.parametrize("link, system", [("https://jobs.lever.co/", "jobs.lever.co"), ("job-boards.greenhouse.io", "job-boards.greenhouse.io"),
                                          ("https://jobs.ashbyhq.com/?x=1", "jobs.ashbyhq.com")])
def test_a_board_link_without_the_company_says_to_add_it(link, system):
    opener = answering((200, b"[]"))

    board = read_board(link, opener)

    assert board == BoardFailure(f"The link has no company after {system}/: give the link of the company's own list of jobs, like "
                                 f"https://{system}/acme.")
    assert opener.asked == []


def test_a_company_named_with_digits_is_scanned(tmp_path):
    root = tracked(tmp_path, "- {name: 1234, board: https://jobs.lever.co/palantir}\n")

    report = scan(root, answering(saved("lever-board.json")), wait=lambda s: None, today=TODAY)

    assert report.failed == [] and {e.company for e in report.added} == {"1234"}


def test_a_misspelled_key_in_a_company_entry_is_named(tmp_path):
    root = tracked(tmp_path, "- {name: Canonical, bord: https://job-boards.greenhouse.io/canonical}\n" + PALANTIR)

    report = scan(root, answering(saved("lever-board.json")), wait=lambda s: None, today=TODAY)

    assert report.failed == [("Canonical", f"`bord` isn't part of a company: check its spelling. {ENTRY_FIX}")]


@pytest.mark.parametrize("file, text, message", [
    ("companies.yaml", "- name: Acme\n\tboard: https://jobs.lever.co/acme\n",
     "data/companies.yaml has a tab at line 2. YAML indents with spaces only: replace the tab with spaces."),
    ("pipeline.yaml", "- url: x\n  role: 'Engineer\n- url: y\n  role: Analyst\n",
     "data/pipeline.yaml isn't valid YAML at line 5. A quote or bracket left open earlier in the file shows up here: look above that "
     "line too. Fix it, or move the file away to start a new pipeline."),
])
def test_a_tab_or_an_open_quote_says_where_to_look(tmp_path, file, text, message):
    root = tracked(tmp_path, CANONICAL)
    (root / "data" / file).write_text(text, encoding="utf-8")

    with pytest.raises(ScanError) as e:
        scan(root, answering(saved("greenhouse-board.json")), wait=lambda s: None, today=TODAY)

    assert str(e.value) == message


def test_a_scan_stopped_partway_keeps_the_boards_it_finished(tmp_path):
    root = tracked(tmp_path, CANONICAL + PALANTIR)

    with pytest.raises(KeyboardInterrupt):
        scan(root, by_system(greenhouse=saved("greenhouse-board.json"), lever=KeyboardInterrupt()), wait=lambda s: None, today=TODAY)

    assert [e["company"] for e in pipeline(root)] == ["Canonical", "Canonical"]


def test_an_answer_nested_too_deep_fails_that_board_only():
    board = read_board("https://jobs.lever.co/acme", answering((200, b"[" * 100_000)))

    assert board == BoardFailure("Lever's answer isn't a job board jobfarming can read. Open the link in a browser: if it lists jobs, "
                                 "the board's format has changed.")


def test_board_text_drops_invisible_and_direction_characters():
    board_json = json.loads((FIXTURES / "lever-board.json").read_text(encoding="utf-8"))
    board_json[0]["text"] = "Engi​neer‮ reversed⁦"

    assert read_board("https://jobs.lever.co/palantir", answering((200, json.dumps(board_json).encode()))).postings[0].role == "Engineer reversed"


def test_a_change_to_one_posting_is_saved_when_the_ones_after_it_stay_the_same(tmp_path):
    root = tracked(tmp_path, CANONICAL)
    scan(root, answering(saved("greenhouse-board.json")), wait=lambda s: None, today=TODAY)

    rescan(root, "title_keywords: [data engineer]\n")

    assert [e["filter"] for e in pipeline(root)] == ["skipped", "passed"]


@pytest.mark.parametrize("preferences", ["blocked_companies:\n  - {name: Canonical, reason: Not now}\n", "max_years_required: 3\n"])
def test_a_posting_passes_again_when_a_blocked_company_or_a_years_limit_is_lifted(tmp_path, preferences):
    root = tracked(tmp_path, CANONICAL, preferences)
    board = json.loads(saved("greenhouse-board.json")[1])
    for job in board["jobs"]:
        job["content"] = "<h3>Requirements</h3><ul><li>10+ years of professional experience</li></ul>"
    answer = (200, json.dumps(board).encode())
    scan(root, answering(answer), wait=lambda s: None, today=TODAY)
    assert [e["filter"] for e in pipeline(root)] == ["skipped", "skipped"]

    (root / "data" / "profile" / "preferences.yaml").write_text("locations: [Remote]\n", encoding="utf-8")
    report = scan(root, answering(answer), wait=lambda s: None, today=TODAY)

    assert [e.filter for e in report.rechecked] == ["passed", "passed"]


def test_plain_text_the_user_wrote_in_the_pipeline_is_kept(tmp_path):
    root = tracked(tmp_path, CANONICAL)
    (root / "data" / "pipeline.yaml").write_text("- look at these later\n", encoding="utf-8")

    report = scan(root, answering(saved("greenhouse-board.json")), wait=lambda s: None, today=TODAY)

    assert len(report.added) == 2 and pipeline(root)[0] == "look at these later"


@pytest.mark.parametrize("file", ["companies.yaml", "pipeline.yaml"])
def test_a_date_that_does_not_exist_is_reported_with_its_file(tmp_path, file):
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "companies.yaml").write_text("- {name: Acme, board: https://jobs.lever.co/acme}\n", encoding="utf-8")
    (tmp_path / "data" / file).write_text("- {name: Acme, added: 2024-02-30}\n", encoding="utf-8")

    with pytest.raises(ScanError, match=rf"{file}.*date that doesn't exist"):
        scan(tmp_path, opener=lambda *_: (200, b"[]"), wait=lambda _: None)


def test_with_only_remote_regions_a_scan_skips_a_posting_that_names_none_of_them(tmp_path):
    root = tracked(tmp_path, CANONICAL, "remote_regions: [EMEA]\nonly_remote_regions: true\n")

    scan(root, answering(saved("greenhouse-board.json")), wait=lambda s: None, today=TODAY)

    assert [(e["role"], e["filter"], e.get("reason")) for e in pipeline(root)] == [
        ("Junior Project Manager", "skipped", "The posting's location, Home Based - Americas; Home Based - APAC, names none of your "
         "remote regions."),
        ("Senior Data Engineer", "passed", None),
    ]


ONLY_EMEA = "remote_regions: [EMEA]\nonly_remote_regions: true\n"


def test_a_role_skipped_in_one_place_is_reported_where_it_passes_in_the_same_scan(tmp_path):
    root = tracked(tmp_path, GLOBEX, ONLY_EMEA)
    board = globex_board((1, "Backend Engineer", "London"), (2, "Backend Engineer", "Remote - EMEA"), (3, "Backend Engineer", "Paris"))

    report = scan(root, answering(board), wait=lambda s: None, today=TODAY)

    assert [(e["url"][-1], e["location"], e["filter"]) for e in pipeline(root)] == [("1", "London", "skipped"),
                                                                                  ("2", "Remote - EMEA; Paris", "passed")]
    assert [(f.url[-1], f.filter) for f in report.added] == [("1", "skipped"), ("2", "passed")]


def test_a_role_skipped_in_an_earlier_scan_is_reported_when_a_new_posting_of_it_passes(tmp_path):
    root = tracked(tmp_path, GLOBEX, ONLY_EMEA)
    scan(root, answering(globex_board((1, "Backend Engineer", "London"))), wait=lambda s: None, today=TODAY)

    report = scan(root, answering(globex_board((1, "Backend Engineer", "London"), (2, "Backend Engineer", "Remote - EMEA"))),
                  wait=lambda s: None, today=date(2026, 12, 18))

    assert [(f.url[-1], f.location, f.filter) for f in report.added] == [("2", "Remote - EMEA", "passed")]
    assert [(e["url"][-1], e["filter"], e["found"]) for e in pipeline(root)] == [("1", "skipped", "2026-12-17"), ("2", "passed", "2026-12-18")]


def test_a_role_the_user_skipped_by_hand_hides_its_other_postings(tmp_path):
    root = tracked(tmp_path, GLOBEX, ONLY_EMEA)
    (root / "data" / "pipeline.yaml").write_text("- url: https://job-boards.greenhouse.io/globex/jobs/1\n  company: Globex\n"
                                                 "  role: Backend Engineer\n  filter: skipped  # not for me\n", encoding="utf-8")

    report = scan(root, answering(globex_board((1, "Backend Engineer", "London"), (2, "Backend Engineer", "Remote - EMEA"))),
                  wait=lambda s: None, today=TODAY)

    assert report.added == []


def test_a_posting_its_board_no_longer_lists_is_marked_closed_and_open_again_if_it_comes_back(tmp_path):
    root = tracked(tmp_path, GLOBEX)
    scan(root, answering(globex_board((1, "Backend Engineer", "Lisbon"), (2, "Data Engineer", "Lisbon"))), wait=lambda s: None, today=TODAY)

    report = scan(root, answering(globex_board((1, "Backend Engineer", "Lisbon"))), wait=lambda s: None, today=date(2026, 12, 18))

    assert report.closed == 1
    assert [(e["role"], e.get("closed")) for e in pipeline(root)] == [("Backend Engineer", None), ("Data Engineer", date(2026, 12, 18))]
    assert report.added == []

    report = scan(root, answering(globex_board((1, "Backend Engineer", "Lisbon"), (2, "Data Engineer", "Lisbon"))),
                  wait=lambda s: None, today=date(2026, 12, 19))

    assert report.closed == 0
    assert [e.get("closed") for e in pipeline(root)] == [None, None]


def test_a_role_still_listed_under_another_link_is_not_closed(tmp_path):
    root = tracked(tmp_path, GLOBEX)
    scan(root, answering(globex_board((1, "Backend Engineer", "Lisbon"), (2, "Backend Engineer", "Berlin"))), wait=lambda s: None, today=TODAY)

    report = scan(root, answering(globex_board((2, "Backend Engineer", "Berlin"))), wait=lambda s: None, today=TODAY)

    assert report.closed == 0 and "closed" not in pipeline(root)[0]


@pytest.mark.parametrize("answer", [(503, b""), TimeoutError("timed out")])
def test_a_board_that_failed_closes_nothing(tmp_path, answer):
    root = tracked(tmp_path, GLOBEX)
    scan(root, answering(globex_board((1, "Backend Engineer", "Lisbon"))), wait=lambda s: None, today=TODAY)

    report = scan(root, answering(answer), wait=lambda s: None, today=TODAY)

    assert report.closed == 0 and "closed" not in pipeline(root)[0]


def test_a_board_read_only_in_part_closes_nothing(tmp_path):
    root = tracked(tmp_path, "- {name: Globex, board: https://jobs.smartrecruiters.com/Globex1}\n")

    def board(first: int, total: int):
        def opener(url):
            offset = int(url.rpartition("=")[2])
            if offset >= 100:
                return 503, b""
            jobs = [{"id": str(n), "name": f"Dev {n}"} for n in range(first + offset, first + min(offset + 100, total))]
            return 200, json.dumps({"totalFound": total, "content": jobs}).encode()
        return opener

    scan(root, board(0, 2), wait=lambda s: None, today=TODAY)
    report = scan(root, board(500, 300), wait=lambda s: None, today=TODAY)  # its first 100 postings, then a failure

    assert report.partial and report.closed == 0
    assert [e.get("closed") for e in pipeline(root)[:2]] == [None, None]


def test_a_posting_whose_board_was_not_read_stays_as_it_was(tmp_path):
    root = tracked(tmp_path, GLOBEX)
    path = root / "data" / "pipeline.yaml"
    path.write_text("- url: https://jobs.lever.co/hooli/1\n  company: Hooli\n  role: Gone Engineer\n  found: 2026-12-01\n  filter: passed\n",
                    encoding="utf-8")

    scan(root, answering(globex_board((1, "Backend Engineer", "Lisbon"))), wait=lambda s: None, today=TODAY)

    assert "closed" not in pipeline(root)[0]


def test_closing_a_posting_keeps_the_comments_around_it(tmp_path):
    root = tracked(tmp_path, GLOBEX)
    path = root / "data" / "pipeline.yaml"
    path.write_text("- url: https://job-boards.greenhouse.io/globex/jobs/2  # applied by email\n  company: Globex\n  role: Data Engineer\n"
                    "  found: 2026-12-01\n  filter: passed\n# ask Sam\n"
                    "- url: https://job-boards.greenhouse.io/globex/jobs/1\n  company: Globex\n  role: Backend Engineer\n"
                    "  found: 2026-12-01\n  filter: passed\n", encoding="utf-8")

    scan(root, answering(globex_board((1, "Backend Engineer", "Lisbon"))), wait=lambda s: None, today=TODAY)

    text = path.read_text(encoding="utf-8")
    assert text.startswith("- url: https://job-boards.greenhouse.io/globex/jobs/2  # applied by email\n")
    assert "  filter: passed\n  closed: 2026-12-17\n# ask Sam\n- url: https://job-boards.greenhouse.io/globex/jobs/1\n" in text


def test_a_posting_closed_a_month_ago_is_dropped_unless_the_user_wrote_on_it(tmp_path):
    root = tracked(tmp_path, GLOBEX)
    path = root / "data" / "pipeline.yaml"
    entry = "- url: https://job-boards.greenhouse.io/globex/jobs/{n}\n  company: Globex\n  role: Role {n}\n  found: 2026-10-01\n  {rest}\n"
    path.write_text("".join(entry.format(n=n, rest=rest) for n, rest in [
        (2, "filter: passed\n  closed: 2026-11-17"),  # 30 days ago: dropped
        (3, "filter: passed\n  closed: 2026-11-18"),  # 29 days ago: kept
        (4, "filter: passed  # ask Sam\n  closed: 2026-11-01"),  # the user wrote on it: kept
        (5, "filter: skipped\n  reason: too far\n  closed: 2026-11-01"),  # a result the user wrote: kept
    ]), encoding="utf-8")

    report = scan(root, answering(globex_board((1, "Backend Engineer", "Lisbon"))), wait=lambda s: None, today=TODAY)

    assert report.dropped == 1
    assert [e["url"][-1] for e in pipeline(root)] == ["3", "4", "5", "1"]


def test_ctrl_c_stops_a_scan_at_once_while_it_waits_for_a_slow_board(tmp_path):
    import _thread
    import time
    root = tracked(tmp_path, CANONICAL)
    answered = threading.Event()

    def slow(url):
        answered.wait(timeout=10)
        return saved("greenhouse-board.json")

    threading.Timer(0.3, _thread.interrupt_main).start()  # Ctrl+C, as the console sends it
    start = time.monotonic()
    try:
        with pytest.raises(KeyboardInterrupt):
            scan(root, slow, wait=lambda s: None, today=TODAY)
        assert time.monotonic() - start < 3  # not once the board answers: on Windows a wait without a timeout can't be interrupted
        stopped = time.monotonic()
        while any(t.name == "jobfarming-scan-worker" for t in threading.enumerate()) and time.monotonic() - stopped < 1:
            time.sleep(0.05)
        assert not any(t.name == "jobfarming-scan-worker" for t in threading.enumerate())  # its workers stop too
    finally:
        answered.set()


def test_a_job_system_reads_only_a_few_boards_ahead_of_the_one_the_scan_is_taking(tmp_path):
    others = "".join(CANONICAL.replace("canonical", f"acme{n}").replace("Canonical", f"Acme {n}") for n in range(5))
    root = tracked(tmp_path, PALANTIR + others)
    greenhouse_asked, when_lever_answered = [], []

    def opener(url):
        if "lever" in url:
            threading.Event().wait(0.5)  # a slow board, first in the file: the scan waits for it
            when_lever_answered.append(len(greenhouse_asked))
            return saved("lever-board.json")
        greenhouse_asked.append(url)
        return saved("greenhouse-board.json")

    report = scan(root, opener, wait=lambda s: None, today=TODAY)

    assert when_lever_answered == [2]  # the others' answers wait in memory only two at a time
    assert len(greenhouse_asked) == 5 and report.failed == []


def test_a_read_only_seen_list_is_never_replaced(tmp_path):
    import stat

    from jobfarming.search import add_seen
    (tmp_path / "data").mkdir()
    seen = tmp_path / "data" / "seen.txt"
    seen.write_text("https://jobs.lever.co/acme/1\n", encoding="utf-8")
    seen.chmod(stat.S_IREAD)
    try:
        with pytest.raises(PermissionError, match="read-only"):
            add_seen(tmp_path, ["https://jobs.lever.co/acme/2"])
        assert seen.read_text(encoding="utf-8") == "https://jobs.lever.co/acme/1\n"
    finally:
        seen.chmod(stat.S_IREAD | stat.S_IWRITE)


def read_while_written(root: Path) -> list:
    """The pipeline as a program reading it while a scan writes it sees it: on Windows the file can't be opened for the
    moment it is replaced, so it tries again."""
    for _ in range(50):
        try:
            return pipeline(root)
        except PermissionError:
            threading.Event().wait(0.02)
    return pipeline(root)


def test_a_long_scan_saves_what_it_found_so_far_as_it_goes(tmp_path, monkeypatch):
    monkeypatch.setattr("jobfarming.search.scan.SECONDS_BETWEEN_WRITES", 0)
    root = tracked(tmp_path, CANONICAL + CANONICAL.replace("canonical", "acme").replace("Canonical", "Acme"))
    on_disk_when_acme_was_asked = []

    def opener(url):
        if "acme" in url:  # answers once Canonical's postings are on disk, or after 20 seconds
            path, waited = root / "data" / "pipeline.yaml", 0
            while not path.exists() and waited < 200:
                threading.Event().wait(0.1)
                waited += 1
            on_disk_when_acme_was_asked.append([e["company"] for e in read_while_written(root)] if path.exists() else None)
        return saved("greenhouse-board.json")

    scan(root, opener, wait=lambda s: None, today=TODAY)

    assert on_disk_when_acme_was_asked == [["Canonical", "Canonical"]]  # written while the scan waited for Acme's board


def test_a_scan_goes_on_when_a_saved_jobs_state_file_is_broken(tmp_path):
    root = tracked(tmp_path, CANONICAL)
    broken = root / "data" / "jobs" / "globex-backend-engineer"
    broken.mkdir(parents=True)
    (broken / "state.yaml").write_text("company: [Globex\n", encoding="utf-8")

    report = scan(root, answering(saved("greenhouse-board.json")), wait=lambda s: None, today=TODAY)

    assert len(report.added) == 2 and report.failed == []


def test_a_scan_stopped_partway_asks_for_no_more_boards(tmp_path):
    import time
    lever = "".join(PALANTIR.replace("palantir", f"hooli{n}").replace("Palantir Technologies", f"Hooli {n}") for n in range(5))
    root = tracked(tmp_path, lever)
    asked = []

    def opener(url):
        asked.append(url)
        if "hooli0" in url:
            raise KeyboardInterrupt
        return saved("lever-board.json")

    with pytest.raises(KeyboardInterrupt):
        scan(root, opener, wait=lambda s: None, today=TODAY)
    time.sleep(0.5)  # time enough for a worker that went on

    assert len(asked) <= 2  # the one stopped at, and at most the one read ahead


def test_a_closed_day_an_earlier_scan_wrote_as_an_alias_is_written_out_in_full(tmp_path):
    root = tracked(tmp_path, GLOBEX)
    path = root / "data" / "pipeline.yaml"
    entry = "- url: https://job-boards.greenhouse.io/globex/jobs/{n}\n  company: Globex\n  role: Role {n}\n  found: '2026-12-01'\n  filter: passed\n"
    path.write_text(entry.format(n=2) + "  closed: &id001 2026-12-10\n" + entry.format(n=3) + "  closed: *id001\n", encoding="utf-8")

    scan(root, answering(globex_board((1, "Backend Engineer", "Lisbon"))), wait=lambda s: None, today=TODAY)

    text = path.read_text(encoding="utf-8")
    assert "&id" not in text and "*id" not in text
    assert [(e["url"][-1], e.get("closed")) for e in pipeline(root)] == [("2", date(2026, 12, 10)), ("3", date(2026, 12, 10)), ("1", None)]


def closed_entry(n: int, rest: str = "") -> str:
    return (f"- url: https://job-boards.greenhouse.io/globex/jobs/{n}\n  company: Globex\n  role: Role {n}\n  found: '2026-10-01'\n"
            f"  filter: passed\n  closed: 2026-11-01\n{rest}")


@pytest.mark.parametrize("text, kept", [
    (closed_entry(2) + "# keep 3: recruiter replied\n" + closed_entry(3), "# keep 3: recruiter replied\n- url: https://job-boards.greenhouse.io/globex/jobs/3\n"),
    ("# keep 2: recruiter replied\n" + closed_entry(2) + closed_entry(3), "# keep 2: recruiter replied\n- url: https://job-boards.greenhouse.io/globex/jobs/2\n"),
])
def test_a_posting_closed_long_ago_with_a_comment_above_it_is_kept_with_its_comment(tmp_path, text, kept):
    root = tracked(tmp_path, GLOBEX)
    path = root / "data" / "pipeline.yaml"
    path.write_text(text, encoding="utf-8")

    report = scan(root, answering(globex_board((1, "Backend Engineer", "Lisbon"))), wait=lambda s: None, today=TODAY)

    assert report.dropped == 1
    assert kept in path.read_text(encoding="utf-8")
    assert len(pipeline(root)) == 2


@pytest.mark.parametrize("rest", ["  note: call Sam\n", "  closed: last week\n"])
def test_a_closed_posting_the_user_added_a_field_to_or_whose_day_is_not_a_date_is_kept(tmp_path, rest):
    root = tracked(tmp_path, GLOBEX)
    entry = closed_entry(2).replace("  closed: 2026-11-01\n", "") + ("  closed: 2026-11-01\n" if "note" in rest else "") + rest
    (root / "data" / "pipeline.yaml").write_text(entry, encoding="utf-8")

    report = scan(root, answering(globex_board((1, "Backend Engineer", "Lisbon"))), wait=lambda s: None, today=TODAY)

    assert report.dropped == 0
    assert pipeline(root)[0]["url"].endswith("/2")


def test_a_board_that_comes_back_empty_closes_nothing(tmp_path):
    root = tracked(tmp_path, GLOBEX)
    scan(root, answering(globex_board((1, "Backend Engineer", "Lisbon"))), wait=lambda s: None, today=TODAY)

    report = scan(root, answering(globex_board()), wait=lambda s: None, today=TODAY)

    assert report.closed == 0 and "closed" not in pipeline(root)[0]


def test_a_posting_added_from_elsewhere_is_saved_without_its_tracking_parameters(tmp_path):
    from jobfarming.search import Found, add_to_pipeline
    (tmp_path / "data").mkdir()
    link = "https://jobs.example.com/careers/42?utm_source=linkedin&id=42&utm_medium=social&gh_src=x&ref=linkedin"

    add_to_pipeline(tmp_path, [Found(link, "Globex", "Backend Engineer", None, "2026-12-17", "passed")])

    assert [e["url"] for e in pipeline(tmp_path)] == ["https://jobs.example.com/careers/42?id=42"]


LONG = "The posting's location, Berlin, names none of your remote regions (Worldwide, Global (any), EMEA)."


@pytest.mark.parametrize("reason, now", [
    (LONG, "The posting's location, Berlin, names none of your remote regions."),
    (LONG + " The posting is 50 days old; your limit is 30.",
     "The posting's location, Berlin, names none of your remote regions. The posting is 50 days old; your limit is 30."),
    ("Too far: " + LONG, "Too far: " + LONG),  # the user's own words stay
])
def test_a_reason_an_earlier_scan_wrote_with_every_remote_region_is_written_short(tmp_path, reason, now):
    root = tracked(tmp_path, GLOBEX)
    (root / "data" / "pipeline.yaml").write_text(closed_entry(2).replace("filter: passed", f"filter: skipped\n  reason: \"{reason}\""),
                                                 encoding="utf-8")

    scan(root, answering(globex_board((1, "Backend Engineer", "Lisbon"))), wait=lambda s: None, today=date(2026, 11, 2))

    assert pipeline(root)[0]["reason"] == now


def test_a_posting_no_board_lists_by_its_link_is_checked_again_from_what_the_pipeline_saved(tmp_path):
    root = tracked(tmp_path, GLOBEX, "title_keywords: [manager]\n")
    path = root / "data" / "pipeline.yaml"
    path.write_text("- url: https://remotive.com/remote-jobs/product/data-engineer-9\n  company: Hooli\n  role: Data Engineer\n"
                    "  location: Worldwide\n  found: '2026-12-01'\n  filter: passed\n  via: Remotive\n"
                    "- url: https://job-boards.greenhouse.io/globex/jobs/1\n  company: Globex\n  role: Backend Engineer\n"
                    "  found: '2026-12-01'\n  filter: passed\n", encoding="utf-8")

    report = scan(root, answering(globex_board((2, "Backend Engineer", "Lisbon"))), wait=lambda s: None, today=TODAY)

    assert [(f.role, f.filter) for f in report.rechecked] == [("Data Engineer", "skipped"), ("Backend Engineer", "skipped")]
    assert [(e["filter"], e.get("reason"), "closed" in e) for e in pipeline(root)] == [
        ("skipped", "The title has none of your title keywords.", False),
        ("skipped", "The title has none of your title keywords.", False),  # listed again under another link: still open
    ]


def test_a_skip_only_a_postings_text_can_tell_stays_when_it_is_checked_again_from_what_the_pipeline_saved(tmp_path):
    root = tracked(tmp_path, GLOBEX, "max_years_required: 3\ntitle_keywords: [engineer]\n")
    path = root / "data" / "pipeline.yaml"
    path.write_text("- url: https://jobs.lever.co/hooli/1\n  company: Hooli\n  role: Data Engineer\n  found: '2026-12-01'\n"
                    "  filter: skipped\n  reason: 'The job asks for 8+ years of experience; your limit is 3. The title has none of your "
                    "title keywords: manager.'\n", encoding="utf-8")

    scan(root, answering(globex_board()), wait=lambda s: None, today=TODAY)

    assert [(e["filter"], e["reason"]) for e in pipeline(root)] == [("skipped", "The job asks for 8+ years of experience; your limit is 3.")]

    (root / "data" / "profile" / "preferences.yaml").write_text("title_keywords: [engineer]\n", encoding="utf-8")
    report = scan(root, answering(globex_board()), wait=lambda s: None, today=TODAY)

    assert [(e["filter"], e.get("reason")) for e in pipeline(root)] == [("passed", None)]  # the years filter was taken off
    assert [f.filter for f in report.rechecked] == ["passed"]


def test_a_posting_of_a_role_saved_as_a_job_no_longer_counts_as_passed(tmp_path):
    root = tracked(tmp_path, GLOBEX)
    scan(root, answering(globex_board((1, "Backend Engineer", "Lisbon"))), wait=lambda s: None, today=TODAY)
    add_job(root, "Globex", "Backend Engineer", "Saved.\n", url="https://job-boards.greenhouse.io/globex/jobs/9")

    report = scan(root, answering(globex_board((1, "Backend Engineer", "Lisbon"))), wait=lambda s: None, today=TODAY)

    assert [(e["filter"], e.get("reason")) for e in pipeline(root)] == [("skipped", "You've already saved this role as a job.")]
    assert [f.filter for f in report.rechecked] == ["skipped"]


def test_an_entry_whose_link_is_a_list_is_kept_and_the_scan_goes_on(tmp_path):
    root = tracked(tmp_path, GLOBEX)
    (root / "data" / "pipeline.yaml").write_text("- url: [a, b]\n  role: Odd\n", encoding="utf-8")

    report = scan(root, answering(globex_board((1, "Backend Engineer", "Lisbon"))), wait=lambda s: None, today=TODAY)

    assert len(report.added) == 1 and pipeline(root)[0] == {"url": ["a", "b"], "role": "Odd"}


def test_with_no_preferences_a_scan_leaves_every_skip_as_it_was(tmp_path):
    root = tracked(tmp_path, GLOBEX)
    (root / "data" / "pipeline.yaml").write_text(
        "- url: https://jobs.lever.co/hooli/1\n  company: Hooli\n  role: Data Engineer\n  found: '2026-12-01'\n  filter: skipped\n"
        "  reason: 'The job asks for 8+ years of experience; your limit is 3.'\n", encoding="utf-8")

    report = scan(root, answering(globex_board()), wait=lambda s: None, today=TODAY)

    assert report.rechecked == [] and pipeline(root)[0]["filter"] == "skipped"


def test_a_comment_indented_under_a_closed_posting_keeps_it_and_stays_under_it(tmp_path):
    root = tracked(tmp_path, GLOBEX)
    path = root / "data" / "pipeline.yaml"
    path.write_text(closed_entry(2, "  # applied via referral, keep\n") + closed_entry(3), encoding="utf-8")

    report = scan(root, answering(globex_board((1, "Backend Engineer", "Lisbon"))), wait=lambda s: None, today=TODAY)

    assert report.dropped == 1
    assert "  closed: 2026-11-01\n  # applied via referral, keep\n- url: https://job-boards.greenhouse.io/globex/jobs/1\n" in path.read_text(
        encoding="utf-8")  # 3 is gone, and the note stays under 2
    assert [e["url"][-1] for e in pipeline(root)] == ["2", "1"]


def test_a_pipeline_windows_cant_replace_for_a_moment_is_written_once_it_can(tmp_path, monkeypatch):
    import os
    root = tracked(tmp_path, CANONICAL)
    replace, refused = os.replace, []

    def busy(src, dst):  # as when another program reads the file at that moment
        if not refused:
            refused.append(dst)
            raise PermissionError(13, "Access is denied", str(dst))
        replace(src, dst)

    monkeypatch.setattr(os, "replace", busy)
    report = scan(root, answering(saved("greenhouse-board.json")), wait=lambda s: None, today=TODAY)

    assert refused and len(report.added) == 2 and len(pipeline(root)) == 2


# The pipeline file's own guarantees: what a scan didn't change stays as written, comments stay, new postings fit the file.

def open_entry(n: int) -> str:
    return (f"- url: https://job-boards.greenhouse.io/globex/jobs/{n}\n  company: Globex\n  role: Role {n}\n  found: '2026-12-01'\n"
            "  filter: passed\n")


def test_an_entry_the_scan_did_not_change_keeps_its_text_byte_for_byte(tmp_path):
    root = tracked(tmp_path, GLOBEX)
    path = root / "data" / "pipeline.yaml"
    text = ('- url: https://jobs.lever.co/hooli/1\n  company: "Hooli"\n  role: "Backend Engineer"\n  found: "2026-12-01"\n'
            "  filter: passed\n")
    path.write_bytes(text.encode())

    report = scan(root, answering(globex_board((1, "Backend Engineer", "Lisbon"))), wait=lambda s: None, today=TODAY)

    assert len(report.added) == 1
    assert path.read_bytes().startswith(text.encode()) and len(pipeline(root)) == 2


@pytest.mark.parametrize("change", ["close", "recheck"])
@pytest.mark.parametrize("before", ["", open_entry(3)])  # the first entry, or a later one
def test_closing_or_checking_again_an_entry_keeps_the_comment_line_above_it(tmp_path, change, before):
    root = tracked(tmp_path, GLOBEX, "title_keywords: [manager]\n" if change == "recheck" else None)
    path = root / "data" / "pipeline.yaml"
    path.write_text(before + "# ask Sam\n" + open_entry(2), encoding="utf-8")
    board = globex_board((3, "Role 3", "Lisbon")) if change == "close" else globex_board((2, "Role 2", "Lisbon"), (3, "Role 3", "Lisbon"))

    scan(root, answering(board), wait=lambda s: None, today=TODAY)

    text = path.read_text(encoding="utf-8")
    assert "# ask Sam\n- url: https://job-boards.greenhouse.io/globex/jobs/2\n" in text
    entry = next(e for e in pipeline(root) if e["url"].endswith("/2"))
    assert (entry.get("closed"), entry["filter"]) == ((TODAY, "passed") if change == "close" else (None, "skipped"))


def test_a_pipeline_with_no_final_newline_gets_new_postings_on_their_own_lines(tmp_path):
    root = tracked(tmp_path, GLOBEX)
    path = root / "data" / "pipeline.yaml"
    old = "- url: https://jobs.lever.co/hooli/1\n  company: Hooli\n  role: Data Engineer\n  filter: passed"
    path.write_bytes(old.encode())

    scan(root, answering(globex_board((1, "Backend Engineer", "Lisbon"))), wait=lambda s: None, today=TODAY)

    assert path.read_bytes().startswith(f"{old}\n- url: ".encode())  # the file's own line ending
    assert [e["role"] for e in pipeline(root)] == ["Data Engineer", "Backend Engineer"]


def test_comment_lines_at_the_end_of_the_pipeline_survive_a_write(tmp_path):
    root = tracked(tmp_path, GLOBEX)
    path = root / "data" / "pipeline.yaml"
    path.write_text(open_entry(5) + "# the rest next week\n", encoding="utf-8")

    scan(root, answering(globex_board((1, "Backend Engineer", "Lisbon"))), wait=lambda s: None, today=TODAY)

    assert "# the rest next week" in path.read_text(encoding="utf-8") and len(pipeline(root)) == 2


@pytest.mark.parametrize("newline", ["\n", "\r\n"])
def test_new_postings_use_the_line_endings_of_the_file(tmp_path, newline):
    root = tracked(tmp_path, GLOBEX)
    path = root / "data" / "pipeline.yaml"
    path.write_bytes(open_entry(5).replace("\n", newline).encode())

    scan(root, answering(globex_board((1, "Backend Engineer", "Lisbon"))), wait=lambda s: None, today=TODAY)

    data = path.read_bytes()
    assert len(pipeline(root)) == 2
    assert (b"\r" not in data) if newline == "\n" else (data.count(b"\n") == data.count(b"\r\n"))


def test_a_pipeline_read_whole_keeps_closed_entries_the_user_commented_on(tmp_path):
    root = tracked(tmp_path, GLOBEX)
    path = root / "data" / "pipeline.yaml"
    path.write_text("---\n# keep 2\n" + closed_entry(2) + closed_entry(3).replace("closed: 2026-11-01", "closed: 2026-11-01  # keep 3")
                    + "# keep 4\n" + closed_entry(4) + closed_entry(5), encoding="utf-8")

    report = scan(root, answering(globex_board((1, "Backend Engineer", "Lisbon"))), wait=lambda s: None, today=TODAY)

    assert report.dropped == 1
    assert [e["url"][-1] for e in pipeline(root)] == ["2", "3", "4", "1"]


HOOLI = "- url: https://jobs.lever.co/hooli/1\n  company: Hooli\n  role: Product Manager\n  found: '2026-12-01'\n  filter: skipped\n"


@pytest.mark.parametrize("preferences, reason", [
    ("remote_regions: [EMEA]\nonly_remote_regions: true\n", "The description says “Remote, Germany”, naming none of your remote regions."),
    ("max_posting_age_days: 30\n", "The posting is 50 days old; your limit is 30."),
    ("blocked_location_phrases: [US only]\n", "The description says “US only”, one of your blocked location phrases."),
    ("max_years_required: 3\n", "The job asks for 8+ years of experience; your limit is 3."),
])
def test_checking_again_from_saved_fields_keeps_a_skip_only_the_postings_text_could_tell(tmp_path, preferences, reason):
    root = tracked(tmp_path, GLOBEX, preferences)
    (root / "data" / "pipeline.yaml").write_text(HOOLI + f"  reason: {json.dumps(reason, ensure_ascii=False)}\n", encoding="utf-8")

    scan(root, answering(globex_board()), wait=lambda s: None, today=TODAY)

    assert [(e["filter"], e["reason"]) for e in pipeline(root)] == [("skipped", reason)]


def test_a_kept_skip_and_a_new_one_are_given_in_the_filters_order(tmp_path):
    root = tracked(tmp_path, GLOBEX, "max_posting_age_days: 30\nmax_years_required: 3\ntitle_keywords: [engineer]\n")
    reason = "The posting is 50 days old; your limit is 30."
    (root / "data" / "pipeline.yaml").write_text(HOOLI + f"  reason: '{reason}'\n", encoding="utf-8")

    scan(root, answering(globex_board()), wait=lambda s: None, today=TODAY)

    assert pipeline(root)[0]["reason"] == "The title has none of your title keywords. " + reason


def test_a_scan_saves_a_boards_link_without_its_tracking_parameters(tmp_path):
    root = tracked(tmp_path, GLOBEX)
    board = json.loads(globex_board((1, "Backend Engineer", "Lisbon"))[1])
    board["jobs"][0]["absolute_url"] = "https://job-boards.greenhouse.io/globex/jobs/1?utm_source=x&gh_src=y"

    scan(root, answering((200, json.dumps(board).encode())), wait=lambda s: None, today=TODAY)

    assert [e["url"] for e in pipeline(root)] == ["https://job-boards.greenhouse.io/globex/jobs/1"]


@pytest.mark.parametrize("newline", ["\n", "\r\n"])
@pytest.mark.parametrize("start", ["", "---\n"])  # read entry by entry, and read whole through ruamel
def test_an_alias_under_a_comment_line_is_written_out_in_full_even_when_nothing_else_changed(tmp_path, start, newline):
    root = tracked(tmp_path, GLOBEX)
    path = root / "data" / "pipeline.yaml"
    text = start + (closed_entry(2).replace("closed: 2026-11-01", "closed: &id001 2026-12-10") + "# my note\n"
            + closed_entry(3).replace("closed: 2026-11-01", "closed: *id001") + closed_entry(4).replace("closed: 2026-11-01", "closed: *id001"))
    path.write_bytes(text.replace("\n", newline).encode())

    scan(root, answering(globex_board()), wait=lambda s: None, today=TODAY)

    written = path.read_bytes().decode()
    assert "*id001" not in written and "&id001" not in written and "# my note" in written
    assert ("\r\n" in written) == (newline == "\r\n")  # the file's own line endings, on every system
    assert [e["closed"] for e in pipeline(root)[:3]] == [date(2026, 12, 10)] * 3


def test_an_alias_the_pipeline_never_defined_is_reported_with_its_file(tmp_path):
    root = tracked(tmp_path, GLOBEX)
    (root / "data" / "pipeline.yaml").write_text(open_entry(2) + "  closed: *nope\n", encoding="utf-8")

    with pytest.raises(ScanError) as e:
        scan(root, answering(globex_board()), wait=lambda s: None, today=TODAY)

    assert str(e.value) == ("data/pipeline.yaml line 6 uses *nope, but the entry that defined it is gone: write the day it was closed in full, "
                            "like closed: 2026-12-01.")


def test_a_pipeline_whose_closing_days_are_aliases_is_written_out_in_full_even_when_nothing_else_changed(tmp_path):
    root = tracked(tmp_path, GLOBEX)
    path = root / "data" / "pipeline.yaml"
    path.write_text(closed_entry(2).replace("closed: 2026-11-01", "closed: &id001 2026-12-10")
                    + closed_entry(3).replace("closed: 2026-11-01", "closed: *id001"), encoding="utf-8")

    scan(root, answering(globex_board()), wait=lambda s: None, today=TODAY)

    assert "*id001" not in path.read_text(encoding="utf-8") and [e["closed"] for e in pipeline(root)] == [date(2026, 12, 10)] * 2


def test_quoted_words_that_look_like_other_values_and_odd_spacing_come_back_as_written(tmp_path):
    root = tracked(tmp_path, GLOBEX)
    entry = closed_entry(2).replace("company: Globex", 'company: "True"').replace("role: Role 2", 'role: "null"')
    entry += closed_entry(3).replace("role: Role 3", "role: 'Role 3 '") + closed_entry(4).replace("role: Role 4", 'role: "Role\\t4"')
    (root / "data" / "pipeline.yaml").write_text(entry.replace("closed: 2026-11-01", "closed: 2026-12-10"), encoding="utf-8")

    scan(root, answering(globex_board((2, "null", "Lisbon"))), wait=lambda s: None, today=TODAY)  # 2 opens again, so it is written

    assert [(e["company"], e["role"]) for e in pipeline(root)[:3]] == [("True", "null"), ("Globex", "Role 3 "), ("Globex", "Role\t4")]


def test_a_blank_line_inside_an_entry_is_not_a_comment(tmp_path):
    root = tracked(tmp_path, GLOBEX)
    (root / "data" / "pipeline.yaml").write_text(closed_entry(2).replace("  role:", "\n  role:") + open_entry(3), encoding="utf-8")

    report = scan(root, answering(globex_board((3, "Role 3", "Lisbon"))), wait=lambda s: None, today=TODAY)

    assert report.dropped == 1 and [e["url"][-1] for e in pipeline(root)] == ["3"]


def test_a_key_written_twice_in_an_entry_is_reported(tmp_path):
    root = tracked(tmp_path, GLOBEX)
    (root / "data" / "pipeline.yaml").write_text(open_entry(2) + "  role: Other\n", encoding="utf-8")

    with pytest.raises(ScanError, match="data/pipeline.yaml"):
        scan(root, answering(globex_board()), wait=lambda s: None, today=TODAY)


def test_a_read_only_pipeline_is_refused_at_once_and_left_as_it_was(tmp_path):
    import stat
    import time
    root = tracked(tmp_path, GLOBEX)
    path = root / "data" / "pipeline.yaml"
    path.write_text(open_entry(5), encoding="utf-8")
    before = path.read_bytes()
    path.chmod(stat.S_IREAD)
    try:
        start = time.monotonic()
        with pytest.raises(PermissionError, match="read-only"):
            scan(root, answering(globex_board((1, "Backend Engineer", "Lisbon"))), wait=lambda s: None, today=TODAY)
        assert time.monotonic() - start < 1.5  # not tried again as a file another program holds would be
        assert path.read_bytes() == before
    finally:
        path.chmod(stat.S_IREAD | stat.S_IWRITE)


@pytest.mark.parametrize("reason, now", [
    ("The title has none of your title keywords: product manager, program manager, AI Engineer.",
     "The title has none of your title keywords."),
    ("The posting's location, " + ", ".join(["Albania"] * 30) + ", names none of your remote regions.",
     "The posting's location, " + (", ".join(["Albania"] * 30))[:79].rstrip() + "…, names none of your remote regions."),
])
def test_a_long_reason_an_earlier_scan_wrote_is_written_short(tmp_path, reason, now):
    root = tracked(tmp_path, GLOBEX)
    (root / "data" / "pipeline.yaml").write_text(closed_entry(2).replace("filter: passed", f"filter: skipped\n  reason: \"{reason}\""),
                                                 encoding="utf-8")

    scan(root, answering(globex_board((1, "Backend Engineer", "Lisbon"))), wait=lambda s: None, today=date(2026, 11, 2))

    assert pipeline(root)[0]["reason"] == now


def test_a_long_location_is_quoted_short_in_a_reason():
    from jobfarming.profile import Preferences
    from jobfarming.search.filters import passes_filters
    where = ", ".join(["Albania", "Bulgaria", "Croatia"] * 20)
    job = {"company": "Globex", "role": "PM", "description": "", "location": where}

    _, hits = passes_filters(job, Preferences(remote_regions=["Pakistan"], only_remote_regions=True))

    assert hits[0].job_says == where and len(hits[0].reason) < 150 and "…" in hits[0].reason


@pytest.mark.parametrize("url, via, skipped", [
    ("https://startup.jobs/product-manager-hooli-1", None, True),  # a site no scan reads
    ("https://remoteok.com/remote-jobs/remote-product-manager-hooli-1", "RemoteOK", True),  # a feed that no longer lists it
    ("https://job-boards.greenhouse.io/globex/jobs/9", None, False),  # its board is tracked: it closes when it goes
])
def test_a_posting_no_scan_can_read_again_found_longer_ago_than_your_limit_is_skipped_as_too_old(tmp_path, url, via, skipped):
    root = tracked(tmp_path, GLOBEX, "max_posting_age_days: 30\n")
    (root / "data" / "pipeline.yaml").write_text(
        f"- url: {url}\n  company: Hooli\n  role: Product Manager\n  found: '2026-10-01'\n  filter: passed\n"
        + (f"  via: {via}\n" if via else ""), encoding="utf-8")

    scan(root, by_system(greenhouse=(503, b"")), wait=lambda s: None, today=TODAY)

    entry = pipeline(root)[0]
    if skipped:
        assert (entry["filter"], entry["reason"]) == ("skipped", "Found more than 30 days ago, and no board or feed a scan reads "
                                                                 "lists it now.")
    else:
        assert entry["filter"] == "passed"


def test_a_role_too_long_to_be_a_job_title_is_skipped(tmp_path):
    root = tracked(tmp_path, GLOBEX)
    role = "Mastra | Remote | We are hiring engineers who love TypeScript and agents, " * 3

    scan(root, answering(globex_board((1, role.strip(), "Lisbon"))), wait=lambda s: None, today=TODAY)

    assert [(e["filter"], e["reason"]) for e in pipeline(root)] == [("skipped", "The title is over 120 characters: not a job title.")]


def test_a_large_board_tells_how_many_postings_it_has_checked_every_thousand(tmp_path):
    root = tracked(tmp_path, GLOBEX)
    told = []

    scan(root, answering(globex_board(*((n, f"Engineer {n}", "Lisbon") for n in range(1, 2501)))), wait=lambda s: None,
         today=TODAY, progress=told.append)

    assert told == ["1,000 of 2,500 postings checked", "2,000 of 2,500 postings checked"]


def test_a_board_slow_to_answer_tells_it_is_still_being_read(tmp_path, monkeypatch):
    monkeypatch.setattr("jobfarming.search.scan.PROGRESS_SECONDS", 0.1)
    root = tracked(tmp_path, GLOBEX)
    told = []

    def slow(url: str) -> tuple[int, bytes]:
        start = time.monotonic()
        while len(told) < 2 and time.monotonic() - start < 5:  # answers once two lines are told, however the threads are timed
            threading.Event().wait(0.02)
        return globex_board((1, "Engineer", "Lisbon"))

    scan(root, slow, wait=lambda s: None, today=TODAY, progress=told.append)

    assert 2 <= len(told) and all(re.fullmatch(r"still reading, \d+ s so far", line) for line in told)


def test_an_alias_used_as_a_whole_entry_whose_anchor_is_gone_is_reported(tmp_path):
    root = tracked(tmp_path, GLOBEX)
    (root / "data" / "pipeline.yaml").write_text(open_entry(2) + "- *nope\n", encoding="utf-8")

    with pytest.raises(ScanError, match=r"line 6 uses \*nope, but the entry that defined it is gone: write that entry out in full, "
                                        r"or delete the line\."):
        scan(root, answering(globex_board()), wait=lambda s: None, today=TODAY)


TOO_OLD = "- url: {url}\n  company: Hooli\n  role: Product Manager\n  found: '2026-10-01'\n  filter: skipped\n" \
          "  reason: Found more than 30 days ago, and no board or feed a scan reads lists it now.\n  via: RemoteOK\n"


def test_a_posting_skipped_as_too_old_stays_skipped_while_its_feed_fails(tmp_path):
    root = tracked(tmp_path, "[]\n", "max_posting_age_days: 30\n")
    (root / "data" / "feeds.yaml").write_text("- remoteok\n", encoding="utf-8")
    (root / "data" / "pipeline.yaml").write_text(TOO_OLD.format(url="https://remoteok.com/remote-jobs/hooli-1"), encoding="utf-8")

    report = scan(root, answering((503, b"")), wait=lambda s: None, today=TODAY)

    assert pipeline(root)[0]["filter"] == "skipped" and report.rechecked == []


def test_a_posting_skipped_as_too_old_is_not_written_again_a_day_later(tmp_path):
    root = tracked(tmp_path, GLOBEX, "max_posting_age_days: 30\n")
    path = root / "data" / "pipeline.yaml"
    path.write_text(TOO_OLD.format(url="https://startup.jobs/hooli-1"), encoding="utf-8")
    scan(root, answering(globex_board()), wait=lambda s: None, today=TODAY)
    before = path.stat().st_mtime_ns

    scan(root, answering(globex_board()), wait=lambda s: None, today=date(2026, 12, 18))

    assert path.stat().st_mtime_ns == before


def test_a_posting_its_board_no_longer_lists_is_closed_not_also_skipped_as_too_old(tmp_path):
    root = tracked(tmp_path, GLOBEX, "max_posting_age_days: 30\n")
    (root / "data" / "pipeline.yaml").write_text(
        "- url: https://job-boards.greenhouse.io/globex/jobs/9\n  company: Globex\n  role: Product Manager\n"
        "  found: '2026-10-01'\n  filter: passed\n", encoding="utf-8")

    report = scan(root, answering(globex_board((1, "Backend Engineer", "Lisbon"))), wait=lambda s: None, today=TODAY)

    entry = next(e for e in pipeline(root) if e["url"].endswith("/9"))
    assert (entry["filter"], "closed" in entry, report.closed, report.rechecked) == ("passed", True, 1, [])


def test_a_board_that_takes_longer_than_the_deadline_fails_and_the_scan_goes_on(tmp_path, monkeypatch):
    monkeypatch.setattr("jobfarming.search.scan.BOARD_DEADLINE_SECONDS", 0.3)
    root = tracked(tmp_path, GLOBEX + "- {name: Initech, board: https://job-boards.greenhouse.io/initech}\n")
    never = threading.Event()

    def opener(url: str) -> tuple[int, bytes]:
        if "globex" in url:
            never.wait(5)
        return globex_board((1, "Backend Engineer", "Lisbon"))

    try:
        report = scan(root, opener, wait=lambda s: None, today=TODAY)
    finally:
        never.set()

    assert len(report.failed) == 1, report.failed
    assert [name for name, _ in report.failed] == ["Globex"] and "run the scan again later" in report.failed[0][1]
    assert report.read == 1


def old_entry(url: str, found: str = "2026-10-01", via: str | None = None, reason: str | None = None) -> str:
    return (f"- url: {url}\n  company: Hooli\n  role: Product Manager\n  found: '{found}'\n"
            + (f"  filter: skipped\n  reason: '{reason}'\n" if reason else "  filter: passed\n") + (f"  via: {via}\n" if via else ""))


def test_a_posting_on_a_board_read_only_in_part_is_not_skipped_as_too_old(tmp_path):
    root = tracked(tmp_path, "- {name: Globex, board: https://jobs.smartrecruiters.com/Globex1}\n", "max_posting_age_days: 30\n")
    (root / "data" / "pipeline.yaml").write_text(old_entry("https://jobs.smartrecruiters.com/Globex1/999"), encoding="utf-8")

    def opener(url):
        if int(url.rpartition("=")[2]) >= 100:
            return 503, b""
        return 200, json.dumps({"totalFound": 300, "content": [{"id": str(n), "name": f"Dev {n}"} for n in range(100)]}).encode()

    report = scan(root, opener, wait=lambda s: None, today=TODAY)

    assert report.partial and pipeline(root)[0]["filter"] == "passed"


def test_a_posting_from_a_feed_that_failed_is_not_skipped_as_too_old(tmp_path):
    root = tracked(tmp_path, "[]\n", "max_posting_age_days: 30\n")
    (root / "data" / "feeds.yaml").write_text("- remoteok\n", encoding="utf-8")
    (root / "data" / "pipeline.yaml").write_text(old_entry("https://remoteok.com/remote-jobs/hooli-1", via="RemoteOK"), encoding="utf-8")

    scan(root, answering((503, b"")), wait=lambda s: None, today=TODAY)

    assert pipeline(root)[0]["filter"] == "passed"


def test_a_posting_of_a_board_tracked_in_other_spelling_that_failed_is_not_skipped_as_too_old(tmp_path):
    root = tracked(tmp_path, "- {name: Globex, board: https://job-boards.greenhouse.io/Globex/}\n", "max_posting_age_days: 30\n")
    (root / "data" / "pipeline.yaml").write_text(old_entry("https://job-boards.greenhouse.io/globex/jobs/9"), encoding="utf-8")

    scan(root, answering((503, b"")), wait=lambda s: None, today=TODAY)

    assert pipeline(root)[0]["filter"] == "passed"


@pytest.mark.parametrize("found, skipped", [("2026-11-17", False), ("2026-11-16", True)])  # 30 and 31 days before TODAY
def test_a_posting_found_exactly_your_limit_ago_is_not_too_old(tmp_path, found, skipped):
    root = tracked(tmp_path, GLOBEX, "max_posting_age_days: 30\n")
    (root / "data" / "pipeline.yaml").write_text(old_entry("https://startup.jobs/hooli-1", found=found), encoding="utf-8")

    scan(root, answering(globex_board()), wait=lambda s: None, today=TODAY)

    assert pipeline(root)[0]["filter"] == ("skipped" if skipped else "passed")


def test_a_posting_already_skipped_for_its_age_keeps_that_reason_alone(tmp_path):
    root = tracked(tmp_path, GLOBEX, "max_posting_age_days: 30\n")
    reason = "The posting is 50 days old; your limit is 30."
    (root / "data" / "pipeline.yaml").write_text(old_entry("https://startup.jobs/hooli-1", reason=reason), encoding="utf-8")

    scan(root, answering(globex_board()), wait=lambda s: None, today=TODAY)

    assert pipeline(root)[0]["reason"] == reason


def test_the_entry_of_a_saved_job_is_marked_as_saved_without_being_news(tmp_path):
    root = tracked(tmp_path, GLOBEX)
    scan(root, answering(globex_board((9, "Backend Engineer", "Lisbon"))), wait=lambda s: None, today=TODAY)
    add_job(root, "Globex", "Backend Engineer", "Saved.\n", url="https://job-boards.greenhouse.io/globex/jobs/9")

    report = scan(root, answering(globex_board()), wait=lambda s: None, today=TODAY)

    assert [(e["filter"], e.get("reason")) for e in pipeline(root)] == [("skipped", "You've already saved this role as a job.")]
    assert report.added == [] and report.rechecked == []


@pytest.mark.parametrize("length, skipped", [(120, False), (121, True)])
def test_a_title_of_up_to_120_characters_is_a_title(tmp_path, length, skipped):
    root = tracked(tmp_path, GLOBEX)

    scan(root, answering(globex_board((1, "E" * length, "Lisbon"))), wait=lambda s: None, today=TODAY)

    assert pipeline(root)[0]["filter"] == ("skipped" if skipped else "passed")


def test_a_passed_entry_with_a_title_too_long_is_skipped_on_the_next_scan(tmp_path):
    root = tracked(tmp_path, GLOBEX)
    (root / "data" / "pipeline.yaml").write_text(open_entry(5).replace("Role 5", "R" * 130), encoding="utf-8")

    scan(root, answering(globex_board()), wait=lambda s: None, today=TODAY)

    assert (pipeline(root)[0]["filter"], pipeline(root)[0]["reason"]) == ("skipped", "The title is over 120 characters: not a job title.")


def test_a_pipeline_another_program_holds_for_a_moment_is_still_written(tmp_path, monkeypatch):
    import os
    root = tracked(tmp_path, GLOBEX)
    real, refused = os.replace, []

    def replace(src, dst):
        if len(refused) < 5:
            refused.append(dst)
            raise PermissionError(13, "the file is open in another program", str(dst))
        return real(src, dst)

    monkeypatch.setattr("jobfarming.basics.os.replace", replace)

    scan(root, answering(globex_board((1, "Backend Engineer", "Lisbon"))), wait=lambda s: None, today=TODAY)

    assert len(refused) == 5 and [e["url"][-1] for e in pipeline(root)] == ["1"]


REGIONS = "remote_regions: [Worldwide, Anywhere, Pakistan, EMEA]\nonly_remote_regions: true\n"


def test_an_entry_from_a_feed_no_scan_reads_is_checked_again_with_its_title(tmp_path):
    root = tracked(tmp_path, GLOBEX, REGIONS)
    (root / "data" / "pipeline.yaml").write_text(
        "- url: https://weworkremotely.com/remote-jobs/typeform-senior-ai-engineer-eu\n  company: Typeform\n"
        "  role: Senior AI Engineer - EU\n  location: Anywhere in the World\n  found: '2026-12-21'\n  filter: passed\n"
        "- url: https://nodesk.co/remote-jobs/intermedia-product-lead-healthcare-software-solutions/\n  company: Intermedia\n"
        "  role: Product Lead, Healthcare Software Solutions\n  found: '2026-12-21'\n  filter: passed\n", encoding="utf-8")
    (root / "data" / "profile" / "preferences.yaml").write_text(REGIONS + "blocked_title_words: [Healthcare]\n", encoding="utf-8")

    report = scan(root, answering(globex_board()), wait=lambda s: None, today=TODAY)

    assert [(e["filter"], e["reason"]) for e in pipeline(root)] == [
        ("skipped", "The title names EU, none of your remote regions."),
        ("skipped", "The title has Healthcare, one of your blocked title words.")]
    assert len(report.rechecked) == 2


@pytest.mark.parametrize("prefs, now", [
    ("title_keywords: [product manager]\n", "The title has none of your title keywords. You've already saved this role as a job."),
    ("", "You've already saved this role as a job."),
])
def test_the_entry_of_a_saved_job_whose_link_has_tracking_parameters_is_checked_again_and_never_offered(tmp_path, prefs, now):
    root = tracked(tmp_path, GLOBEX, prefs)
    (root / "data" / "pipeline.yaml").write_text(
        "- url: https://weworkremotely.com/remote-jobs/jetbrains-ai-engineer?utm_source=feed&utm_medium=rss\n"
        "  company: JetBrains\n  role: AI Engineer\n  location: Anywhere in the World\n  found: '2026-12-21'\n  filter: passed\n"
        "  via: We Work Remotely\n", encoding="utf-8")
    add_job(root, "JetBrains", "AI Engineer", "Saved.\n", url="https://weworkremotely.com/remote-jobs/jetbrains-ai-engineer")

    report = scan(root, answering(globex_board()), wait=lambda s: None, today=TODAY)

    assert (pipeline(root)[0]["filter"], pipeline(root)[0]["reason"]) == ("skipped", now)
    assert report.added == [] and report.rechecked == []


def test_after_a_board_is_given_up_on_the_next_board_of_its_job_system_is_read_in_full(tmp_path, monkeypatch):
    monkeypatch.setattr("jobfarming.search.scan.BOARD_DEADLINE_SECONDS", 0.5)
    root = tracked(tmp_path, "- {name: Stuck, board: https://jobs.smartrecruiters.com/Stuck1}\n"
                             "- {name: Globex, board: https://jobs.smartrecruiters.com/Globex1}\n")
    never, asked_stuck = threading.Event(), []

    def opener(url):
        if "Stuck1" in url:
            asked_stuck.append(url)
            never.wait(5)
            return 200, json.dumps({"totalFound": 200, "content": [{"id": str(n), "name": f"Stuck {n}"} for n in range(100)]}).encode()
        offset = int(url.rpartition("=")[2])
        jobs = [{"id": str(n), "name": f"Dev {n}"} for n in range(offset, min(offset + 100, 150))]
        return 200, json.dumps({"totalFound": 150, "content": jobs}).encode()

    try:
        report = scan(root, opener, wait=lambda s: None, today=TODAY)
        never.set()  # the stuck read now answers: it is given up on, so it asks for no second page
        threading.Event().wait(0.3)
    finally:
        never.set()

    assert [name for name, _ in report.failed] == ["Stuck"] and report.read == 1 and len(report.added) == 150
    assert len(asked_stuck) == 1


@pytest.mark.parametrize("start", ["", "---\n"])
def test_words_like_an_anchor_in_a_users_own_text_are_kept_as_written(tmp_path, start):
    root = tracked(tmp_path, GLOBEX)
    path = root / "data" / "pipeline.yaml"
    path.write_text(start + closed_entry(2).replace("closed: 2026-11-01", "closed: &id001 2026-12-10") + "# mine\n"
                    + closed_entry(3, "  notes: |\n    Perks: &more fun\n    Pay: *none yet\n").replace("closed: 2026-11-01", "closed: *id001"),
                    encoding="utf-8")

    scan(root, answering(globex_board()), wait=lambda s: None, today=TODAY)

    assert pipeline(root)[1]["notes"] == "Perks: &more fun\nPay: *none yet\n" and "*id001" not in path.read_text(encoding="utf-8")


@pytest.mark.parametrize("found, now", [
    ("2026-10-01", ("skipped", "Found more than 30 days ago, and no board or feed a scan reads lists it now.")),
    ("2026-12-10", ("passed", None)),  # within the limit after all
])
def test_a_too_old_reason_in_its_earlier_wording_is_the_scans_own_and_checked_again(tmp_path, found, now):
    root = tracked(tmp_path, GLOBEX, "max_posting_age_days: 30\n")
    (root / "data" / "pipeline.yaml").write_text(old_entry(
        "https://startup.jobs/hooli-1", found=found,
        reason="Found 77 days ago, and no board or feed a scan reads lists it now; your limit is 30."), encoding="utf-8")

    scan(root, answering(globex_board()), wait=lambda s: None, today=TODAY)

    assert (pipeline(root)[0]["filter"], pipeline(root)[0].get("reason")) == now


def test_after_a_board_stalls_the_other_boards_on_its_job_system_are_still_read(tmp_path, monkeypatch):
    monkeypatch.setattr("jobfarming.search.scan.BOARD_DEADLINE_SECONDS", 1.0)
    root = tracked(tmp_path, GLOBEX + "".join(f"- {{name: Co{n}, board: https://job-boards.greenhouse.io/co{n}}}\n" for n in range(4)))
    stalled = threading.Event()

    def opener(url):
        if "globex" in url:
            stalled.wait(10)
        return globex_board((1, "Backend Engineer", "Lisbon"))

    try:
        report = scan(root, opener, wait=lambda s: None, today=TODAY)
    finally:
        stalled.set()

    assert [name for name, _ in report.failed] == ["Globex"] and report.read == 4


@pytest.mark.parametrize("reason, prefs, now", [
    ("The job asks for 4+ years of experience; your limit is 3.", "max_years_required: 2\n",
     ("skipped", "The job asks for 4+ years of experience; your limit is 2.")),
    ("The job asks for 4+ years of experience; your limit is 3.", "max_years_required: 5\n", ("passed", None)),
    ("The job asks for 5/8+ years of experience; your limit is 3.", "max_years_required: 4\n",
     ("skipped", "The job asks for 5/8+ years of experience; your limit is 4.")),
    ("The posting is 50 days old; your limit is 30.", "max_posting_age_days: 40\n",  # found 7 days before TODAY
     ("skipped", "The posting was 50 days old when found; your limit is 40.")),
    ("The posting is 50 days old; your limit is 30.", "max_posting_age_days: 60\n", ("passed", None)),
    ("The job asks for 4+ years of experience; your limit is 3.", "max_years_required: 4\n", ("passed", None)),  # at the limit
    ("The job asks for 4+ years of experience; your limit is 2.", "max_years_required: 3.0\n",
     ("skipped", "The job asks for 4+ years of experience; your limit is 3.")),
])
def test_a_skip_only_a_postings_text_could_tell_is_restated_with_todays_limit(tmp_path, reason, prefs, now):
    root = tracked(tmp_path, GLOBEX, prefs)
    (root / "data" / "pipeline.yaml").write_text(old_entry("https://startup.jobs/hooli-1", found="2026-12-10", reason=reason),
                                                 encoding="utf-8")

    scan(root, answering(globex_board()), wait=lambda s: None, today=TODAY)

    assert (pipeline(root)[0]["filter"], pipeline(root)[0].get("reason")) == now


@pytest.mark.parametrize("found, prefs, now", [
    ("2026-11-27", "max_posting_age_days: 40\n", ("skipped", "The posting was 25 days old when found; your limit is 40.")),  # 25 + 20 days
    ("2026-11-27", "max_posting_age_days: 50\n", ("passed", None)),
    (None, "max_posting_age_days: 50\n", ("skipped", "The posting is 25 days old; your limit is 30.")),  # no day it was found: kept
    ("2027-01-05", "max_posting_age_days: 20\n", ("skipped", "The posting was 25 days old when found; your limit is 20.")),  # found "after" today
])
def test_a_postings_age_is_judged_as_it_is_today(tmp_path, found, prefs, now):
    root = tracked(tmp_path, GLOBEX, prefs)
    entry = old_entry("https://startup.jobs/hooli-1", found=found or "x", reason="The posting is 25 days old; your limit is 30.")
    (root / "data" / "pipeline.yaml").write_text(entry if found else entry.replace("  found: 'x'\n", ""), encoding="utf-8")

    scan(root, answering(globex_board()), wait=lambda s: None, today=TODAY)

    assert (pipeline(root)[0]["filter"], pipeline(root)[0].get("reason")) == now


def test_two_changes_of_the_age_limit_in_a_row_count_the_posting_age_once(tmp_path):
    root = tracked(tmp_path, GLOBEX, "max_posting_age_days: 8\n")
    prefs = root / "data" / "profile" / "preferences.yaml"
    (root / "data" / "pipeline.yaml").write_text(old_entry("https://startup.jobs/hooli-1", found="2026-12-01",
                                                           reason="The posting is 10 days old; your limit is 5."), encoding="utf-8")

    scan(root, answering(globex_board()), wait=lambda s: None, today=date(2026, 12, 4))  # 13 days old
    first = (pipeline(root)[0]["filter"], pipeline(root)[0].get("reason"))
    prefs.write_text("max_posting_age_days: 32\n", encoding="utf-8")
    scan(root, answering(globex_board()), wait=lambda s: None, today=date(2026, 12, 21))  # 30 days old

    assert first == ("skipped", "The posting was 10 days old when found; your limit is 8.")
    assert (pipeline(root)[0]["filter"], pipeline(root)[0].get("reason")) == ("passed", None)


def test_a_hand_edited_limit_that_isnt_a_number_is_left_as_written(tmp_path):
    root = tracked(tmp_path, GLOBEX, "max_years_required: 2\n")
    reason = "The job asks for 4+ years of experience; your limit is 1.2.3."
    (root / "data" / "pipeline.yaml").write_text(old_entry("https://startup.jobs/hooli-1", found="2026-12-10", reason=reason),
                                                 encoding="utf-8")

    scan(root, answering(globex_board()), wait=lambda s: None, today=TODAY)

    assert pipeline(root)[0]["reason"] == reason


@pytest.mark.parametrize("start", ["", "---\n"])
@pytest.mark.parametrize("first, second", [
    ("  note: &d 2026-11-01\n", "  closed: *d\n"),  # an anchor on the user's own field, an alias on the scan's
    ("  closed: &d 2026-11-01\n  note: *d\n", ""),  # an anchor on the scan's field, an alias on the user's
])
def test_an_anchor_a_users_field_shares_is_kept_and_the_file_stays_valid(tmp_path, start, first, second):
    root = tracked(tmp_path, GLOBEX)
    path = root / "data" / "pipeline.yaml"
    path.write_text(start + "# mine\n" + closed_entry(2).replace("  closed: 2026-11-01\n", first)
                    + closed_entry(3).replace("  closed: 2026-11-01\n", second or "  closed: 2026-11-02\n"), encoding="utf-8")

    scan(root, answering(globex_board()), wait=lambda s: None, today=TODAY)

    entries = pipeline(root)  # still valid YAML
    values = [v for e in entries[:2] for k, v in e.items() if k in ("note", "closed")]
    assert date(2026, 11, 1) in values and all(isinstance(v, date) for v in values)


def test_a_board_given_up_on_while_its_job_system_is_busy_asks_no_more(tmp_path, monkeypatch):
    monkeypatch.setattr("jobfarming.search.scan.BOARD_DEADLINE_SECONDS", 0.3)
    root = tracked(tmp_path, GLOBEX)
    asked = []

    def busy(url):
        asked.append(url)
        return 429, b""

    report = scan(root, busy, wait=lambda seconds: threading.Event().wait(0.25), today=TODAY)  # each pause outlasts the deadline
    threading.Event().wait(0.6)  # time for the read given up on to ask again, if it would

    assert [name for name, _ in report.failed] == ["Globex"] and len(asked) <= 2


@pytest.mark.parametrize("comment", ["", "  # mine\n"])  # read as plain lines, and by ruamel for an entry with a comment
def test_an_anchor_on_a_users_own_field_or_in_a_block_of_notes_is_kept(tmp_path, comment):
    root = tracked(tmp_path, GLOBEX)
    path = root / "data" / "pipeline.yaml"
    path.write_text(closed_entry(2, comment + "  mine: &keep this\n  notes: |\n    url: &x y\n") + closed_entry(3), encoding="utf-8")

    scan(root, answering(globex_board()), wait=lambda s: None, today=TODAY)

    text = path.read_text(encoding="utf-8")
    assert "  mine: &keep this\n" in text and "    url: &x y\n" in text
    assert pipeline(root)[0]["notes"] == "url: &x y\n"


def test_the_reads_waiting_behind_a_stalled_board_are_still_asked_one_at_a_time(tmp_path, monkeypatch):
    monkeypatch.setattr("jobfarming.search.scan.BOARD_DEADLINE_SECONDS", 0.3)
    root = tracked(tmp_path, GLOBEX + "".join(f"- {{name: Co{n}, board: https://job-boards.greenhouse.io/co{n}}}\n" for n in range(2)))
    stalled, guard = threading.Event(), threading.Lock()
    in_flight, most = [0], [0]

    def opener(url):
        if "globex" in url:
            stalled.wait(10)
            return globex_board()
        with guard:
            in_flight[0] += 1
            most[0] = max(most[0], in_flight[0])
        threading.Event().wait(0.1)  # long enough for a second read to start, if one could
        with guard:
            in_flight[0] -= 1
        return globex_board((1, "Backend Engineer", "Lisbon"))

    try:
        report = scan(root, opener, wait=lambda s: None, today=TODAY)
    finally:
        stalled.set()

    assert [name for name, _ in report.failed] == ["Globex"] and report.read == 2 and most[0] == 1


def test_a_read_given_up_on_while_the_scan_goes_on_asks_for_no_more_pages(tmp_path, monkeypatch):
    monkeypatch.setattr("jobfarming.search.scan.BOARD_DEADLINE_SECONDS", 0.3)
    root = tracked(tmp_path, "- {name: Globex, board: https://jobs.smartrecruiters.com/Globex1}\n")
    (root / "data" / "feeds.yaml").write_text("- remoteok\n", encoding="utf-8")  # read after the boards
    asked = []

    def opener(url):
        if "smartrecruiters" in url:
            asked.append(url)
            threading.Event().wait(0.5)  # answers after its deadline, with more pages to read
            return 200, json.dumps({"totalFound": 300, "content": [{"id": str(n), "name": f"Dev {n}"} for n in range(100)]}).encode()
        threading.Event().wait(0.4)  # the scan is still reading the feed when the board's answer comes
        return 503, b""

    report = scan(root, opener, wait=lambda s: None, today=TODAY)
    threading.Event().wait(0.3)

    assert [name for name, _ in report.failed] == ["Globex", "RemoteOK"] and len(asked) == 1


