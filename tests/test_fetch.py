import json
from datetime import date
from pathlib import Path

import pytest

from jobfarming.fetch import Closed, Fetched, NotSupported, Unreadable, fetch_job

FIXTURES = Path(__file__).parent / "fixtures" / "fetch"


def saved(name: str, status: int = 200):
    """An opener that answers every request with a saved API response, and records the URLs asked for."""
    return answering(status, (FIXTURES / name).read_bytes())


def edited(name: str, **changes):
    """A saved posting with some fields changed."""
    posting = json.loads((FIXTURES / name).read_text(encoding="utf-8"))
    posting.update(changes)
    return answering(200, json.dumps(posting).encode())


def answering(status: int, body: bytes):
    asked = []

    def opener(url: str) -> tuple[int, bytes]:
        asked.append(url)
        return status, body

    opener.asked = asked
    return opener


def test_a_greenhouse_posting_gives_its_title_company_and_readable_text(tmp_path):
    opener = saved("greenhouse-posting.json")

    result = fetch_job("https://job-boards.greenhouse.io/canonical/jobs/5861481", opener=opener)

    assert isinstance(result, Fetched)
    assert (result.title, result.company) == ("Junior Project Manager", "Canonical")
    assert result.text.startswith("Location: Home Based - Americas; Home Based - APAC\n\nCanonical is a leading provider of open source")
    assert "<" not in result.text and "&lt;" not in result.text and "&amp;" not in result.text
    assert opener.asked == ["https://boards-api.greenhouse.io/v1/boards/canonical/jobs/5861481?content=true"]


def test_a_greenhouse_posting_that_no_longer_exists_is_closed():
    result = fetch_job("https://boards.greenhouse.io/canonical/jobs/1", opener=saved("greenhouse-not-found.json", status=404))

    assert isinstance(result, Closed)
    assert "Greenhouse" in result.reason


def test_a_greenhouse_posting_past_its_application_deadline_is_closed():
    url = "https://job-boards.greenhouse.io/canonical/jobs/5861481"
    today = date(2026, 12, 15)

    past = fetch_job(url, opener=edited("greenhouse-posting.json", application_deadline="2026-12-14T23:59:00-05:00"), today=today)
    ahead = fetch_job(url, opener=edited("greenhouse-posting.json", application_deadline="2026-12-15T23:59:00-05:00"), today=today)

    assert isinstance(past, Closed)
    assert "2026-12-14" in past.reason
    assert isinstance(ahead, Fetched)


LEVER_ID = "6ed76ce8-4156-4b60-b120-403538bd66cd"


@pytest.mark.parametrize("host, api", [("jobs.lever.co", "api.lever.co"), ("jobs.eu.lever.co", "api.eu.lever.co")])
def test_a_lever_posting_gives_its_title_and_every_section_of_its_text(host, api):
    opener = saved("lever-posting.json")

    result = fetch_job(f"https://{host}/palantir/{LEVER_ID}", opener=opener)

    assert isinstance(result, Fetched)
    assert (result.title, result.company) == ("Administrative Business Partner", None)
    assert result.text.startswith("Location: Singapore, Singapore\nTeam: Administrative\n\nA World-Changing Company")
    for section in ("What We Value\n", "What We Require\n", "Palantir is particularly interested in applicants"):
        assert section in result.text
    assert "<" not in result.text
    assert opener.asked == [f"https://{api}/v0/postings/palantir/{LEVER_ID}"]


def test_a_lever_404_is_unreadable_not_closed_since_lever_hides_some_live_postings_from_its_api():
    result = fetch_job(f"https://jobs.lever.co/palantir/{LEVER_ID}", opener=saved("lever-not-found.json", status=404))

    assert isinstance(result, Unreadable)
    assert "web page" in result.reason


ASHBY_ID = "7458d4e9-da2e-47bd-98cb-adfda43d42b2"


def test_an_ashby_posting_is_found_on_its_company_board():
    opener = saved("ashby-board.json")

    result = fetch_job(f"https://jobs.ashbyhq.com/Ashby/{ASHBY_ID.upper()}/application", opener=opener)

    assert isinstance(result, Fetched)
    assert (result.title, result.company) == ("Engineering Manager - EU", None)
    assert result.text.startswith("Location: Remote - European Union\nType: FullTime\nWork model: Remote\n\n")
    assert "Mid Market Account Executive" not in result.text
    assert opener.asked == ["https://api.ashbyhq.com/posting-api/job-board/Ashby"]


def test_an_ashby_posting_its_board_no_longer_lists_is_closed():
    result = fetch_job("https://jobs.ashbyhq.com/Ashby/00000000-0000-0000-0000-000000000000", opener=saved("ashby-board.json"))

    assert isinstance(result, Closed)
    assert "Ashby" in result.reason


@pytest.mark.parametrize("url", [
    "https://www.linkedin.com/jobs/view/123456",
    "https://evilgreenhouse.io/canonical/jobs/5861481",
    "https://job-boards.greenhouse.io.example.com/canonical/jobs/5861481",
    "https://job-boards.greenhouse.io/canonical",
    "https://job-boards.greenhouse.io/canonical/jobs/5861481x",
    "https://jobs.lever.co/palantir",
    "https://jobs.ashbyhq.com/Ashby",
    "ftp://jobs.lever.co/palantir/123",
    "https://jobs.lever.co/pal%2Fantir/123",
    "https://jobs.lever.co/../123",
    "https://jobs.ashbyhq.com/Ashby/..",
    "https://user@jobs.lever.co/palantir/123",
    "https://jobs.lever.co:8443/palantir/123",
    "not a url",
    "",
])
def test_a_url_that_is_not_a_supported_posting_is_not_supported_and_sends_no_request(url):
    opener = saved("greenhouse-posting.json")

    result = fetch_job(url, opener=opener)

    assert isinstance(result, NotSupported)
    assert opener.asked == []


URLS = {
    "greenhouse": "https://job-boards.greenhouse.io/canonical/jobs/5861481",
    "lever": f"https://jobs.lever.co/palantir/{LEVER_ID}",
    "ashby": f"https://jobs.ashbyhq.com/Ashby/{ASHBY_ID}",
}
EMPTY = {
    "greenhouse": {"title": "Junior Project Manager", "content": "  "},
    "lever": {"text": "Administrative Business Partner", "descriptionPlain": "", "lists": []},
    "ashby": {"jobs": [{"id": ASHBY_ID, "title": "Engineering Manager - EU", "descriptionPlain": ""}]},
}


def network_down(url):
    raise OSError("connection refused")


@pytest.mark.parametrize("system", URLS)
@pytest.mark.parametrize("answer", [
    answering(500, b"Internal Server Error"),
    answering(429, b"Too Many Requests"),
    answering(200, b"<html><body>Please enable JavaScript</body></html>"),
    answering(200, b"\xff\xfe not utf-8"),
    answering(200, b"[]"),
    answering(200, b'{"jobs": "not a list", "title": 7}'),
    network_down,
], ids=["500", "429", "html", "not-utf8", "list", "wrong-types", "network"])
def test_an_answer_that_is_not_a_readable_posting_is_unreadable(system, answer):
    assert isinstance(fetch_job(URLS[system], opener=answer), Unreadable)


@pytest.mark.parametrize("system", URLS)
def test_a_posting_with_an_empty_description_is_unreadable_never_guessed(system):
    result = fetch_job(URLS[system], opener=answering(200, json.dumps(EMPTY[system]).encode()))

    assert isinstance(result, Unreadable)
