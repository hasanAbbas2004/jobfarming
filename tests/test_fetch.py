import http.client
import json
import time
from datetime import UTC, datetime
from pathlib import Path

import pytest

from jobfarming.search.fetch import Closed, Fetched, NotSupported, Unreadable, fetch_job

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
    assert "\n- Exceptional academic track record from both high school and university\n- Undergraduate degree" in result.text
    assert opener.asked == ["https://boards-api.greenhouse.io/v1/boards/canonical/jobs/5861481?content=true"]


@pytest.mark.parametrize("status", [404, 410])
def test_a_greenhouse_posting_that_no_longer_exists_is_closed_and_the_reason_says_to_check_the_link(status):
    result = fetch_job("https://boards.greenhouse.io/canonical/jobs/1", opener=saved("greenhouse-not-found.json", status=status))

    assert isinstance(result, Closed)
    assert result.reason == (f"Greenhouse has no posting at this link (HTTP {status}): it was taken down, or the link is wrong. "
                             "Check the link; if the posting is still open, paste its text instead.")


def test_a_greenhouse_posting_is_closed_only_once_its_deadline_has_passed_wherever_the_user_is():
    url = "https://job-boards.greenhouse.io/canonical/jobs/5861481"
    deadline = "2026-12-15T23:59:00-05:00"  # 04:59 UTC on 16 December
    same_moment_in_asia = datetime(2026, 12, 16, 3, 0, tzinfo=UTC)  # already 16 December in Karachi

    still_open = fetch_job(url, opener=edited("greenhouse-posting.json", application_deadline=deadline), now=same_moment_in_asia)
    past = fetch_job(url, opener=edited("greenhouse-posting.json", application_deadline=deadline), now=datetime(2026, 12, 16, 5, 0, tzinfo=UTC))

    assert isinstance(still_open, Fetched)
    assert isinstance(past, Closed)
    assert "2026-12-15" in past.reason


LEVER_ID = "6ed76ce8-4156-4b60-b120-403538bd66cd"


@pytest.mark.parametrize("host, api", [("jobs.lever.co", "api.lever.co"), ("jobs.eu.lever.co", "api.eu.lever.co")])
def test_a_lever_posting_gives_its_title_and_every_section_of_its_text(host, api):
    opener = saved("lever-posting.json")

    result = fetch_job(f"https://{host}/palantir/{LEVER_ID}", opener=opener)

    assert isinstance(result, Fetched)
    assert (result.title, result.company) == ("Administrative Business Partner", None)
    assert result.text.startswith("Location: Singapore, Singapore\nTeam: Administrative\nType: Full-time\nWork model: Hybrid\n\nA World-Changing Company")
    for section in ("What We Value\n", "What We Require\n", "Palantir is particularly interested in applicants"):
        assert section in result.text
    assert "What We Require\n- At least three years of previous administrative or personal support experience" in result.text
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
    assert result.text.startswith("Location: Remote - European Union\nAdditional locations: Spain; Italy; Germany; Switzerland; Denmark; Norway; Croatia; Ireland; Stockholm; Romania; Austria; Barcelona; Netherlands; Portugal; France; Berlin; Sweden; Hungary; Estonia\nType: Full time\nWork model: Remote\n\n")
    assert "Mid Market Account Executive" not in result.text
    assert opener.asked == ["https://api.ashbyhq.com/posting-api/job-board/Ashby"]


def test_an_ashby_posting_missing_from_its_board_is_unreadable_since_unlisted_postings_can_still_be_open():
    result = fetch_job("https://jobs.ashbyhq.com/Ashby/00000000-0000-0000-0000-000000000000", opener=saved("ashby-board.json"))

    assert isinstance(result, Unreadable)
    assert "still be open by its link" in result.reason and "web page" in result.reason


def test_an_ashby_posting_marked_unlisted_can_still_be_added_but_is_not_called_listed():
    board = json.loads((FIXTURES / "ashby-board.json").read_text(encoding="utf-8"))
    board["jobs"][0]["isListed"] = False

    result = fetch_job(URLS["ashby"], opener=answering(200, json.dumps(board).encode()))

    assert isinstance(result, Fetched) and result.listed is False


def test_an_ashby_board_that_is_not_public_is_unreadable():
    result = fetch_job(f"https://jobs.ashbyhq.com/Ashby/{ASHBY_ID}", opener=answering(404, b'{"message":"Not Found"}'))

    assert isinstance(result, Unreadable)
    assert "web page" in result.reason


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
    "https://job-boards.greenhouse.io/canonical/jobs/\u0661\u0662\u0663",
    "https://job-boards.greenhouse.io/canonical/jobs/\uff11\uff12\uff13",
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


def cut_off(url):
    raise http.client.IncompleteRead(b"{\"jobs\": [", 5000)


def garbled(url):
    raise http.client.BadStatusLine("HTTP/9 ???")


@pytest.mark.parametrize("system", URLS)
@pytest.mark.parametrize("answer", [
    answering(500, b"Internal Server Error"),
    answering(429, b"Too Many Requests"),
    answering(200, b"<html><body>Please enable JavaScript</body></html>"),
    answering(200, b"\xff\xfe not utf-8"),
    answering(200, b"[]"),
    answering(200, b'{"jobs": "not a list", "title": 7}'),
    network_down,
    cut_off,
    garbled,
], ids=["500", "429", "html", "not-utf8", "list", "wrong-types", "network", "cut-off", "garbled"])
def test_an_answer_that_is_not_a_readable_posting_is_unreadable(system, answer):
    assert isinstance(fetch_job(URLS[system], opener=answer), Unreadable)


@pytest.mark.parametrize("system", URLS)
def test_a_posting_with_an_empty_description_is_unreadable_never_guessed(system):
    result = fetch_job(URLS[system], opener=answering(200, json.dumps(EMPTY[system]).encode()))

    assert isinstance(result, Unreadable)


def lever_with_list(content: str):
    posting = json.loads((FIXTURES / "lever-posting.json").read_text(encoding="utf-8"))
    posting["lists"] = [{"text": "Requirements", "content": content}]
    return answering(200, json.dumps(posting).encode())


def test_html_becomes_text_word_for_word_keeping_bullets_and_line_breaks_and_dropping_scripts():
    content = ("<ul><li>&lt;2 years with <strong>Rust</strong> &amp; Go</li><li>Python<br>SQL</li></ul>"
               "<p></p><p></p><p></p><script>alert(1)</script><style>p{}</style><p>Tea &gt; coffee</p>")

    result = fetch_job(f"https://jobs.lever.co/palantir/{LEVER_ID}", opener=lever_with_list(content))

    assert "Requirements\n- <2 years with Rust & Go\n- Python\nSQL\n\nTea > coffee" in result.text
    assert "alert" not in result.text and "p{}" not in result.text and "\n\n\n" not in result.text


def test_a_flood_of_unclosed_tags_is_read_quickly():
    started = time.perf_counter()

    result = fetch_job(f"https://jobs.lever.co/palantir/{LEVER_ID}", opener=lever_with_list("<script" * 40_000 + "<" * 40_000))

    assert time.perf_counter() - started < 3
    assert isinstance(result, Fetched)


@pytest.mark.parametrize("url", [
    "https://boards.greenhouse.io/canonical/jobs/5861481",
    "https://job-boards.greenhouse.io/canonical/jobs/5861481/",
    "https://boards.eu.greenhouse.io/canonical/jobs/5861481",
    "https://job-boards.eu.greenhouse.io/canonical/jobs/5861481?gh_src=abc",
])
def test_every_greenhouse_posting_host_and_a_trailing_slash_reach_the_same_api(url):
    opener = saved("greenhouse-posting.json")

    assert isinstance(fetch_job(url, opener=opener), Fetched)
    assert opener.asked == ["https://boards-api.greenhouse.io/v1/boards/canonical/jobs/5861481?content=true"]


@pytest.mark.parametrize("suffix", ["/", "/apply", "/apply/"])
def test_a_lever_link_to_the_posting_or_its_application_form_reaches_the_posting(suffix):
    opener = saved("lever-posting.json")

    assert isinstance(fetch_job(f"https://jobs.lever.co/palantir/{LEVER_ID}{suffix}", opener=opener), Fetched)
    assert opener.asked == [f"https://api.lever.co/v0/postings/palantir/{LEVER_ID}"]


@pytest.mark.parametrize("system", URLS)
def test_a_posting_with_a_blank_title_is_unreadable(system):
    posting = {
        "greenhouse": {"title": "  ", "content": "&lt;p&gt;Real text&lt;/p&gt;"},
        "lever": {"text": "  ", "descriptionPlain": "Real text"},
        "ashby": {"jobs": [{"id": ASHBY_ID, "title": " ", "descriptionPlain": "Real text"}]},
    }[system]

    assert isinstance(fetch_job(URLS[system], opener=answering(200, json.dumps(posting).encode())), Unreadable)


def test_titles_and_company_names_are_trimmed_and_a_blank_company_or_location_is_left_out():
    padded = fetch_job(URLS["greenhouse"], opener=edited("greenhouse-posting.json", title="  Junior Project Manager \n", company_name=" Canonical "))
    blank = fetch_job(URLS["greenhouse"], opener=edited("greenhouse-posting.json", company_name="  ", location={"name": "  "}))

    assert (padded.title, padded.company) == ("Junior Project Manager", "Canonical")
    assert blank.company is None
    assert blank.text.startswith("Canonical is a leading provider")


@pytest.mark.parametrize("is_remote, first_lines", [
    (True, "Type: Full time\nWork model: Remote\n\n"),
    (False, "Type: Full time\n\n"),
])
def test_ashby_says_remote_from_its_flag_when_it_gives_no_work_model(is_remote, first_lines):
    board = json.loads((FIXTURES / "ashby-board.json").read_text(encoding="utf-8"))
    board["jobs"][0].update(workplaceType=None, isRemote=is_remote, location=None, secondaryLocations=[])

    result = fetch_job(URLS["ashby"], opener=answering(200, json.dumps(board).encode()))

    assert result.text.startswith(first_lines)


def test_lever_falls_back_to_its_html_description_and_a_closing_section_alone_is_no_description():
    from_html = fetch_job(URLS["lever"], opener=edited("lever-posting.json", descriptionPlain=""))
    only_closing = fetch_job(URLS["lever"], opener=edited("lever-posting.json", descriptionPlain="", description="", lists=[]))

    assert "\n\nA World-Changing Company" in from_html.text and "<" not in from_html.text
    assert isinstance(only_closing, Unreadable)


@pytest.mark.parametrize("url", [
    "job-boards.greenhouse.io/canonical/jobs/5861481",
    "Boards.Greenhouse.io/canonical/jobs/5861481/",
    "  http://boards.greenhouse.io/canonical/jobs/5861481  ",
])
def test_a_posting_link_without_its_https_or_with_spaces_around_it_is_still_read(url):
    opener = saved("greenhouse-posting.json")

    assert isinstance(fetch_job(url, opener=opener), Fetched)
    assert opener.asked == ["https://boards-api.greenhouse.io/v1/boards/canonical/jobs/5861481?content=true"]


@pytest.mark.parametrize("model, line", [("onsite", "Work model: On-site"), ("remote", "Work model: Remote"), ("unspecified", None)])
def test_lever_gives_the_work_model_every_location_and_the_commitment(model, line):
    posting = json.loads((FIXTURES / "lever-posting.json").read_text(encoding="utf-8"))
    posting["workplaceType"] = model
    posting["categories"]["allLocations"] = ["Singapore, Singapore", "London, UK"]

    result = fetch_job(URLS["lever"], opener=answering(200, json.dumps(posting).encode()))

    meta = result.text.split("\n\n")[0].split("\n")
    assert meta[:4] == ["Location: Singapore, Singapore", "Additional locations: London, UK", "Team: Administrative", "Type: Full-time"]
    assert meta[4:] == ([line] if line else [])


def test_a_link_keeps_its_address_after_its_words_so_nothing_it_points_to_is_lost():
    content = ('<p>Read our <a href="https://example.com/privacy?a=1&amp;b=2">Privacy Notice</a>, '
               'see <a href="https://example.com/x">https://example.com/x</a> or '
               '<a href="mailto:jobs@example.com">email us</a> <a href="javascript:alert(1)">here</a> .</p>')

    result = fetch_job(URLS["lever"], opener=lever_with_list(content))

    assert ("Read our Privacy Notice (https://example.com/privacy?a=1&b=2), see https://example.com/x or "
            "email us (jobs@example.com) here.") in result.text


def test_a_title_and_company_are_one_plain_line():
    opener = edited("greenhouse-posting.json", title="Dev\n[OK] fake line\x1b[31m", company_name="Glo\nbex")

    result = fetch_job("https://job-boards.greenhouse.io/canonical/jobs/5861481", opener=opener)

    assert (result.title, result.company) == ("Dev [OK] fake line", "Glo bex")


def test_a_link_whose_address_cannot_exist_is_unreadable():
    assert isinstance(fetch_job(f"https://{'a' * 70}.recruitee.com/o/dev"), Unreadable)  # a host name part over 63 characters can't be looked up


@pytest.mark.parametrize("url, fixture, asked, title, company, says", [
    ("https://himalayas.app/companies/hooli-photonics/jobs/program-manager-apac", "himalayas-posting.json",
     "https://himalayas.app/jobs/api/companies/hooli-photonics/jobs/program-manager-apac", "Program Manager (APAC)", "Hooli Photonics",
     "Location (as Himalayas gives it, often too broad): Australia"),
    ("https://jobicy.com/jobs/4417-product-manager", "jobicy-posting.json", "https://jobicy.com/api/jobs?jobId=4417",
     "Product Manager", "Stark", "Location (as Jobicy gives it, often too broad): EMEA"),
])
def test_a_posting_on_a_job_feed_is_read_through_its_api(url, fixture, asked, title, company, says):
    opener = saved(fixture)

    job = fetch_job(url, opener)

    assert opener.asked == [asked]
    assert isinstance(job, Fetched) and (job.title, job.company) == (title, company)
    assert job.source == ("Himalayas" if "himalayas" in url else "Jobicy")
    assert job.text.startswith(says + "\n\n")


def test_a_feed_answer_that_is_another_posting_is_not_saved():
    job = fetch_job("https://jobicy.com/jobs/9999-other", saved("jobicy-posting.json"))

    assert isinstance(job, Unreadable) and "paste" in job.reason.lower()


def test_a_remotive_posting_is_not_read_since_its_reads_are_kept_for_scans():
    opener = saved("jobicy-posting.json")

    job = fetch_job("https://remotive.com/remote-jobs/software-dev/backend-engineer-123", opener)

    assert isinstance(job, NotSupported) and "Remotive" in job.reason and opener.asked == []


def failing(error: BaseException):
    asked = []

    def opener(url: str) -> tuple[int, bytes]:
        asked.append(url)
        raise error

    opener.asked = asked
    return opener


JOBICY = "https://jobicy.com/jobs/4417-product-manager"


@pytest.mark.parametrize("opener, kind, says", [
    (answering(410, b""), Closed, ["no longer lists this posting"]),
    (answering(503, b""), Unreadable, ["HTTP 503", "Paste"]),
    (failing(OSError("down")), Unreadable, ["Couldn't reach Jobicy (down)", "Paste"]),
    (edited("jobicy-posting.json", jobs=[{**json.loads((FIXTURES / "jobicy-posting.json").read_text(encoding="utf-8"))["jobs"][0],
                                          "jobDescription": ""}]), Unreadable, ["doesn't hold this posting", "Paste"]),
])
def test_a_feed_posting_that_cant_be_read_says_why_with_its_fix(opener, kind, says):
    job = fetch_job(JOBICY, opener)

    assert isinstance(job, kind) and all(words in job.reason for words in says)


def test_a_himalayas_link_to_no_one_posting_is_not_asked_about():
    opener = saved("himalayas-posting.json")

    job = fetch_job("https://himalayas.app/companies/hooli", opener)

    assert isinstance(job, Unreadable) and "isn't a link to one Himalayas posting" in job.reason and opener.asked == []

