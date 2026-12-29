"""Recruitee, Teamtailor, Workable, SmartRecruiters and Workday: one posting, its open check, and a company's board.

The saved answers (tests/fixtures/systems/) are shaped like the real ones, with made-up companies and jobs."""

import json
import threading
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

from jobfarming.jobs import posting_key
from jobfarming.search.fetch import (
    BoardFailure,
    Closed,
    Fetched,
    NotSupported,
    Open,
    Unreadable,
    check_open,
    fetch_job,
    open_board,
    read_board,
)
from jobfarming.search.filters import over_limit, years_required
from jobfarming.search.scan import add_company, scan

FIXTURES = Path(__file__).parent / "fixtures" / "systems"


def answering(*answers):
    """An opener that gives each request the next answer (the last one again after that), and records the requests."""
    queue, asked = list(answers), []

    def opener(url: str, data: bytes | None = None) -> tuple[int, bytes]:
        asked.append(url if data is None else (url, json.loads(data)))
        answer = queue.pop(0) if len(queue) > 1 else queue[0]
        if isinstance(answer, BaseException):
            raise answer
        return answer

    opener.asked = asked
    return opener


def saved(name: str) -> tuple[int, bytes]:
    return 200, (FIXTURES / name).read_bytes()


def changed(name: str, **changes) -> tuple[int, bytes]:
    data = json.loads((FIXTURES / name).read_text(encoding="utf-8"))
    (data.get("offer") or data.get("jobPostingInfo") or data).update(changes)
    return 200, json.dumps(data).encode()


def rows(board):
    return [(p.url, p.role, p.company, p.location) for p in board.postings]


def test_a_recruitee_posting():
    opener = answering(saved("recruitee-offer.json"))

    job = fetch_job("https://globex.recruitee.com/o/backend-engineer?lang=en", opener)

    assert opener.asked == ["https://globex.recruitee.com/api/offers/backend-engineer"]
    assert job == Fetched("Backend Engineer", "Globex", (
        "Location: Lisbon, Portugal\nAdditional locations: Porto, Portugal\nTeam: Platform\nType: Fulltime permanent\nWork model: Hybrid\n\n"
        "Globex moves parcels.\n\nRequirements\n- 5+ years of experience with Python\n- Clear writing"), "Recruitee")


def test_a_recruitee_posting_is_closed_only_when_recruitee_no_longer_has_it():
    url = "https://globex.recruitee.com/o/backend-engineer/c/new"
    assert check_open(url, answering(saved("recruitee-offer.json"))) == Open()
    assert isinstance(check_open(url, answering((404, b'{"error":"Not Found"}'))), Closed)
    assert isinstance(check_open(url, answering(changed("recruitee-offer.json", status="internal"))), Unreadable)


def test_a_recruitee_board():
    opener = answering(saved("recruitee-board.json"))

    board = read_board("https://globex.recruitee.com/", opener)

    assert opener.asked == ["https://globex.recruitee.com/api/offers/"]
    assert (board.link, board.name) == ("https://globex.recruitee.com", "globex")
    assert rows(board) == [
        ("https://globex.recruitee.com/o/backend-engineer", "Backend Engineer", "Globex", "Lisbon, Portugal"),
        ("https://globex.recruitee.com/o/designer", "Designer", "Globex", "Lisbon, Portugal"),
    ]


TEAMTAILOR_JOB = "https://globex.teamtailor.com/jobs/8906025-backend-engineer-mentor"


def test_a_teamtailor_posting_is_found_in_its_companys_feed():
    opener = answering(saved("teamtailor-feed.xml"))

    job = fetch_job(TEAMTAILOR_JOB, opener)

    assert opener.asked == ["https://globex.teamtailor.com/jobs.rss?per_page=100&offset=0"]
    assert job == Fetched("Backend Engineer & Mentor", "Globex", (
        "Location: Helsinki, Finland\nAdditional locations: Porto, Portugal\nTeam: Platform\nWork model: Hybrid\n\n"
        "Globex moves parcels.\n\n- 5+ years of experience with Python"), "Teamtailor")


def test_a_teamtailor_posting_missing_from_the_feed_is_closed_only_when_its_own_page_is_gone():
    gone, feed = "https://globex.teamtailor.com/jobs/1-old-job", saved("teamtailor-feed.xml")
    opener = answering(feed, (404, b""))
    assert isinstance(check_open(gone, opener), Closed)
    assert opener.asked[1] == "https://globex.teamtailor.com/jobs/1"
    assert isinstance(fetch_job(gone, answering(feed, (404, b""))), Closed)

    for page in ((200, b"<html>"), (301, b""), (503, b""), OSError("timed out")):  # still there, perhaps unlisted, or no answer
        assert isinstance(check_open(gone, answering(feed, page), was_listed=True), Unreadable)
    assert check_open(TEAMTAILOR_JOB, answering(feed)) == Open()


def test_a_teamtailor_board_is_read_page_by_page_until_a_page_is_empty():
    empty = (200, b'<?xml version="1.0"?><rss version="2.0"><channel><title>Globex</title></channel></rss>')
    opener = answering(saved("teamtailor-feed.xml"), empty)

    board = read_board("https://globex.teamtailor.com/jobs", opener)

    assert opener.asked == [f"https://globex.teamtailor.com/jobs.rss?per_page=100&offset={n}" for n in (0, 2)]
    assert rows(board) == [
        (TEAMTAILOR_JOB, "Backend Engineer & Mentor", "Globex", "Helsinki, Finland"),
        ("https://globex.teamtailor.com/jobs/8906026-designer", "Designer", "Globex", None),
    ]
    assert board.partial is None


def test_a_feed_that_repeats_itself_is_read_once_and_one_that_defines_entities_is_refused():
    feed = saved("teamtailor-feed.xml")
    opener = answering(feed)  # ignores the offset: the same page every time
    assert len(read_board("https://globex.teamtailor.com", opener).postings) == 2
    assert len(opener.asked) == 2

    bomb = b'<?xml version="1.0"?><!DOCTYPE rss [<!ENTITY a "aaaa">]><rss><channel><title>&a;</title></channel></rss>'
    decoy = bomb.replace(b"<!DOCTYPE", b"<?x <rss ?><!DOCTYPE")
    for body in (bomb, decoy, bomb.decode().encode("utf-16"), b"<rss><channel>", b"<html/>"):
        result = fetch_job(TEAMTAILOR_JOB, answering((200, body)))
        assert result == Unreadable("Teamtailor's answer isn't a job posting jobfarming can read. Read the web page instead.")


def test_a_workable_posting():
    opener = answering(saved("workable-posting.json"))

    job = fetch_job("https://apply.workable.com/globex/j/81B46579FE/apply/", opener)

    assert opener.asked == ["https://apply.workable.com/api/v2/accounts/globex/jobs/81B46579FE"]
    assert job == Fetched("Backend Engineer", None, (
        "Location: Paris, Île-de-France, France\nAdditional locations: Lyon, France\nTeam: Platform\nType: Full-time\nWork model: On-site\n\n"
        "Globex moves parcels.\n\nRequirements\n- 5+ years of experience with Python\n\nBenefits\nFree parcels."), "Workable")


def test_a_workable_posting_is_closed_only_when_workable_no_longer_has_it():
    url = "https://apply.workable.com/globex/j/81B46579FE"
    assert check_open(url, answering(saved("workable-posting.json"))) == Open()
    assert isinstance(check_open(url, answering((404, b"Job not found"))), Closed)
    assert isinstance(check_open(url, answering(changed("workable-posting.json", state="draft"))), Unreadable)


def test_a_short_workable_link_says_to_use_the_long_one_and_sends_nothing():
    opener = answering((200, b""))
    result = fetch_job("https://apply.workable.com/j/81B46579FE", opener)
    assert isinstance(result, Unreadable) and "Open it in a browser and use the address it leads to" in result.reason
    assert opener.asked == []


def test_a_workable_board_gives_a_job_in_several_places_once():
    opener = answering(saved("workable-board.json"))

    board = read_board("https://apply.workable.com/globex/", opener)

    assert opener.asked == ["https://apply.workable.com/api/v1/widget/accounts/globex?details=true"]
    assert rows(board) == [
        ("https://apply.workable.com/globex/j/81B46579FE", "Backend Engineer", "Globex", "Paris, Île-de-France, France"),
        ("https://apply.workable.com/globex/j/19A136F8E2", "Designer", "Globex", "Portugal"),
    ]
    assert "Additional locations: Lyon, France" in board.postings[0].description
    assert "5+ years of experience with Python" in board.postings[0].description


def test_a_smartrecruiters_posting():
    opener = answering(saved("smartrecruiters-posting.json"))

    job = fetch_job("https://jobs.smartrecruiters.com/Globex1/744000167943319-backend-engineer", opener)

    assert opener.asked == ["https://api.smartrecruiters.com/v1/companies/Globex1/postings/744000167943319"]
    assert job == Fetched("Backend Engineer", "Globex", (
        "Location: Lisbon, Portugal\nTeam: Platform\nType: Full-time\nWork model: Hybrid\n\n"
        "Company Description\nGlobex moves parcels.\n\nJob Description\nBuild the parcel API.\n\n"
        "Qualifications\n- 5+ years of experience with Python"), "SmartRecruiters")


def test_a_smartrecruiters_posting_is_closed_only_when_it_is_marked_inactive():
    url = "https://jobs.smartrecruiters.com/Globex1/744000167943319"
    assert check_open(url, answering(saved("smartrecruiters-posting.json"))) == Open()
    assert isinstance(check_open(url, answering(changed("smartrecruiters-posting.json", active=False))), Closed)
    for answer in ((404, b"{}"), (400, b"{}"), changed("smartrecruiters-posting.json", active=None),
                   changed("smartrecruiters-posting.json", id="1")):
        assert isinstance(check_open(url, answering(answer), was_listed=True), Unreadable)


def test_a_smartrecruiters_board_is_read_a_hundred_at_a_time():
    board = json.loads((FIXTURES / "smartrecruiters-board.json").read_text(encoding="utf-8"))
    one, two = board["content"]
    opener = answering(*((200, json.dumps({**board, "content": [job]}).encode()) for job in (one, two)))

    found = read_board("https://careers.smartrecruiters.com/Globex1", opener)

    assert opener.asked == [f"https://api.smartrecruiters.com/v1/companies/Globex1/postings?limit=100&offset={n}" for n in (0, 1)]
    assert rows(found) == [
        ("https://jobs.smartrecruiters.com/Globex1/744000167943319", "Backend Engineer", "Globex", "Lisbon, Portugal"),
        ("https://jobs.smartrecruiters.com/Globex1/744000167943320", "Designer", "Globex", "Lisbon, Portugal"),
    ]
    assert found.partial is None


WORKDAY = "https://globex.wd5.myworkdayjobs.com"
WORKDAY_API = f"{WORKDAY}/wday/cxs/globex/Careers"


@pytest.mark.parametrize("link, api", [
    (f"{WORKDAY}/Careers/job/Portugal-Lisbon/Backend-Engineer_JR100", f"{WORKDAY_API}/job/Portugal-Lisbon/Backend-Engineer_JR100"),
    (f"{WORKDAY}/en-US/Careers/job/Portugal-Lisbon/Backend-Engineer_JR100/apply/applyManually?source=x",
     f"{WORKDAY_API}/job/Portugal-Lisbon/Backend-Engineer_JR100"),
    (f"{WORKDAY}/en-US/Careers/details/Backend-Engineer_JR100?q=python", f"{WORKDAY_API}/job/Backend-Engineer_JR100"),
    (f"{WORKDAY}/Careers/job/S%C3%A3o-Paulo/Backend-Engineer_JR100", f"{WORKDAY_API}/job/S%C3%A3o-Paulo/Backend-Engineer_JR100"),
])
def test_a_workday_posting(link, api):
    opener = answering(saved("workday-posting.json"))

    job = fetch_job(link, opener)

    assert opener.asked == [api]
    assert job == Fetched("Backend Engineer", None, (  # its "company" is a legal entity, such as `2100 Globex Holding`
        "Location: Portugal, Lisbon\nAdditional locations: Portugal, Porto\nType: Full time\nWork model: Hybrid\n\n"
        "Globex moves parcels.\n\n- 5+ years of experience with Python"), "Workday")


def test_a_workday_posting_is_closed_only_when_workday_says_it_is_gone_or_withdrawn():
    url = f"{WORKDAY}/Careers/job/Portugal-Lisbon/Backend-Engineer_JR100"
    gone = b'{"errorCode":"S21","httpStatus":404,"message":"not found: Job_Posting_Anchor_ID=Backend-Engineer_JR100"}'
    no_site = b'{"errorCode":"S21","httpStatus":404,"message":"not found: Job_Posting_Site_ID=Careers"}'
    withdrawn = b'{"errorCode":"S22","httpStatus":403,"message":"permission denied"}'

    assert check_open(url, answering(saved("workday-posting.json"))) == Open()
    assert isinstance(check_open(url, answering((404, gone))), Closed)
    assert isinstance(check_open(url, answering((403, withdrawn))), Closed)
    for answer in ((404, no_site), (404, b"<html>"), (403, b"<html>blocked</html>"), (403, b'["S22"]'), (422, b"{}"), (429, b""),
                   changed("workday-posting.json", posted=False), changed("workday-posting.json", canApply=False)):
        assert isinstance(check_open(url, answering(answer), was_listed=True), Unreadable)


def test_a_workday_board_is_read_twenty_at_a_time_and_its_total_is_taken_from_the_first_answer():
    first = json.loads((FIXTURES / "workday-board.json").read_text(encoding="utf-8"))
    one, two = first["jobPostings"]
    opener = answering((200, json.dumps({"total": 2, "jobPostings": [one]}).encode()), (200, json.dumps({"total": 0, "jobPostings": [two]}).encode()))

    board = read_board(f"{WORKDAY}/en-US/Careers", opener)

    assert opener.asked == [(f"{WORKDAY_API}/jobs", {"appliedFacets": {}, "limit": 20, "offset": n, "searchText": ""}) for n in (0, 1)]
    assert (board.link, board.name, board.partial) == (f"{WORKDAY}/Careers", "globex", None)
    assert rows(board) == [
        (f"{WORKDAY}/Careers/job/Portugal-Lisbon/Backend-Engineer_JR100", "Backend Engineer", None, "2 Locations"),
        (f"{WORKDAY}/Careers/job/Portugal-Porto/Designer_JR101-1", "Designer", None, "Portugal, Porto"),
    ]


def big_workday_board(stop=None):
    """A board of 2,000 postings; after `stop` requests it gives that answer instead."""
    def opener(url, data):
        offset = json.loads(data)["offset"]
        if stop and offset >= stop[0] * 20:
            return stop[1]
        jobs = [{"title": f"Job {n}", "externalPath": f"/job/Lisbon/Job_{n}"} for n in range(offset, offset + 20)]
        return 200, json.dumps({"total": 0 if offset else 2000, "jobPostings": jobs}).encode()
    return opener


def test_a_board_too_large_to_read_whole_or_that_stops_answering_keeps_what_was_read_and_says_so():
    link = f"{WORKDAY}/Careers"
    board = read_board(link, big_workday_board())
    assert len(board.postings) == 100
    assert board.partial == f"Read the first 100 of at least 2000 postings. Open {link} to look through the rest."

    board = read_board(link, big_workday_board(stop=(3, (429, b""))))
    assert len(board.postings) == 60
    assert board.partial == ("Read the first 60 of at least 2000 postings, then: Workday answered HTTP 429 instead of the board. "
                             "Run this again later.")


@pytest.mark.parametrize("links", [
    ("https://globex.recruitee.com/o/backend-engineer", "http://globex.recruitee.com/o/Backend-Engineer/c/new?utm_source=x",
     "https://globex.recruitee.com/l/en/o/backend-engineer"),
    (TEAMTAILOR_JOB, "https://globex.teamtailor.com/jobs/8906025", f"{TEAMTAILOR_JOB}/applications/new",
     "https://globex.teamtailor.com/en-GB/jobs/8906025-backend-engineer-mentor", f"{TEAMTAILOR_JOB}/87bf4458-c896-4582-b7bd-ebcd2bb5cbcd"),
    ("https://apply.workable.com/globex/j/81B46579FE", "https://apply.workable.com/j/81b46579fe/", "apply.workable.com/globex/j/81B46579FE/apply"),
    ("https://jobs.smartrecruiters.com/Globex1/744000167943319-backend-engineer", "https://jobs.smartrecruiters.com/globex1/744000167943319"),
    ("https://jobs.ashbyhq.com/Acme%20Labs/12ab", "https://jobs.ashbyhq.com/acme%20labs/12ab/application"),
    ("https://jobs.lever.co/caf%C3%A9/12ab", "https://jobs.lever.co/caf%c3%a9/12ab/apply"),
    (f"{WORKDAY}/Careers/job/Portugal-Lisbon/Backend-Engineer_JR100", f"{WORKDAY}/en-US/Careers/details/Backend-Engineer_JR100"),
])
def test_one_posting_has_one_key_however_its_link_is_written(links):
    assert len({posting_key(link) for link in links}) == 1


@pytest.mark.parametrize("link", [
    "https://recruitee.com.evil.example/o/x", "https://evil.example/globex.recruitee.com/o/x", "https://www.recruitee.com/o/x",
    "https://a.b.recruitee.com/o/x", "https://globex.recruitee.com@evil.example/o/x", "https://globex.recruitee.com/o/..%2Fadmin",
    "https://globex.recruitee.com/o/%2e%2e", "https://globex.teamtailor.com/jobs/12/../../x", "https://apply.workable.com/../j/ABC",
    "https://jobs.smartrecruiters.com/a%2Fb/123", "https://api.smartrecruiters.com/Globex1/123",
    f"{WORKDAY}/Careers/job/../../../x", f"{WORKDAY}/Careers/job/%2e%2e/x_JR1", f"{WORKDAY}/Careers/job/a%2Fb/x_JR1",
    f"{WORKDAY}/Careers/job/a%5Cb/x_JR1", f"{WORKDAY}/Careers/job/a%0Ab/x_JR1", f"{WORKDAY}/wday/cxs/globex/Careers/job/x_JR1",
    "https://globex.wd5.myworkdayjobs.com.evil.example/Careers/job/x_JR1", "https://wd5.myworkdayjobs.com/Careers/job/x_JR1",
])
def test_a_link_that_only_looks_like_a_job_systems_sends_nothing(link):
    opener = answering((200, b"{}"))
    assert isinstance(fetch_job(link, opener), NotSupported)
    assert opener.asked == []


def test_a_board_cant_put_a_link_to_anywhere_else_in_the_pipeline():
    bad = ["https://evil.example/job/x", "/job/../../x_JR1", "/job/Lisbon/x JR1\n[NEW] fake", "//evil.example/job/x", "/admin/x", "/job/x?y=1#z"]
    jobs = [{"title": "Job", "externalPath": path} for path in bad] + [{"title": "No path"}, "not a job"]
    board = read_board(f"{WORKDAY}/Careers", answering((200, json.dumps({"total": 8, "jobPostings": jobs}).encode())))
    assert board.postings == []

    feed = (FIXTURES / "teamtailor-feed.xml").read_text(encoding="utf-8").replace("https://jobs.globex.example/jobs/8906025", "https://evil.example/jobs/8906025")
    board = read_board("https://globex.teamtailor.com", answering((200, feed.encode())))
    assert board.postings[0].url == TEAMTAILOR_JOB


def test_a_real_request_posts_json_and_keeps_the_body_of_an_error():
    """Workday's boards are asked for with a POST, and it says why a posting is gone in the body of its 403 or 404."""
    asked = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            asked.append((self.headers["Content-Type"], self.rfile.read(int(self.headers["Content-Length"]))))
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"{}")

        def do_GET(self):
            self.send_response(403)
            self.end_headers()
            self.wfile.write(b'{"errorCode":"S22"}')

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        url = f"http://127.0.0.1:{server.server_port}/"
        assert open_board(url, b'{"limit":20}') == (200, b"{}")
        assert asked == [("application/json", b'{"limit":20}')]
        assert open_board(url) == (403, b'{"errorCode":"S22"}')
    finally:
        server.shutdown()
        server.server_close()


def companies(root, text):
    (root / "data").mkdir(exist_ok=True)
    (root / "data" / "companies.yaml").write_text(text, encoding="utf-8")


def test_a_scan_keeps_what_it_read_of_a_large_board_and_reports_the_rest(tmp_path):
    companies(tmp_path, f"- {{name: Globex, board: {WORKDAY}/Careers}}\n")
    waits = []

    report = scan(tmp_path, big_workday_board(), waits.append)

    assert (len(report.added), report.read, report.failed) == (100, 1, [])
    assert report.partial == [("Globex", f"Read the first 100 of at least 2000 postings. Open {WORKDAY}/Careers to look through the rest.")]
    assert waits == [20.0] * 4  # Workday refuses a robot that asks more often; the others are asked once a second


def test_a_large_smartrecruiters_board_is_read_up_to_fifty_pages(tmp_path):
    companies(tmp_path, "- {name: Globex, board: https://jobs.smartrecruiters.com/Globex1}\n")
    waits = []

    def opener(url):
        offset = int(url.rpartition("=")[2])
        return 200, json.dumps({"totalFound": 9000, "content": [{"id": str(n), "name": f"Dev {n}"} for n in range(offset, offset + 100)]}).encode()

    report = scan(tmp_path, opener, waits.append)
    assert (len(report.added), waits) == (5000, [1.0] * 49)
    assert report.partial[0][1].startswith("Read the first 5000 of at least 9000 postings.")


def test_tracking_a_large_board_reads_only_its_first_page(tmp_path):
    companies(tmp_path, "")
    opener = answering((200, json.dumps({"total": 2000, "jobPostings": [{"title": "Dev", "externalPath": "/job/Lisbon/Dev_JR1"}]}).encode()))

    tracked = add_company(tmp_path, f"{WORKDAY}/en-US/Careers/job/Lisbon/Dev_JR1", opener=opener)

    assert (tracked.name, tracked.link, tracked.postings) == ("Globex", f"{WORKDAY}/Careers", 2000)
    assert len(opener.asked) == 1


def test_a_smartrecruiters_company_with_no_jobs_isnt_tracked_since_it_may_not_exist(tmp_path):
    companies(tmp_path, "")
    nothing = (200, b'{"offset":0,"limit":100,"totalFound":0,"content":[]}')

    result = add_company(tmp_path, "https://jobs.smartrecruiters.com/Globexx", opener=answering(nothing))

    assert result == BoardFailure("SmartRecruiters lists no jobs for `Globexx`, and answers the same for a company it doesn't have. Check the "
                                  "name in the link; if it is right, track the company once it has a job open.")
    companies(tmp_path, "- {name: Globex, board: https://jobs.smartrecruiters.com/Globex1}\n")  # tracked, and not hiring now
    assert scan(tmp_path, answering(nothing)).failed == []


def test_a_years_limit_is_read_from_requirements_given_apart_from_the_description():
    asks = "<ul><li>8+ years of professional experience</li></ul>"
    for name, url in (("recruitee-offer.json", "https://globex.recruitee.com/o/backend-engineer"),
                      ("workable-posting.json", "https://apply.workable.com/globex/j/81B46579FE")):
        job = fetch_job(url, answering(changed(name, description="<h3>About the role</h3><p>You move parcels.</p>", requirements=asks)))
        found = years_required(job.text)
        assert over_limit(found, 3), name


def feed_page(first, count):
    """One page of a Teamtailor feed, with `count` postings from id `first` on."""
    items = "".join(f"<item><title>Job {n}</title><description>Text</description><link>https://x.example/jobs/{n}-job</link></item>"
                    for n in range(first, first + count))
    return 200, f"<rss><channel><title>Globex</title>{items}</channel></rss>".encode()


def test_a_teamtailor_posting_past_the_first_page_of_a_long_feed_is_found():
    opener = answering(feed_page(1000, 100), feed_page(1100, 50))
    job = fetch_job("https://globex.teamtailor.com/jobs/1120-job", opener)
    assert isinstance(job, Fetched) and job.title == "Job 1120"
    assert opener.asked == [f"https://globex.teamtailor.com/jobs.rss?per_page=100&offset={n}" for n in (0, 100)]

    opener = answering(*[feed_page(1000, 100)] * 2, (200, b"page"))  # a feed that ignores the offset is not read for ever
    assert isinstance(fetch_job("https://globex.teamtailor.com/jobs/1-old", opener), Unreadable)
    assert len(opener.asked) == 3


@pytest.mark.parametrize("total", [{}, {"total": "40"}, {"total": None}, {"total": True}])
def test_a_board_whose_count_is_missing_or_odd_is_still_read(total):
    job = {"title": "Dev", "externalPath": "/job/Lisbon/Dev_JR1"}
    pages = [(200, json.dumps({**total, "jobPostings": jobs}).encode()) for jobs in ([job], [])]

    board = read_board(f"{WORKDAY}/Careers", answering(*pages))

    assert [p.role for p in board.postings] == ["Dev"] and board.count == 1


def test_a_board_that_ends_before_its_own_count_says_so_and_a_page_of_repeats_doesnt_end_it():
    def page(*numbers):
        return 200, json.dumps({"total": 5, "jobPostings": [{"title": "Dev", "externalPath": f"/job/Lisbon/Dev_{n}"} for n in numbers]}).encode()

    board = read_board(f"{WORKDAY}/Careers", answering(page(1, 2), page(1, 2), page(3)))
    assert len(board.postings) == 3 and board.partial is None

    board = read_board(f"{WORKDAY}/Careers", answering(page(1, 2), page()))
    assert board.partial == f"Read the first 2 of at least 5 postings. Open {WORKDAY}/Careers to look through the rest."


def test_a_scan_waits_between_companies_on_the_same_job_system_even_on_their_own_hosts(tmp_path):
    companies(tmp_path, "".join(f"- {{name: {n}, board: https://{n}.recruitee.com}}\n" for n in ("acme", "globex", "initech")))
    waits = []

    scan(tmp_path, answering(saved("recruitee-board.json")), waits.append)

    assert waits == [1.0, 1.0]


def test_a_scan_asks_again_after_a_pause_when_a_job_system_says_it_is_asked_too_often(tmp_path):
    companies(tmp_path, "- {name: Globex, board: https://globex.recruitee.com}\n")
    waits, busy = [], (429, b"")

    report = scan(tmp_path, answering(busy, busy, saved("recruitee-board.json")), waits.append)
    assert (len(report.added), report.failed, waits) == (2, [], [10.0, 30.0])

    report = scan(tmp_path, answering(busy), waits.append)  # it gives up in the end
    assert report.failed == [("Globex", "Recruitee answered HTTP 429 instead of the board. Run this again later.")]


def test_one_posting_is_asked_for_again_after_a_pause_when_its_system_is_busy(monkeypatch):
    """Workday refuses a request that comes right after another, such as adding a job just after a scan."""
    waits, url = [], f"{WORKDAY}/Careers/job/Portugal-Lisbon/Backend-Engineer_JR100"
    monkeypatch.setattr("jobfarming.search.fetch.time.sleep", waits.append)
    answers = [(429, b""), saved("workday-posting.json")]
    monkeypatch.setattr("jobfarming.search.fetch._urlopen", lambda url: answers.pop(0))

    assert check_open(url) == Open()
    assert waits == [10.0]


@pytest.mark.parametrize("url", ["https://globex.recruitee.com/o/backend-engineer", "https://apply.workable.com/globex/j/81B46579FE"])
def test_an_outage_or_a_refusal_never_reads_as_closed(url):
    assert isinstance(check_open(url, answering((410, b""))), Closed)
    for status in (403, 429, 500, 503):
        assert isinstance(check_open(url, answering((status, b"")), was_listed=True), Unreadable)


def test_a_recruitee_posting_without_a_status_is_open():
    data = json.loads(saved("recruitee-offer.json")[1])
    data["offer"].pop("status", None)

    assert check_open("https://globex.recruitee.com/o/backend-engineer", answering((200, json.dumps(data).encode()))) == Open()


def test_a_teamtailor_job_is_closed_only_when_the_feed_lacks_it_and_its_page_is_gone():
    gone = "https://globex.teamtailor.com/jobs/1-old-job"

    for status in (404, 410):  # the whole feed is missing: that says nothing about one job
        assert isinstance(check_open(gone, answering((status, b"")), was_listed=True), Unreadable)
    assert isinstance(check_open(gone, answering(saved("teamtailor-feed.xml"), (410, b""))), Closed)


@pytest.mark.parametrize("status, code", [(500, "S21"), (500, "S22"), (403, "S99")])
def test_a_workday_error_that_isnt_its_word_for_gone_is_unreadable(status, code):
    body = json.dumps({"errorCode": code, "message": "not found: Job_Posting_Anchor_ID=x"}).encode()
    url = f"{WORKDAY}/Careers/job/Portugal-Lisbon/Backend-Engineer_JR100"

    assert isinstance(check_open(url, answering((status, body)), was_listed=True), Unreadable)


# Breezy HR and Gem (#56).

BREEZY_JOB = "https://globex.breezy.hr/p/5a1b2c3d4e5f-backend-engineer"


def test_a_breezy_posting_is_read_from_its_page():
    opener = answering((200, (FIXTURES / "breezy-posting.html").read_bytes()))

    job = fetch_job(f"{BREEZY_JOB}/apply?source=x", opener)

    assert opener.asked == ["https://globex.breezy.hr/p/5a1b2c3d4e5f"]  # its id alone: no other text from the link is sent
    assert (job.title, job.company, job.source) == ("Backend Engineer", "Globex", "Breezy HR")
    assert job.text.startswith("Location: Lisbon, Portugal\nTeam: Engineering\nType: Full-Time\nWork model: Remote (within locations)\n\n")
    for line in ("About us", "Globex moves parcels.", "Nested block.", "- 5+ years of experience with Python", "- Clear writing"):
        assert line in job.text.splitlines()
    assert "not this" not in job.text and "Apply" not in job.text


def breezy_page(banner: str, description: str, og_title: str) -> tuple[int, bytes]:
    return 200, (f'<html><head><meta property="og:title" content="{og_title}"></head><body><div class="banner">{banner}</div>'
                 f'<div class="description">{description}</div></body></html>').encode()


def test_a_breezy_page_keeps_every_character_of_its_title_facts_and_text():
    banner = ('<h1>R&D Engineer</h1><ul class="meta"><li class="department"><span>R&amp;D</span></li></ul><ul class="meta">'
              '<li class="location"><i></i><span>S&atilde;o Paulo, BR</span><span class="spacer"> - </span><span>Remote OK</span></li></ul>')
    text = ('<p>Join our R&D team at AT&T. Under &lt;2 years is fine.</p><p>Write to <a href="mailto:jobs@acme.example">us</a>.</p>'
            '<noscript>hidden</noscript><template>hidden</template>')

    job = fetch_job(BREEZY_JOB, answering(breezy_page(banner, text, "R&amp;D Engineer at Acme &amp; Sons")))

    assert (job.title, job.company) == ("R&D Engineer", "Acme & Sons")
    assert job.text.startswith("Location: São Paulo, BR\nTeam: R&D\nWork model: Remote OK\n\n")
    assert "Join our R&D team at AT&T. Under <2 years is fine." in job.text
    assert "Write to us (jobs@acme.example)." in job.text
    assert "hidden" not in job.text


def test_a_breezy_posting_is_closed_only_when_breezy_no_longer_has_it():
    assert check_open(BREEZY_JOB, answering((200, (FIXTURES / "breezy-posting.html").read_bytes()))) == Open()
    assert isinstance(check_open(BREEZY_JOB, answering((404, b"Not Found"))), Closed)
    assert isinstance(check_open(BREEZY_JOB, answering((302, b"Found. Redirecting to /"))), Unreadable)
    assert isinstance(check_open(BREEZY_JOB, answering((200, b"<html><body><h1>Jobs at Globex</h1></body></html>"))), Unreadable)


def test_a_breezy_board():
    opener = answering(saved("breezy-board.json"))

    board = read_board("https://globex.breezy.hr/", opener)

    assert opener.asked == ["https://globex.breezy.hr/json"]
    assert (board.link, board.name) == ("https://globex.breezy.hr", "globex")
    assert rows(board) == [
        (BREEZY_JOB, "Backend Engineer", "Globex", "Lisbon, Portugal"),
        ("https://globex.breezy.hr/p/6b2c3d4e5f6a-designer", "Designer", "Globex", "Porto, Portugal"),
    ]


GEM_JOB = "https://jobs.gem.com/globex/4003629005"


def test_a_gem_posting():
    opener = answering(saved("gem-posting.json"))

    job = fetch_job(f"{GEM_JOB}?src=x", opener)

    assert opener.asked == ["https://api.gem.com/job_board/v0/globex/job_posts/4003629005"]
    assert (job.title, job.company, job.source) == ("Backend Engineer", None, "Gem")
    assert job.text.startswith("Location: Lisbon, Portugal\nTeam: Engineering\nWork model: Remote\n\n")
    assert "Globex moves parcels." in job.text and "- 5+ years of experience with Python" in job.text


def test_a_gem_posting_is_closed_only_when_gem_no_longer_has_it():
    assert check_open(GEM_JOB, answering(saved("gem-posting.json"))) == Open()
    assert isinstance(check_open(GEM_JOB, answering((404, b'{"message":"Job post with ID 4003629005 not found"}'))), Closed)
    assert isinstance(check_open(GEM_JOB, answering((500, b""))), Unreadable)


def test_a_gem_board():
    opener = answering(saved("gem-board.json"))

    board = read_board("https://jobs.gem.com/globex", opener)

    assert opener.asked == ["https://api.gem.com/job_board/v0/globex/job_posts/"]
    assert (board.link, board.name) == ("https://jobs.gem.com/globex", "globex")
    assert rows(board) == [
        (GEM_JOB, "Backend Engineer", None, "Lisbon, Portugal"),
        ("https://jobs.gem.com/globex/am9icG9zdDpAbC_dEf-Gh1", "Designer", None, "Porto, Portugal"),  # Gem has ids of both kinds
    ]


@pytest.mark.parametrize("links", [
    (BREEZY_JOB, "http://Globex.breezy.hr/p/5a1b2c3d4e5f-backend-engineer/apply", "https://globex.breezy.hr/p/5a1b2c3d4e5f"),
    (GEM_JOB, "https://jobs.gem.com/Globex/4003629005/", "https://jobs.gem.com/globex/4003629005?utm_source=x"),
])
def test_a_breezy_or_gem_posting_has_one_key_however_its_link_is_written(links):
    assert len({posting_key(link) for link in links}) == 1


def test_gem_ids_that_differ_only_in_case_are_different_postings():
    assert posting_key("https://jobs.gem.com/globex/am9icG9zdDpAbC") != posting_key("https://jobs.gem.com/globex/am9icG9zdDpabc")
    opener = answering(saved("gem-posting.json"))
    fetch_job("https://jobs.gem.com/globex/am9icG9zdDpAbC", opener)
    assert opener.asked == ["https://api.gem.com/job_board/v0/globex/job_posts/am9icG9zdDpAbC"]


def test_a_gem_posting_on_a_board_gem_no_longer_has_is_not_called_closed():
    renamed = (404, b'{"message":"Job board with vanity URL path globex not found"}')
    assert isinstance(check_open(GEM_JOB, answering(renamed)), Unreadable)
    assert isinstance(check_open(GEM_JOB, answering((404, b'{"message":"Job post with ID 4003629005 not found"}'))), Closed)


def test_a_breezy_board_posting_with_an_odd_slug_is_linked_by_its_id_and_one_without_an_id_is_left_out():
    board = json.loads((FIXTURES / "breezy-board.json").read_text(encoding="utf-8"))
    board[0]["friendly_id"] = "5a1b2c3d4e5f-ingénieur backend"
    board[1]["id"] = ""
    board[1]["friendly_id"] = "anything-at-all"

    found = read_board("https://globex.breezy.hr", answering((200, json.dumps(board).encode())))

    assert [p.url for p in found.postings] == ["https://globex.breezy.hr/p/5a1b2c3d4e5f"]
    assert "Work model: Remote" in found.postings[0].description


@pytest.mark.parametrize("link", [
    "https://breezy.hr.evil.example/p/5a1b2c3d4e5f-x", "https://www.breezy.hr/p/5a1b2c3d4e5f-x", "https://a.b.breezy.hr/p/5a1b2c3d4e5f",
    "https://globex.breezy.hr/p/..%2Fadmin", "https://globex.breezy.hr/p/5a1b2c3d4e5f/../../x",
    "https://jobs.gem.com.evil.example/globex/1", "https://jobs.gem.com/globex/..%2F1", "https://jobs.gem.com/a%2Fb/1",
    "https://api.gem.com/job_board/v0/globex/job_posts/1",
])
def test_a_link_that_only_looks_like_breezy_or_gem_sends_nothing(link):
    opener = answering((200, b"{}"))
    assert isinstance(fetch_job(link, opener), NotSupported)
    assert opener.asked == []


def test_each_board_gives_the_day_a_posting_was_posted_where_its_job_system_says():
    from datetime import UTC, datetime
    now = datetime(2026, 12, 22, 12, tzinfo=UTC)
    empty_feed = (200, b'<?xml version="1.0"?><rss version="2.0"><channel><title>Globex</title></channel></rss>')
    smart = json.loads((FIXTURES / "smartrecruiters-board.json").read_text(encoding="utf-8"))
    smart["content"][0]["releasedDate"] = "2026-12-05T10:00:00.000Z"
    workday = json.loads((FIXTURES / "workday-board.json").read_text(encoding="utf-8"))
    workday["jobPostings"][0]["postedOn"] = "Posted 3 Days Ago"
    workday["jobPostings"][1]["postedOn"] = "Posted 30+ Days Ago"  # no telling how long ago
    days = {
        "https://globex.recruitee.com/": [answering(saved("recruitee-board.json")), ["2026-12-10"] * 2],
        "https://globex.teamtailor.com/jobs": [answering(saved("teamtailor-feed.xml"), empty_feed), ["2026-12-18", None]],  # the second gives no date
        "https://apply.workable.com/globex/": [answering(saved("workable-board.json")), ["2026-12-01"] * 2],
        "https://careers.smartrecruiters.com/Globex1": [answering((200, json.dumps(smart).encode())), ["2026-12-05", None]],
        f"{WORKDAY}/Careers": [answering((200, json.dumps(workday).encode()), (200, json.dumps({"total": 0, "jobPostings": []}).encode())),
                               ["2026-12-19", None]],
        "https://globex.breezy.hr/": [answering(saved("breezy-board.json")), ["2026-12-03", "2026-12-01"]],
        "https://jobs.gem.com/globex": [answering(saved("gem-board.json")), ["2026-03-25", None]],  # created is not posted
    }

    for link, (opener, posted) in days.items():
        assert [p.posted for p in read_board(link, opener, now=now).postings] == posted, link


# BambooHR, Personio, Rippling and Pinpoint.

BAMBOO_JOB = "https://globex.bamboohr.com/careers/42"
PERSONIO_JOB = "https://globex.jobs.personio.com/job/42"
UUID, OTHER_UUID = "1c9f7a52-3b1d-4c77-9a53-0d1f2e3a4b5c", "2c9f7a52-3b1d-4c77-9a53-0d1f2e3a4b5c"
RIPPLING_JOB = f"https://ats.rippling.com/globex/jobs/{UUID}"
PINPOINT_JOB = f"https://globex.pinpointhq.com/en/postings/{UUID}"
PERSONIO_FEED, PERSONIO_ENGLISH = saved("personio-feed.xml"), saved("personio-feed-en.xml")


def test_a_bamboohr_posting():
    opener = answering(saved("bamboohr-posting.json"))

    job = fetch_job(f"{BAMBOO_JOB}?source=x", opener)

    assert opener.asked == ["https://globex.bamboohr.com/careers/42/detail"]
    assert job == Fetched("Backend Engineer", None, (
        "Location: Remote, India\nTeam: Platform\nType: Full-Time\nWork model: Remote\nPay: $98000-$129000\n\n"
        "Globex moves parcels.\n\nRequirements\n\n- 5+ years of experience with Python"), "BambooHR")


def test_a_bamboohr_posting_is_closed_only_when_bamboohr_no_longer_has_it():
    assert check_open(BAMBOO_JOB, answering(saved("bamboohr-posting.json"))) == Open()
    assert isinstance(check_open(BAMBOO_JOB, answering((404, b'{"type":"not_found"}'))), Closed)
    assert isinstance(check_open(BAMBOO_JOB, answering((302, b""))), Unreadable)  # a company it doesn't have
    draft = json.loads(saved("bamboohr-posting.json")[1])
    draft["result"]["jobOpening"]["jobOpeningStatus"] = "On Hold"
    assert isinstance(check_open(BAMBOO_JOB, answering((200, json.dumps(draft).encode()))), Unreadable)


def test_a_bamboohr_board():
    opener = answering(saved("bamboohr-board.json"))

    board = read_board("https://globex.bamboohr.com/careers", opener)

    assert opener.asked == ["https://globex.bamboohr.com/careers/list"]
    assert (board.link, board.name) == ("https://globex.bamboohr.com/careers", "globex")
    assert rows(board) == [(BAMBOO_JOB, "Backend Engineer", None, "Remote, India"),
                           ("https://globex.bamboohr.com/careers/43", "Designer", None, "Manchester, Greater Manchester")]


def test_a_rippling_posting():
    opener = answering(saved("rippling-posting.json"))

    job = fetch_job(f"https://ats.rippling.com/en-GB/globex/jobs/{UUID}?src=x", opener)

    assert opener.asked == [f"https://api.rippling.com/platform/api/ats/v1/board/globex/jobs/{UUID}"]
    assert job == Fetched("Backend Engineer", "Globex Inc.", (
        "Location: Lisbon, Portugal\nAdditional locations: Remote (Portugal)\nTeam: Platform\nType: Salaried, full-time\n"
        "Pay: 60,000 to 80,000.50 EUR a year (Lisbon)\n\n"
        "Globex moves parcels.\n\nRequirements\n\n- 5+ years of experience with Python"), "Rippling")


def test_a_rippling_posting_is_closed_only_when_its_board_is_still_there():
    assert check_open(RIPPLING_JOB, answering(saved("rippling-posting.json"))) == Open()
    assert isinstance(check_open(RIPPLING_JOB, answering((404, b'{"ok": false, "error": "There was a client validation error"}'))), Closed)
    renamed = (404, b'{"error_code":"RESOURCE_NOT_FOUND","message":"Job Board not found","resource":null}')
    assert isinstance(check_open(RIPPLING_JOB, answering(renamed)), Unreadable)


def test_a_rippling_board_lists_a_job_in_several_places_once():
    opener = answering(saved("rippling-board.json"))

    board = read_board("https://ats.rippling.com/en-GB/globex/jobs", opener)

    assert opener.asked == ["https://api.rippling.com/platform/api/ats/v1/board/globex/jobs"]
    assert (board.link, board.name) == ("https://ats.rippling.com/globex/jobs", "globex")
    assert rows(board) == [(RIPPLING_JOB, "Backend Engineer", None, "Lisbon, Portugal; Remote (Portugal)"),
                           (f"https://ats.rippling.com/globex/jobs/{OTHER_UUID}", "Designer", None, "Porto, Portugal")]


def test_a_pinpoint_posting_is_read_from_its_companys_board():
    opener = answering(saved("pinpoint-board.json"))

    job = fetch_job(PINPOINT_JOB, opener)

    assert opener.asked == ["https://globex.pinpointhq.com/postings.json"]
    assert (job.title, job.company, job.source) == ("Backend Engineer", None, "Pinpoint")
    assert job.text.startswith("Location: Lisbon, Lisboa\nTeam: Platform\nType: Full Time\nWork model: Hybrid\nPay: £60,000\nClosing date: 2027-01-31\n\n")
    assert "Globex moves parcels.\n\nKey Responsibilities\nBuild the platform.\n\nSkills\n- 5+ years of experience with Python" in job.text
    assert "Pay:" not in fetch_job(PINPOINT_JOB.replace(UUID, OTHER_UUID), opener).text  # the company hides it


def test_a_pinpoint_posting_off_its_board_is_closed_only_when_its_page_is_gone():
    url = PINPOINT_JOB.replace(UUID, "3c9f7a52-3b1d-4c77-9a53-0d1f2e3a4b5c")
    assert check_open(PINPOINT_JOB, answering(saved("pinpoint-board.json"))) == Open()
    opener = answering(saved("pinpoint-board.json"), (404, b""))
    assert isinstance(check_open(url, opener), Closed) and opener.asked[1] == url
    assert isinstance(check_open(url, answering(saved("pinpoint-board.json"), (406, b""))), Unreadable)
    assert isinstance(check_open(url, answering((404, b""))), Unreadable)


def test_a_pinpoint_board():
    board = read_board("https://globex.pinpointhq.com/", answering(saved("pinpoint-board.json")))

    assert (board.link, board.name) == ("https://globex.pinpointhq.com", "globex")
    assert rows(board) == [(PINPOINT_JOB, "Backend Engineer", None, "Lisbon, Lisboa"),
                           (PINPOINT_JOB.replace(UUID, OTHER_UUID), "Designer", None, "Porto, Lisboa")]
    assert "5+ years" in board.postings[0].description


def test_a_personio_posting():
    opener = answering(PERSONIO_ENGLISH, PERSONIO_FEED)  # in English first: the years filter reads no other language

    job = fetch_job(f"{PERSONIO_JOB}?language=de&display=de", opener)

    assert opener.asked == ["https://globex.jobs.personio.com/xml?language=en", "https://globex.jobs.personio.com/xml"]
    assert job == Fetched("Backend Engineer (m/w/d)", "Globex GmbH", (
        "Location: Berlin\nAdditional locations: Lisbon\nTeam: Platform\nType: Permanent, full-time\n\n"
        "Your profile\n- 5+ years of experience with Python"), "Personio")


def test_a_personio_posting_written_in_english_is_read_in_english():
    opener = answering(PERSONIO_ENGLISH)

    job = fetch_job("https://globex.jobs.personio.de/job/43", opener)

    assert opener.asked == ["https://globex.jobs.personio.com/xml?language=en"]
    assert job.title == "Designer" and "5+ years of experience with Python" in job.text


def test_a_personio_posting_is_closed_only_when_its_page_is_gone_too():
    gone = PERSONIO_JOB.replace("42", "99")
    assert check_open(PERSONIO_JOB, answering(PERSONIO_FEED)) == Open()
    opener = answering(PERSONIO_ENGLISH, PERSONIO_FEED, (404, b""))
    assert isinstance(check_open(gone, opener), Closed) and opener.asked[2] == gone
    assert isinstance(check_open(gone, answering(PERSONIO_ENGLISH, PERSONIO_FEED, (200, b"<html>"))), Unreadable)
    assert isinstance(check_open(PERSONIO_JOB, answering((404, b""))), Unreadable)
    assert isinstance(fetch_job(PERSONIO_JOB, answering((200, b'<!DOCTYPE x [<!ENTITY a "b">]><workzag-jobs/>'))), Unreadable)


def test_a_personio_board_lists_a_posting_it_gives_no_text_for():
    opener = answering(PERSONIO_FEED)

    board = read_board("https://globex.jobs.personio.com", opener)

    assert opener.asked == ["https://globex.jobs.personio.com/xml"] and board.name == "globex"
    assert rows(board) == [(PERSONIO_JOB, "Backend Engineer (m/w/d)", "Globex GmbH", "Berlin; Lisbon"),
                           (PERSONIO_JOB.replace("42", "43"), "Designer", "Globex GmbH", "Berlin; Lisbon")]


@pytest.mark.parametrize("links", [
    (BAMBOO_JOB, "http://Globex.bamboohr.com/careers/42/", f"{BAMBOO_JOB}/detail"),
    (PERSONIO_JOB, "https://globex.jobs.personio.de/job/42?language=en"),
    (RIPPLING_JOB, f"https://ats.rippling.com/de-DE/globex/jobs/{UUID.upper()}/apply?step=application"),
    (PINPOINT_JOB, PINPOINT_JOB.replace("/en/", "/de/"), PINPOINT_JOB + "/applications/new"),
])
def test_each_new_systems_posting_has_one_key_however_its_link_is_written(links):
    assert len({posting_key(link) for link in links}) == 1


@pytest.mark.parametrize("link", ["https://globex.bamboohr.com/login", "https://globex.jobs.personio.com/imprint", "https://ats.rippling.com/globex/jobs",
                                  "https://globex.pinpointhq.com/en/about", "https://bamboohr.com.evil.example/careers/42", "https://www.bamboohr.com/careers/42"])
def test_a_link_that_names_no_posting_on_the_new_systems_is_not_read(link):
    assert isinstance(fetch_job(link, lambda *a: pytest.fail("nothing should be asked")), NotSupported)


def test_a_personio_posting_listed_without_text_in_either_language_is_open_but_not_saved():
    french_only = answering(PERSONIO_FEED)  # 43 has no text in this feed, whichever language is asked for
    assert check_open(PERSONIO_JOB.replace("42", "43"), french_only) == Open()
    assert len(french_only.asked) == 2  # both languages, and never the page
    assert isinstance(fetch_job(PERSONIO_JOB.replace("42", "43"), answering(PERSONIO_FEED)), Unreadable)


def test_a_personio_companys_two_addresses_are_one_board():
    boards = [read_board(f"https://globex.jobs.personio.{domain}/", answering(PERSONIO_FEED)) for domain in ("com", "de")]
    assert {board.link for board in boards} == {"https://globex.jobs.personio.com"}


def pinpoint_until(deadline: str) -> tuple[int, bytes]:
    data = json.loads(saved("pinpoint-board.json")[1])
    data["data"][0]["deadline_at"] = deadline
    return 200, json.dumps(data).encode()


def test_a_pinpoint_posting_past_its_deadline_is_closed_and_the_day_is_the_one_the_employer_wrote():
    assert isinstance(check_open(PINPOINT_JOB, answering(pinpoint_until("2020-01-31T23:59:00Z"))), Closed)
    assert len(read_board("https://globex.pinpointhq.com", answering(pinpoint_until("2020-01-31T23:59:00Z"))).postings) == 1
    assert "Closing date: 2099-01-31\n" in fetch_job(PINPOINT_JOB, answering(pinpoint_until("2099-01-31T23:59:00-05:00"))).text


def test_a_broken_entry_on_a_rippling_board_doesnt_hide_the_rest():
    data = [{"name": "No id"}, None, *json.loads(saved("rippling-board.json")[1])]
    assert len(read_board("https://ats.rippling.com/globex/jobs", answering((200, json.dumps(data).encode()))).postings) == 2


@pytest.mark.parametrize(("low", "high", "said"), [(50, None, "from 50 USD an hour"), (None, 80.5, "up to 80.50 USD an hour"), (50, 50, "50 USD an hour")])
def test_a_rippling_posting_keeps_pay_stated_at_one_end(low, high, said):
    pay = [{"location": None, "currency": "USD", "frequency": "HOUR", "rangeStart": low, "rangeEnd": high}]
    assert f"Pay: {said}\n" in fetch_job(RIPPLING_JOB, answering(changed("rippling-posting.json", payRangeDetails=pay))).text


def test_a_bamboohr_posting_fills_a_place_from_either_field_and_keeps_its_pay_on_one_line():
    data = json.loads(saved("bamboohr-posting.json")[1])
    data["result"]["jobOpening"] |= {"atsLocation": {"country": "United States", "state": None, "city": None},
                                     "location": {"city": "Austin", "state": "Texas", "addressCountry": None}, "compensation": "$98,000\nplus bonus"}
    text = fetch_job(BAMBOO_JOB, answering((200, json.dumps(data).encode()))).text
    assert text.startswith("Location: Austin, Texas, United States\n") and "Pay: $98,000 plus bonus\n" in text


def test_a_bamboohr_board_that_isnt_there_says_how_to_stop_tracking_it():
    board = read_board("https://globex.bamboohr.com/careers", answering((302, b"")))
    assert isinstance(board, BoardFailure) and "remove-company https://globex.bamboohr.com/careers" in board.message


def test_a_rippling_answer_about_another_posting_is_never_taken_for_the_one_asked_for():
    assert isinstance(fetch_job(RIPPLING_JOB.replace(UUID, OTHER_UUID), answering(saved("rippling-posting.json"))), Unreadable)


def test_a_pinpoint_deadline_given_as_a_day_lasts_until_that_day_is_over():
    status, body = saved("pinpoint-board.json")
    board = json.loads(body)
    board["data"][0]["deadline_at"] = "2026-12-29"
    answer = (status, json.dumps(board).encode())

    assert isinstance(fetch_job(PINPOINT_JOB, answering(answer), now=datetime(2026, 12, 29, 18, tzinfo=UTC)), Fetched)
    assert isinstance(fetch_job(PINPOINT_JOB, answering(answer), now=datetime(2026, 12, 31, 18, tzinfo=UTC)), Closed)


def test_a_personio_feed_that_starts_with_a_byte_order_mark_is_read():
    status, body = PERSONIO_ENGLISH
    assert isinstance(fetch_job("https://globex.jobs.personio.de/job/43", answering((status, b"\xef\xbb\xbf" + body))), Fetched)


def test_a_pinpoint_deadline_that_never_comes_is_no_deadline():
    status, body = saved("pinpoint-board.json")
    board = json.loads(body)
    board["data"][0]["deadline_at"] = "9999-12-31"
    assert isinstance(fetch_job(PINPOINT_JOB, answering((status, json.dumps(board).encode()))), Fetched)
