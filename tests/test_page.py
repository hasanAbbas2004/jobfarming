"""A posting on a site jobfarming has no reader for, read from its own page: `jobfarming add-job --url` and `add-jobs`, with the
page served here instead of the web."""

import json

import pytest
from test_cli import repo

from jobfarming.jobs import load_job
from jobfarming.search import page
from jobfarming.tools import main

LINK = "https://careers.globex.com/job/42"
TEXT = "<p>Own the roadmap of our billing product &amp; its reporting.</p><ul><li>3+ years of product work</li><li>SQL</li></ul>" + "<p>We pay suppliers on time.</p>" * 12


def serve(monkeypatch, *answers, **pages):
    """These pages, by link: each its HTML, or (status, HTML, where it redirects)."""
    pages = {LINK: answers[0]} if answers else pages["at"]
    monkeypatch.setattr(page, "_get", lambda url: (200, pages[url].encode(), None) if isinstance(pages.get(url), str) else pages.get(url, (404, b"", None)))


def script(**fields):
    posting = {"@context": "https://schema.org", "@type": "JobPosting", "title": "Product Manager", "description": TEXT,
               "hiringOrganization": {"@type": "Organization", "name": "Globex"},
               "jobLocation": {"@type": "Place", "address": {"addressLocality": "Leeds", "addressCountry": "GB"}}} | fields
    return f'<html><body>Menu<script type="application/ld+json">{json.dumps(posting)}</script></body></html>'


def saved(root):
    folder = next(f for f in (root / "data" / "jobs").iterdir() if f.is_dir())
    return load_job(folder), (folder / "description.txt").read_text(encoding="utf-8")


@pytest.fixture
def root(tmp_path, monkeypatch):
    return repo(tmp_path, monkeypatch)


def test_a_posting_its_page_describes_for_search_engines_is_saved_word_for_word(root, monkeypatch, capsys):
    serve(monkeypatch, script(validThrough="2099-01-31T00:00", qualifications="A degree in anything"))
    assert main(["add-job", "--url", LINK]) == 0
    state, text = saved(root)
    assert (state["company"], state["role"], state["url"]) == ("Globex", "Product Manager", LINK)
    assert "open" not in state  # a page can stay up after its job is filled
    assert text.startswith("Location: Leeds, GB\nClosing date: 2099-01-31\n\nOwn the roadmap of our billing product & its reporting.\n")
    assert "- 3+ years of product work\n- SQL" in text and "Requirements\nA degree in anything" in text and "Menu" not in text


def test_a_posting_marked_on_its_pages_own_text_is_saved(root, monkeypatch):
    serve(monkeypatch, f'''<div itemscope itemtype="http://schema.org/JobPosting"><span itemprop="jobLocation" itemscope><meta itemprop="addressLocality"
        content="Leeds"><meta itemprop="addressCountry" content="GB"></span><meta itemprop="hiringOrganization" content="Globex">
        <h1 itemprop="title">Product <b>Manager</b></h1><div><span itemprop="description"><div>{TEXT}<br></div></span> Similar jobs</div></div>''')
    assert main(["add-job", "--url", LINK]) == 0
    state, text = saved(root)
    assert (state["company"], state["role"]) == ("Globex", "Product Manager")
    assert text.startswith("Location: Leeds, GB\n\nOwn the roadmap") and "- SQL" in text and "Similar jobs" not in text


@pytest.mark.parametrize(("fields", "place"), [
    ({"jobLocationType": "TELECOMMUTE", "applicantLocationRequirements": [{"@type": "Country", "name": "Germany"}]}, "Remote, Germany"),
    ({"jobLocationType": "TELECOMMUTE"}, "Remote; office: Leeds, GB"),
    ({"jobLocation": [{"address": {"addressLocality": "Leeds"}}, {"address": "Berlin"}]}, "Leeds; Berlin")])
def test_where_a_page_says_its_job_can_be_done_from(root, monkeypatch, fields, place):
    serve(monkeypatch, script(**fields))
    assert main(["add-job", "--url", LINK]) == 0
    assert saved(root)[1].startswith(f"Location: {place}\n")


def test_a_description_escaped_twice_is_read_as_the_text_it_is(root, monkeypatch):
    serve(monkeypatch, script(description=TEXT.replace("&amp;", "and").replace("<", "&lt;").replace(">", "&gt;")))
    assert main(["add-job", "--url", LINK]) == 0
    assert "- SQL" in saved(root)[1] and "<" not in saved(root)[1]


def test_a_page_that_marks_no_posting_leaves_its_text_to_take_the_description_from(root, monkeypatch, capsys):
    serve(monkeypatch, f"<html><head><title>x</title></head><body><h1>Product Manager</h1>{TEXT}</body></html>")
    assert main(["add-job", "--url", LINK]) == 1
    out = capsys.readouterr().out
    kept = root / "data" / "jobs" / "_page.txt"
    assert out.startswith("[FALLBACK]") and str(kept) in out and "word for word" in out
    assert "- 3+ years of product work" in kept.read_text(encoding="utf-8")


@pytest.mark.parametrize("shown", ["<html><body><div id=app></div></body></html>",  # drawn by scripts
                                   script(description="Join us!"),  # a summary, on a page with no more
                                   (403, b"", None)])
def test_a_page_with_no_posting_to_read_saves_nothing(root, monkeypatch, capsys, shown):
    serve(monkeypatch, shown)
    assert main(["add-job", "--url", LINK]) == 1
    assert "[FALLBACK]" in capsys.readouterr().out
    assert not [f for f in (root / "data" / "jobs").iterdir() if f.is_dir()]


def test_a_page_listing_several_postings_is_never_read_as_one(root, monkeypatch, capsys):
    serve(monkeypatch, script() + script(title="Accountant", description=TEXT + "Other"))
    assert main(["add-job", "--url", LINK]) == 1
    assert "[FALLBACK]" in capsys.readouterr().out


def test_a_moved_page_is_followed_but_never_into_this_computers_network(root, monkeypatch, capsys):
    new = "https://jobs.globex.com/42"
    serve(monkeypatch, at={LINK: (301, b"", "https://jobs.globex.com/42"), new: script()})
    monkeypatch.setattr(page, "_public", lambda url: "127.0.0.1" not in url)
    assert main(["add-job", "--url", LINK]) == 0
    capsys.readouterr()
    serve(monkeypatch, at={"https://globex.com/43": (302, b"", "http://127.0.0.1/admin"), "http://127.0.0.1/admin": script(title="Admin")})
    assert main(["add-job", "--url", "https://globex.com/43"]) == 1
    assert "[FALLBACK]" in capsys.readouterr().out


def test_a_page_whose_site_forbids_tools_is_not_opened_even_by_a_redirect(root, monkeypatch, capsys):
    there = "https://ats.rippling.com/globex/jobs/1"
    serve(monkeypatch, at={LINK: (302, b"", there), there: script()})
    assert main(["add-job", "--url", LINK]) == 1


def test_several_picks_take_their_pages_and_links_with_an_ampersand(root, monkeypatch, capsys):
    links = ["https://career5.successfactors.eu/career?jobId=7&company=globex", "https://globex.com/plain"]
    serve(monkeypatch, at={links[0]: script(), links[1]: f"<body>{TEXT}</body>"})
    (root / "picks.json").write_text(json.dumps(links), encoding="utf-8")
    assert main(["add-jobs", "--file", "picks.json"]) == 0
    out = capsys.readouterr().out
    assert "[SAVED] Globex: Product Manager" in out and "_page-2.txt" in out
    assert saved(root)[0]["url"] == links[0]


def test_a_pasted_jobs_link_can_come_from_the_names_file(root):
    link = "https://career5.successfactors.eu/career?jobId=7&company=globex"
    (root / "names.json").write_text(json.dumps({"company": "Globex", "role": "PM", "link": link}), encoding="utf-8")
    (root / "job.txt").write_text("Own the roadmap.", encoding="utf-8")
    assert main(["add-job", "--description-file", "job.txt", "--names-file", "names.json"]) == 0
    assert saved(root)[0]["url"] == link


@pytest.mark.parametrize("url", ["http://127.0.0.1/x", "http://localhost/x", "http://169.254.169.254/latest", "http://10.0.0.8/", "https://8.8.8.8:8080/"])
def test_an_address_on_this_computers_network_is_not_public(url, monkeypatch):
    monkeypatch.undo()
    assert page.open_page(url) is None


@pytest.mark.parametrize("piece", ["<script type=application/ld+json>", "<div>", "<div itemprop=description>", "</b>", "<body", "<p itemprop=title></x>"])
def test_a_page_made_to_be_slow_is_not(root, monkeypatch, piece):
    import time
    serve(monkeypatch, "<div itemtype=https://schema.org/JobPosting>JobPosting" + "<i>" * 1000 + piece * (2_000_000 // len(piece)))
    started = time.monotonic()
    main(["add-job", "--url", LINK])
    assert time.monotonic() - started < 40


def test_a_short_workable_link_is_read_at_the_address_it_leads_to(root, monkeypatch):
    serve(monkeypatch, at={"https://apply.workable.com/j/5F2": (301, b"", "/globex/j/5F2")})
    asked = []
    monkeypatch.setattr("jobfarming.search.fetch._urlopen", lambda url, *a, **k: asked.append(url) or (200, json.dumps(
        {"state": "published", "title": "Product Manager", "description": TEXT}).encode()))
    (root / "names.json").write_text('{"company": "Globex"}', encoding="utf-8")
    assert main(["add-job", "--url", "https://apply.workable.com/j/5F2", "--names-file", "names.json"]) == 0
    assert asked == ["https://apply.workable.com/api/v2/accounts/globex/jobs/5F2"] and saved(root)[0]["role"] == "Product Manager"


def test_half_a_character_in_a_page_doesnt_stop_the_other_picks(root, monkeypatch, capsys):
    links = ["https://a.example/1", "https://a.example/2", "https://a.example/3"]
    serve(monkeypatch, at={links[0]: script(title="Engineer", description=TEXT + "cut \ud83d"), links[2]: script(),
                           links[1]: f'<body itemtype="https://schema.org/JobPosting"><![foo bar]><p itemprop=description>{TEXT}</p></body>'})
    (root / "picks.json").write_text(json.dumps(links), encoding="utf-8")
    assert main(["add-jobs", "--file", "picks.json"]) == 0
    out = capsys.readouterr().out
    assert out.count("[SAVED]") == 2 and "_page-2.txt" in out


def test_a_closing_date_that_has_passed_is_pointed_out(root, monkeypatch, capsys):
    serve(monkeypatch, script(validThrough="2020-01-01"))
    assert main(["add-job", "--url", LINK]) == 0
    assert "[NOTE] The page gives 2020-01-01 as its closing date, which has passed" in capsys.readouterr().out


def test_a_job_with_a_posting_for_each_place_names_them_all(root, monkeypatch):
    serve(monkeypatch, "İİİ" + script(jobLocation={"address": "US"}) + script(jobLocation={"address": "Portugal"}))
    assert main(["add-job", "--url", LINK]) == 0
    assert saved(root)[1].startswith("Location: US; Portugal\n")


def test_a_pick_whose_link_now_leads_to_another_job_is_not_saved(root, monkeypatch, capsys):
    (root / "data" / "pipeline.yaml").write_text(f"- url: {LINK}\n  company: Globex\n  role: Product Manager\n  found: 2026-12-01\n  filter: passed\n", encoding="utf-8")
    serve(monkeypatch, at={LINK: (302, b"", "/other"), "https://careers.globex.com/other": script(title="Forklift Driver")})
    (root / "picks.json").write_text(json.dumps([LINK]), encoding="utf-8")
    main(["add-jobs", "--file", "picks.json"])
    out = capsys.readouterr().out
    assert "another job, “Forklift Driver” (https://careers.globex.com/other)" in out and "[SAVED]" not in out


def test_a_link_that_leads_to_the_sites_front_page_leaves_no_text_to_mistake_for_the_job(root, monkeypatch, capsys):
    serve(monkeypatch, at={LINK: (302, b"", "/"), "https://careers.globex.com/": f"<body>{TEXT}</body>"})
    assert main(["add-job", "--url", LINK]) == 1
    assert "_page.txt" not in capsys.readouterr().out


def test_a_page_text_that_cant_be_saved_says_why(root, monkeypatch, capsys):
    (root / "data" / "jobs" / "_page.txt").mkdir(parents=True)
    serve(monkeypatch, f"<body>{TEXT}</body>")
    assert main(["add-job", "--url", LINK]) == 1
    assert "Can't write" in capsys.readouterr().out


@pytest.mark.parametrize("at", ["64:ff9b::7f00:1", "2002:7f00:1::", "::127.0.0.1", "fec0::1", "::ffff:10.0.0.1"])
def test_a_host_whose_ipv6_address_holds_a_private_one_is_not_opened(at, monkeypatch):
    monkeypatch.undo()
    monkeypatch.setattr(page.socket, "getaddrinfo", lambda *a, **k: [(0, 0, 0, "", (at, 443, 0, 0))])
    monkeypatch.setattr(page, "_get", lambda url: pytest.fail("opened"))
    assert page.open_page(LINK) is None


@pytest.mark.parametrize("link, says", [
    ("not a link", "[FALLBACK] This isn't a web address, like https://careers.globex.com/job/42. Check the link, or paste the posting's text.\n"),
    ("https://careers.globex.example/job/42", "[FALLBACK] The page at this link couldn't be opened: the link may be mistyped, the job gone, or the site down or "
                                              "refusing tools. Check the link; if it is right, read the web page instead.\n"),
])
def test_a_link_that_leads_nowhere_says_so_instead_of_naming_the_systems_read(root, monkeypatch, capsys, link, says):
    serve(monkeypatch, at={})
    capsys.readouterr()
    assert main(["add-job", "--url", link]) == 1
    assert capsys.readouterr().out == says
