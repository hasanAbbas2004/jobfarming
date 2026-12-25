import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from jobfarming.search.fetch import Closed, NotSupported, Open, Unreadable, check_open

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


@pytest.mark.parametrize("make_opener", [lambda: board_with(id="00000000-0000-0000-0000-000000000000"),
                                         lambda: board_with(isListed=False)])
def test_an_ashby_posting_off_its_board_is_closed_only_if_it_was_on_it_before(make_opener):
    was_listed = check_open(ASHBY, opener=make_opener(), was_listed=True)
    never_seen = check_open(ASHBY, opener=make_opener())

    assert isinstance(was_listed, Closed)
    assert "no longer lists" in was_listed.reason
    assert isinstance(never_seen, Unreadable)  # unlisted but open by its link, or a mistyped id
    assert "unlisted" in never_seen.reason and "link is wrong" in never_seen.reason and "by hand" in never_seen.reason


def test_an_ashby_posting_that_says_nothing_about_being_listed_is_open():
    board = json.loads((FIXTURES / "ashby-board.json").read_text(encoding="utf-8"))
    del board["jobs"][0]["isListed"]

    assert isinstance(check_open(ASHBY, opener=answering(200, json.dumps(board).encode())), Open)


def test_a_live_posting_with_no_description_is_still_open():
    assert isinstance(check_open(GREENHOUSE, opener=saved("greenhouse-posting.json", content="")), Open)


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


def test_no_network_says_to_check_the_connection():
    def network_down(url):
        raise OSError("connection refused")

    result = check_open(GREENHOUSE, opener=network_down)

    assert isinstance(result, Unreadable)
    assert "If the internet connection is down, connect and run this again; otherwise: Open the link to check by hand." in result.reason


FEEDS = Path(__file__).parent / "fixtures" / "feeds"


def feed(name: str):
    return answering(200, (FEEDS / name).read_bytes())


@pytest.mark.parametrize("url, listing", [
    ("https://remoteok.com/remote-jobs/remote-backend-engineer-umbrella-201", "remoteok.json"),
    ("https://weworkremotely.com/remote-jobs/tyrell-backend-engineer?utm_source=x", "weworkremotely.rss"),
    ("https://www.workingnomads.com/job/go/401/", "workingnomads.json"),
])
def test_a_posting_on_a_feed_that_lists_only_its_newest_is_open_while_listed_and_unknown_after(url, listing):
    opener = feed(listing)

    assert isinstance(check_open(url, opener=opener), Open)
    assert len(opener.asked) == 1  # one read of the feed's listing

    gone = check_open(url.replace("201", "999").replace("tyrell", "nobody").replace("401", "999"), opener=feed(listing))
    assert isinstance(gone, Unreadable)  # the listing holds only its newest postings: an older one may still be open
    assert "newest" in gone.reason and "by hand" in gone.reason


@pytest.mark.parametrize("url, asked, feed", [
    ("https://jobicy.com/jobs/301-backend-engineer", "https://jobicy.com/api/jobs?jobId=301", "jobicy"),
    ("https://himalayas.app/companies/hooli/jobs/backend-engineer", "https://himalayas.app/jobs/api/companies/hooli/jobs/backend-engineer",
     "himalayas"),
])
def test_a_posting_on_jobicy_or_himalayas_is_looked_up_by_itself(url, asked, feed):
    opener = answering(200, (FEEDS / f"{feed}-posting.json").read_bytes())
    assert isinstance(check_open(url, opener=opener), Open)
    assert opener.asked == [asked]

    for answer in ((FEEDS / f"{feed}-expired.json").read_bytes(), b"{}", b"<html>Not found</html>"):  # an answer without the posting
        unknown = check_open(url, opener=answering(200, answer))
        assert isinstance(unknown, Unreadable) and "by hand" in unknown.reason

    closed = check_open(url, opener=answering(410, b""))
    assert isinstance(closed, Closed) and "no longer" in closed.reason

    for status in (404, 503):
        unknown = check_open(url, opener=answering(status, b""))
        assert isinstance(unknown, Unreadable) and "by hand" in unknown.reason


def test_a_remotive_posting_is_not_checked_since_remotive_allows_only_a_few_reads_a_day():
    opener = answering(200, b"{}")

    result = check_open("https://remotive.com/remote-jobs/software-development/backend-engineer-101", opener=opener)

    assert isinstance(result, Unreadable)
    assert "Remotive" in result.reason and "a day" in result.reason and "by hand" in result.reason
    assert opener.asked == []


@pytest.mark.parametrize("url", ["https://startup.jobs/backend-engineer-globex-123", "https://jobspresso.co/job/backend-engineer/"])
def test_a_posting_on_another_job_site_is_not_checked_and_says_why(url):
    opener = answering(200, b"{}")

    result = check_open(url, opener=opener)

    assert isinstance(result, NotSupported)
    assert "isn't on a job system or job feed jobfarming reads" in result.reason and "by hand" in result.reason
    assert opener.asked == []


def test_a_himalayas_answer_naming_the_posting_only_by_its_application_link_is_open():
    opener = answering(200, (FEEDS / "himalayas-posting-by-application-link.json").read_bytes())

    assert isinstance(check_open("https://himalayas.app/companies/hooli/jobs/backend-engineer", opener=opener), Open)


def test_a_hacker_news_posting_is_not_checked_since_a_comment_says_nothing_about_the_job_still_being_open():
    opener = answering(200, b"{}")

    result = check_open("https://news.ycombinator.com/item?id=42000001", opener=opener)

    assert isinstance(result, Unreadable)
    assert "Hacker News" in result.reason and "comment" in result.reason and "by hand" in result.reason
    assert opener.asked == []
