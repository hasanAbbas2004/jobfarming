"""Job feeds: sites that list postings from many companies (#59). `read_feed(name, opener)` with saved answers shaped like
the real ones (tests/fixtures/feeds/, made-up companies and jobs), `add_feed`, and the scan that reads them."""

import json
from pathlib import Path

import pytest
from ruamel.yaml import YAML

from jobfarming.jobs import add_job
from jobfarming.search.feeds import FEEDS, FeedError, add_feed, read_feed
from jobfarming.search.fetch import Board, BoardFailure
from jobfarming.search.scan import scan

FIXTURES = Path(__file__).parent / "fixtures" / "feeds"


def answering(*answers):
    """An opener that gives each request the next answer (the last one again after that), and records the requests."""
    queue, asked = list(answers), []

    def opener(url: str, data: bytes | None = None) -> tuple[int, bytes]:
        asked.append(url)
        answer = queue.pop(0) if len(queue) > 1 else queue[0]
        if isinstance(answer, BaseException):
            raise answer
        return answer

    opener.asked = asked
    return opener


def saved(name: str) -> tuple[int, bytes]:
    return 200, (FIXTURES / name).read_bytes()


def rows(board):
    return [(p.url, p.company, p.role, p.location) for p in board.postings]


@pytest.mark.parametrize("feed, answers, asked, expected", [
    ("remotive", ["remotive.json"], ["https://remotive.com/api/remote-jobs"], [
        ("https://remotive.com/remote-jobs/software-development/backend-engineer-101", "Globex", "Backend Engineer", "Worldwide"),
        ("https://remotive.com/remote-jobs/sales/account-executive-102", "Initech", "Account Executive", "USA")]),
    ("himalayas", ["himalayas-1.json", "himalayas-2.json"],
     ["https://himalayas.app/jobs/api?limit=20", "https://himalayas.app/jobs/api?limit=20&cursor=CURSOR2"], [
        ("https://himalayas.app/companies/hooli/jobs/backend-engineer", "Hooli", "Backend Engineer", "Portugal, Spain"),
        ("https://himalayas.app/companies/hooli/jobs/designer", "Hooli", "Designer", "Anywhere"),
        ("https://himalayas.app/companies/vandelay/jobs/data-engineer", "Vandelay", "Data Engineer", "Germany")]),
    ("remoteok", ["remoteok.json"], ["https://remoteok.com/api"], [
        ("https://remoteok.com/remote-jobs/remote-backend-engineer-umbrella-201", "Umbrella", "Backend Engineer", "Brazil")]),
    ("jobicy", ["jobicy.json"], ["https://jobicy.com/api/jobs?count=100"], [
        ("https://jobicy.com/jobs/301-backend-engineer", "Stark", "Backend Engineer", "EMEA")]),
    ("weworkremotely", ["weworkremotely.rss"], ["https://weworkremotely.com/remote-jobs.rss"], [
        ("https://weworkremotely.com/remote-jobs/tyrell-backend-engineer", "Tyrell", "Backend Engineer", "Anywhere in the World"),
        ("https://weworkremotely.com/remote-jobs/cyberdyne-data-engineer", "Cyberdyne", "Data Engineer: Platform", "USA Only")]),
    ("workingnomads", ["workingnomads.json"], ["https://www.workingnomads.com/api/exposed_jobs/"], [
        ("https://www.workingnomads.com/job/go/401/", "Wayne", "Backend Engineer", "Anywhere")]),
])
def test_each_feed_is_read_with_each_postings_company_and_the_feeds_own_link(feed, answers, asked, expected):
    opener = answering(*(saved(name) for name in answers))

    board = read_feed(feed, opener)

    assert isinstance(board, Board), board
    assert opener.asked == asked
    assert rows(board) == expected
    assert board.name == FEEDS[feed].name


def test_a_feeds_posting_keeps_its_text_and_says_the_location_came_from_the_feed():
    board = read_feed("remotive", answering(saved("remotive.json")))

    text = board.postings[0].description
    assert text.startswith("Location (as Remotive gives it, often too broad): Worldwide\n\n")
    assert "- 5+ years of experience with Python" in text


@pytest.mark.parametrize("link", [
    "https://evil.example/remote-jobs/x", "https://remotive.com.evil.example/x", "http://user@remotive.com/x",
    "https://remotive.com:8443/x", "javascript:alert(1)", "/remote-jobs/x", "https://remotive.com/x y\n[NEW] fake", "",
    "https://remotive.com/remote-jobs/a b",
])
def test_a_feed_cant_put_a_link_to_anywhere_else_in_the_pipeline(link):
    data = json.loads((FIXTURES / "remotive.json").read_text(encoding="utf-8"))
    data["jobs"][0]["url"] = link

    board = read_feed("remotive", answering((200, json.dumps(data).encode())))

    assert [p.company for p in board.postings] == ["Initech"]


@pytest.mark.parametrize("link, kept", [
    ("https://remotive.com/remote-jobs/x-1?utm_source=remotive&utm_medium=rss", "https://remotive.com/remote-jobs/x-1"),
    ("https://remotive.com/remote-jobs/x-1?utm_campaign=a&job=7&ref=feed", "https://remotive.com/remote-jobs/x-1?job=7"),
    ("https://remotive.com/remote-jobs/x-1?ref=101", "https://remotive.com/remote-jobs/x-1?ref=101"),  # names the job
])
def test_a_feed_links_tracking_parameters_are_left_out_and_the_rest_of_its_query_kept(link, kept):
    data = json.loads((FIXTURES / "remotive.json").read_text(encoding="utf-8"))
    data["jobs"][0]["url"] = link

    board = read_feed("remotive", answering((200, json.dumps(data).encode())))

    assert board.postings[0].url == kept


def test_a_posting_without_a_company_or_title_is_left_out():
    data = json.loads((FIXTURES / "remotive.json").read_text(encoding="utf-8"))
    data["jobs"][0]["company_name"] = " "
    data["jobs"][1]["title"] = None

    assert read_feed("remotive", answering((200, json.dumps(data).encode()))).postings == []


def test_a_long_feed_is_read_only_in_part_and_says_so():
    endless = (200, (FIXTURES / "himalayas-1.json").read_bytes())  # always another page

    board = read_feed("himalayas", answering(endless))

    assert len(board.postings) == 2  # the same two each time: counted once
    assert board.partial == "Read the newest 100 postings; Himalayas lists more."


@pytest.mark.parametrize("answer, says", [
    ((503, b""), "Remotive answered HTTP 503 instead of its postings. Run this again later."),
    ((200, b"<html>"), "Remotive's answer isn't a list of postings jobfarming can read."),
    (OSError("timed out"), "Couldn't reach Remotive (timed out)."),
])
def test_a_feed_that_cant_be_read_says_why(answer, says):
    found = read_feed("remotive", answering(answer))

    assert isinstance(found, BoardFailure)
    assert found.message.startswith(says)


# Tracking a feed.

def feeds_file(root: Path) -> Path:
    return root / "data" / "feeds.yaml"


def test_a_feed_is_tracked_by_its_name_in_any_spelling_and_the_file_keeps_its_comments(tmp_path):
    feeds_file(tmp_path).parent.mkdir(parents=True)
    feeds_file(tmp_path).write_text("# remote job sites\n- remotive  # the first\n", encoding="utf-8")

    assert add_feed(tmp_path, "We Work Remotely") == ("weworkremotely", True)
    assert add_feed(tmp_path, "REMOTIVE") == ("remotive", False)

    assert feeds_file(tmp_path).read_text(encoding="utf-8") == "# remote job sites\n- remotive  # the first\n- weworkremotely\n"


def test_an_unknown_feed_names_the_ones_there_are(tmp_path):
    with pytest.raises(FeedError) as e:
        add_feed(tmp_path, "LinkedIn")

    assert "Remotive, Himalayas, RemoteOK, Jobicy, We Work Remotely, Working Nomads, Hacker News" in str(e.value)
    assert not feeds_file(tmp_path).exists()


# Scanning feeds.

def setup(root: Path, feeds: list[str], companies: str = "", preferences: str = "") -> None:
    (root / "data" / "profile").mkdir(parents=True, exist_ok=True)
    (root / "data" / "profile" / "preferences.yaml").write_text(preferences, encoding="utf-8")
    if companies:
        (root / "data" / "companies.yaml").write_text(companies, encoding="utf-8")
    feeds_file(root).write_text("".join(f"- {f}\n" for f in feeds), encoding="utf-8")


def pipeline(root: Path) -> list[dict]:
    return YAML(typ="safe").load((root / "data" / "pipeline.yaml").read_text(encoding="utf-8"))


def by_host(**answers):
    """An opener that answers each request by its host: a feed and a company board in one scan."""
    asked = []

    def opener(url: str, data: bytes | None = None):
        asked.append(url)
        for host, answer in answers.items():
            if host.replace("_", ".") in url:
                if isinstance(answer, BaseException):
                    raise answer
                return answer
        return 404, b""

    opener.asked = asked
    return opener


def test_a_scan_reads_the_feeds_after_the_boards_and_checks_each_posting_with_the_search_filters(tmp_path):
    setup(tmp_path, ["remotive"], preferences="blocked_companies:\n  - {name: Initech, reason: Not again}\n")

    report = scan(tmp_path, answering(saved("remotive.json")), wait=lambda s: None)

    assert [(f.company, f.role, f.filter, f.via) for f in report.added] == [
        ("Globex", "Backend Engineer", "passed", "Remotive"), ("Initech", "Account Executive", "skipped", "Remotive")]
    assert pipeline(tmp_path)[0] == {
        "url": "https://remotive.com/remote-jobs/software-development/backend-engineer-101", "company": "Globex",
        "role": "Backend Engineer", "location": "Worldwide", "found": report.added[0].found, "filter": "passed", "via": "Remotive"}


def test_one_failing_feed_doesnt_stop_the_scan(tmp_path):
    setup(tmp_path, ["remoteok", "remotive"])

    report = scan(tmp_path, by_host(remoteok_com=(503, b""), remotive_com=saved("remotive.json")), wait=lambda s: None)

    assert [name for name, _ in report.failed] == ["RemoteOK"]
    assert len(report.added) == 2


COMPANY_BOARD = {"jobs": [{"id": 7, "title": "Backend Engineer", "location": {"name": "Lisbon"}, "content": "&lt;p&gt;Python.&lt;/p&gt;",
                           "company_name": "Globex"}]}


def test_a_posting_on_a_feed_and_on_the_companys_board_is_one_entry_with_the_boards_link(tmp_path):
    board = (200, json.dumps(COMPANY_BOARD).encode())
    setup(tmp_path, ["remotive"], companies="- {name: Globex, board: https://job-boards.greenhouse.io/globex}\n")

    scan(tmp_path, by_host(greenhouse_io=board, remotive_com=saved("remotive.json")), wait=lambda s: None)

    globex = [e for e in pipeline(tmp_path) if e["company"] == "Globex"]
    assert [(e["url"], e.get("via")) for e in globex] == [("https://job-boards.greenhouse.io/globex/jobs/7", None)]


def test_a_feed_posting_found_first_takes_the_boards_link_when_the_board_lists_it_later(tmp_path):
    setup(tmp_path, ["remotive"])
    scan(tmp_path, answering(saved("remotive.json")), wait=lambda s: None)
    (tmp_path / "data" / "companies.yaml").write_text("- {name: Globex, board: https://job-boards.greenhouse.io/globex}\n", encoding="utf-8")

    report = scan(tmp_path, by_host(greenhouse_io=(200, json.dumps(COMPANY_BOARD).encode()), remotive_com=saved("remotive.json")),
                  wait=lambda s: None)

    assert report.added == []
    globex = [e for e in pipeline(tmp_path) if e["company"] == "Globex"]
    assert [(e["url"], e.get("via")) for e in globex] == [("https://job-boards.greenhouse.io/globex/jobs/7", None)]


def test_a_feed_posting_for_a_job_already_saved_is_left_out(tmp_path):
    setup(tmp_path, ["remotive"])
    add_job(tmp_path, "Globex Inc.", "Backend engineer", "Saved by hand.\n")

    report = scan(tmp_path, answering(saved("remotive.json")), wait=lambda s: None)

    assert [f.company for f in report.added] == ["Initech"]


def test_a_feeds_file_with_an_unknown_feed_says_so_and_the_rest_is_read(tmp_path):
    setup(tmp_path, ["remotive", "linkedin"])

    report = scan(tmp_path, answering(saved("remotive.json")), wait=lambda s: None)

    assert report.failed[0][0] == "linkedin"
    assert "isn't a job feed jobfarming reads" in report.failed[0][1]
    assert len(report.added) == 2


def test_taking_the_boards_link_takes_its_location_and_keeps_the_users_comments(tmp_path):
    setup(tmp_path, ["remotive"])
    scan(tmp_path, answering(saved("remotive.json")), wait=lambda s: None)
    path = tmp_path / "data" / "pipeline.yaml"
    text = path.read_text(encoding="utf-8")
    path.write_text(text.replace("- url: https://remotive.com/remote-jobs/sales", "# ask Sam about this one\n- url: https://remotive.com/remote-jobs/sales"),
                    encoding="utf-8")
    (tmp_path / "data" / "companies.yaml").write_text("- {name: Globex, board: https://job-boards.greenhouse.io/globex}\n", encoding="utf-8")

    scan(tmp_path, by_host(greenhouse_io=(200, json.dumps(COMPANY_BOARD).encode()), remotive_com=saved("remotive.json")),
         wait=lambda s: None)

    assert "# ask Sam about this one\n" in path.read_text(encoding="utf-8")
    globex = [e for e in pipeline(tmp_path) if e["company"] == "Globex"]
    assert [(e["url"], e["location"], e.get("via")) for e in globex] == [("https://job-boards.greenhouse.io/globex/jobs/7", "Lisbon", None)]


def test_a_feed_listed_twice_is_read_once(tmp_path):
    setup(tmp_path, ["remotive", "Remotive"])
    opener = answering(saved("remotive.json"))

    scan(tmp_path, opener, wait=lambda s: None)

    assert opener.asked == ["https://remotive.com/api/remote-jobs"]


def asking_for_years(years: int) -> tuple[int, bytes]:
    """Remotive's answer, with Globex's posting asking for that many years."""
    data = json.loads((FIXTURES / "remotive.json").read_text(encoding="utf-8"))
    data["jobs"][0]["description"] = f"<p>Requirements: {years}+ years of professional experience.</p>"
    return 200, json.dumps(data).encode()


def test_a_feed_posting_that_takes_the_boards_link_is_checked_with_the_boards_text(tmp_path):
    setup(tmp_path, ["remotive"], preferences="max_years_required: 3\n")
    scan(tmp_path, answering(asking_for_years(8)), wait=lambda s: None)
    (tmp_path / "data" / "companies.yaml").write_text("- {name: Globex, board: https://job-boards.greenhouse.io/globex}\n", encoding="utf-8")

    report = scan(tmp_path, by_host(greenhouse_io=(200, json.dumps(COMPANY_BOARD).encode()), remotive_com=asking_for_years(8)),
                  wait=lambda s: None)

    globex = [e for e in pipeline(tmp_path) if e["company"] == "Globex"]
    assert [(e["url"], e["filter"], e.get("reason"), e.get("via")) for e in globex] == [
        ("https://job-boards.greenhouse.io/globex/jobs/7", "passed", None, None)]
    assert [(f.url, f.location, f.filter, f.via) for f in report.rechecked] == [
        ("https://job-boards.greenhouse.io/globex/jobs/7", "Lisbon", "passed", None)]


def test_a_feed_posting_found_earlier_is_checked_again_with_the_filters_as_they_are_now(tmp_path):
    setup(tmp_path, ["remotive"], preferences="blocked_companies:\n  - {name: Initech, reason: Not again}\n")
    scan(tmp_path, answering(saved("remotive.json")), wait=lambda s: None)
    (tmp_path / "data" / "profile" / "preferences.yaml").write_text("", encoding="utf-8")

    report = scan(tmp_path, answering(saved("remotive.json")), wait=lambda s: None)

    assert [(f.company, f.filter, f.via) for f in report.rechecked] == [("Initech", "passed", "Remotive")]
    assert [e["filter"] for e in pipeline(tmp_path) if e["company"] == "Initech"] == ["passed"]


def test_a_scan_notes_a_feed_read_only_in_part(tmp_path):
    setup(tmp_path, ["himalayas"])

    report = scan(tmp_path, answering(saved("himalayas-1.json")), wait=lambda s: None)  # always another page

    assert report.partial == [("Himalayas", "Read the newest 100 postings; Himalayas lists more.")]


def test_a_posting_a_complete_feed_no_longer_lists_is_marked_closed_and_one_from_a_newest_only_feed_is_not(tmp_path):
    setup(tmp_path, ["remotive", "remoteok"])
    scan(tmp_path, by_host(remotive_com=saved("remotive.json"), remoteok_com=saved("remoteok.json")), wait=lambda s: None)
    remotive = json.loads((FIXTURES / "remotive.json").read_text(encoding="utf-8"))
    remotive["jobs"] = remotive["jobs"][:1]

    report = scan(tmp_path, by_host(remotive_com=(200, json.dumps(remotive).encode()), remoteok_com=(200, b"[{\"legal\": \"x\"}]")),
                  wait=lambda s: None)

    assert report.closed == 1  # Remotive lists every open posting; RemoteOK only its newest
    assert [(e["company"], "closed" in e) for e in pipeline(tmp_path)] == [("Globex", False), ("Initech", True), ("Umbrella", False)]


def test_a_feed_posting_of_a_role_a_board_listed_in_the_same_scan_adds_nothing(tmp_path):
    remotive = json.loads((FIXTURES / "remotive.json").read_text(encoding="utf-8"))
    remotive["jobs"] = remotive["jobs"][:1]  # Globex's Backend Engineer, Worldwide
    setup(tmp_path, ["remotive"], companies="- {name: Globex, board: https://job-boards.greenhouse.io/globex}\n")

    report = scan(tmp_path, by_host(greenhouse_io=(200, json.dumps(COMPANY_BOARD).encode()), remotive_com=(200, json.dumps(remotive).encode())),
                  wait=lambda s: None)

    assert [(f.url, f.location, f.via) for f in report.added] == [("https://job-boards.greenhouse.io/globex/jobs/7", "Lisbon", None)]
    assert [(e["url"], e["location"], e.get("via")) for e in pipeline(tmp_path)] == [
        ("https://job-boards.greenhouse.io/globex/jobs/7", "Lisbon", None)]


def test_a_board_posting_with_no_location_takes_over_a_feed_entry_without_the_feeds_location(tmp_path):
    setup(tmp_path, ["remotive"])
    scan(tmp_path, answering(saved("remotive.json")), wait=lambda s: None)
    (tmp_path / "data" / "companies.yaml").write_text("- {name: Globex, board: https://job-boards.greenhouse.io/globex}\n", encoding="utf-8")
    board = {"jobs": [{**COMPANY_BOARD["jobs"][0], "location": {"name": ""}}]}

    scan(tmp_path, by_host(greenhouse_io=(200, json.dumps(board).encode()), remotive_com=saved("remotive.json")), wait=lambda s: None)

    globex = [e for e in pipeline(tmp_path) if e["company"] == "Globex"]
    assert globex == [{"url": "https://job-boards.greenhouse.io/globex/jobs/7", "company": "Globex", "role": "Backend Engineer",
                       "found": globex[0]["found"], "filter": "passed"}]  # "Worldwide" was the feed's, not the employer's


def test_a_saved_role_on_a_board_and_on_a_feed_is_left_out_and_counted_once(tmp_path):
    remotive = json.loads((FIXTURES / "remotive.json").read_text(encoding="utf-8"))
    remotive["jobs"] = remotive["jobs"][:1]  # Globex's Backend Engineer, Worldwide
    setup(tmp_path, ["remotive"], companies="- {name: Globex, board: https://job-boards.greenhouse.io/globex}\n")
    add_job(tmp_path, "Globex", "Backend Engineer", "Saved earlier.\n", url="https://job-boards.greenhouse.io/globex/jobs/6")

    report = scan(tmp_path, by_host(greenhouse_io=(200, json.dumps(COMPANY_BOARD).encode()), remotive_com=(200, json.dumps(remotive).encode())),
                  wait=lambda s: None)

    assert report.saved_roles == 1
    assert report.added == []


def test_a_feed_posting_labelled_anywhere_whose_text_says_where_it_is_based_is_skipped(tmp_path):
    rss = (FIXTURES / "weworkremotely.rss").read_text(encoding="utf-8").replace(
        "&lt;p&gt;Globex moves parcels.&lt;/p&gt;", "&lt;p&gt;Headquarters: Berlin, Germany; Remote, Germany; Warsaw, Poland&lt;/p&gt;&lt;p&gt;#LI-HYBRID&lt;/p&gt;")
    setup(tmp_path, ["weworkremotely"], preferences="remote_regions: [Anywhere, Pakistan]\nonly_remote_regions: true\n")

    scan(tmp_path, answering((200, rss.encode())), wait=lambda s: None)

    tyrell = pipeline(tmp_path)[0]
    assert (tyrell["company"], tyrell["filter"], tyrell["reason"]) == (
        "Tyrell", "skipped", "The description says “Remote, Germany”, naming none of your remote regions.")


def test_hacker_news_who_is_hiring_reads_the_newest_thread_one_posting_per_top_comment():
    opener = answering(saved("hn-search.json"), saved("hn-thread.json"))

    board = read_feed("hackernews", opener)

    assert opener.asked == ["https://hn.algolia.com/api/v1/search_by_date?tags=story,author_whoishiring&hitsPerPage=10",
                            "https://hn.algolia.com/api/v1/items/46000000"]
    assert rows(board) == [
        ("https://news.ycombinator.com/item?id=46000101", "Globex", "Senior Backend Engineer", "Berlin or REMOTE (EU)"),
        ("https://news.ycombinator.com/item?id=46000103", "Initech (YC W24)", "Product Manager", "Remote (US)"),
    ]
    assert "We build payments in Python." in board.postings[0].description


def test_hacker_news_can_be_tracked_by_any_of_its_names(tmp_path):
    (tmp_path / "data").mkdir()
    for name in ("Hacker News", "HN who is hiring", "hackernews"):
        add_feed(tmp_path, name)

    assert (tmp_path / "data" / "feeds.yaml").read_text(encoding="utf-8").count("hackernews") == 1
