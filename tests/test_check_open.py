import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from jobfarming.fetch import Closed, NotSupported, Open, Unreadable, check_open

FIXTURES = Path(__file__).parent / "fixtures" / "fetch"
LEVER = "https://jobs.lever.co/palantir/6ed76ce8-4156-4b60-b120-403538bd66cd"
ASHBY_ID = "7458d4e9-da2e-47bd-98cb-adfda43d42b2"
ASHBY = f"https://jobs.ashbyhq.com/Ashby/{ASHBY_ID}"
GREENHOUSE = "https://job-boards.greenhouse.io/canonical/jobs/5861481"


def answering(status: int, body: bytes):
    asked = []

    def opener(url: str) -> tuple[int, bytes]:
        asked.append(url)
        return status, body

    opener.asked = asked
    return opener


def saved(name: str, status: int = 200, **changes):
    body = (FIXTURES / name).read_bytes()
    if changes:
        posting = json.loads(body)
        posting.update(changes)
        body = json.dumps(posting).encode()
    return answering(status, body)


def board_with(**changes):
    board = json.loads((FIXTURES / "ashby-board.json").read_text(encoding="utf-8"))
    board["jobs"][0].update(changes)
    return answering(200, json.dumps(board).encode())


@pytest.mark.parametrize("url, opener", [
    (GREENHOUSE, saved("greenhouse-posting.json")),
    (LEVER, saved("lever-posting.json")),
    (ASHBY, saved("ashby-board.json")),
])
def test_a_live_posting_is_open_on_every_job_system(url, opener):
    assert isinstance(check_open(url, opener=opener), Open)


def test_a_greenhouse_posting_that_was_taken_down_or_is_past_its_deadline_is_closed():
    gone = check_open(GREENHOUSE, opener=saved("greenhouse-not-found.json", status=404))
    past = check_open(GREENHOUSE, opener=saved("greenhouse-posting.json", application_deadline="2026-12-01T00:00:00Z"),
                      now=datetime(2026, 12, 15, tzinfo=UTC))

    assert isinstance(gone, Closed) and isinstance(past, Closed)
    assert "2026-12-01" in past.reason
    assert "paste" not in gone.reason  # the job is already saved


@pytest.mark.parametrize("opener", [board_with(id="00000000-0000-0000-0000-000000000000"), board_with(isListed=False)])
def test_an_ashby_posting_its_board_no_longer_lists_is_closed(opener):
    result = check_open(ASHBY, opener=opener)

    assert isinstance(result, Closed)
    assert "no longer lists" in result.reason


def test_a_lever_404_proves_nothing_since_lever_hides_some_live_postings():
    result = check_open(LEVER, opener=saved("lever-not-found.json", status=404))

    assert isinstance(result, Unreadable)
    assert "by hand" in result.reason


def test_an_unsupported_link_is_not_checked_and_sends_no_request():
    opener = saved("greenhouse-posting.json")

    result = check_open("https://www.linkedin.com/jobs/view/123", opener=opener)

    assert isinstance(result, NotSupported)
    assert "by hand" in result.reason
    assert opener.asked == []


def test_a_server_error_is_not_a_verdict():
    result = check_open(GREENHOUSE, opener=answering(503, b""))

    assert isinstance(result, Unreadable)
    assert "by hand" in result.reason
