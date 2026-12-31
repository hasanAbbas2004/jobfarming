"""Printing a rendered document to PDF, with the real Chromium that `jobfarming setup` downloads."""

import io
import os
import re
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from pypdf import PdfReader

from jobfarming.documents.render import render_cover_letter, render_cv
from jobfarming.pdf import PdfError, install_chromium, page_count, print_pdf
from jobfarming.profile import Contact, Link
from jobfarming.setup import health_check, run_setup

pytestmark = pytest.mark.chromium
CONTACT = Contact(name="Maya Lin", email="maya@example.com")


def line(text):
    return {"text": text, "cites": []}


BULLET = "rebuilt the invoicing service and cut billing errors for every customer it served, in four regions and two time zones, every year."
ROLE = {"title": line("Engineer"), "dates": line("2021 – 2022"), "meta": line("Acme Corp"),
        "bullets": [line(f"Bullet {n}: {BULLET}") for n in range(12)]}


def pages(pdf: bytes) -> list[str]:
    return [" ".join(page.extract_text().split()) for page in PdfReader(io.BytesIO(pdf)).pages]


def test_a_cv_prints_to_one_a4_page_with_the_text_of_its_html():
    html = render_cv({"headline": line("Café engineer"), "sections": [{"heading": "Experience", "items": [ROLE]}]}, CONTACT)

    pdf = print_pdf(html)

    [page] = PdfReader(io.BytesIO(pdf)).pages
    assert (round(page.mediabox.width), round(page.mediabox.height)) == (595, 842)  # A4 in points
    [text] = pages(pdf)
    for words in ("Maya Lin", "Café engineer", "maya@example.com", "Engineer 2021 – 2022", "Acme Corp", "Bullet 11: rebuilt"):
        assert words in text


def test_words_are_spelled_letter_by_letter_so_a_cv_parser_can_find_them():
    words = "Certified in workflow efficiency and offline affiliate staffing"
    html = render_cv({"sections": [{"heading": "Summary", "items": [{"text": line(words)}]}]}, CONTACT)

    [text] = pages(print_pdf(html))

    assert words in text  # not the joined letters ﬁ, ﬂ, ﬃ


def test_a_cover_letter_prints_to_one_page():
    html = render_cover_letter({"paragraphs": [line("I write Python.")]}, CONTACT, company="Globex", role="Engineer")

    [text] = pages(print_pdf(html))

    assert "Dear Globex hiring team, I write Python. Sincerely, Maya Lin" in text


def test_a_long_cv_breaks_between_bullets_never_after_a_heading_or_inside_a_bullet():
    split = False
    for before in range(22, 31):  # moves the role down the first page and past its foot, whatever font the system has
        html = render_cv({"sections": [
            {"heading": "Summary", "items": [{"text": line(f"Filler {n}")} for n in range(before)]},
            {"heading": "Experience", "items": [ROLE]},
        ]}, CONTACT)

        first, second = pages(print_pdf(html))

        assert re.search(r"(Filler \d+|every year\.)$", first), (before, first[-60:])
        assert re.match(r"(EXPERIENCE|Filler \d+|Bullet \d+:)", second), (before, second[:60])
        split = split or second.startswith("Bullet")
    assert split  # a long role is not pushed whole to the next page, leaving the first half empty


def test_a_short_role_at_the_foot_of_a_page_splits_after_its_first_bullet_instead_of_moving_whole():
    short = {"title": line("Automation Engineer, Independent"), "meta": line("Remote"),
             "bullets": [line(f"Short {n}: {BULLET}") for n in range(3)]}
    split = False
    for before in range(22, 34):  # moves the role down the first page and past its foot, whatever font the system has
        html = render_cv({"sections": [
            {"heading": "Summary", "items": [{"text": line(f"Filler {n}")} for n in range(before)]},
            {"heading": "Experience", "items": [short]},
        ]}, CONTACT)

        found = pages(print_pdf(html))

        if len(found) == 2:
            first, second = found
            assert not re.search(r"(Independent|Remote)$", first), (before, first[-60:])  # the heading stays with a bullet
            assert not re.match(r"Short 0:", second), (before, second[:60])
            split = split or second.startswith("Short")
    assert split  # a short role is not pushed whole to the next page either


def test_without_chromium_printing_and_the_health_check_say_how_to_get_it(tmp_path, monkeypatch):
    monkeypatch.setenv("PLAYWRIGHT_BROWSERS_PATH", str(tmp_path / "none"))
    run_setup(tmp_path)

    with pytest.raises(PdfError, match="jobfarming setup"):
        print_pdf("<p>Hello</p>")
    [failed] = [c for c in health_check(tmp_path) if not c.ok]
    assert failed.name == "Chromium (prints PDFs)"
    assert "jobfarming setup" in failed.fix


def test_a_chromium_that_is_still_broken_after_the_download_is_downloaded_again_by_force(tmp_path, monkeypatch):
    """Playwright skips the download while its folder looks complete, even if the program in it is gone."""
    monkeypatch.setenv("PLAYWRIGHT_BROWSERS_PATH", str(tmp_path / "none"))
    commands = []
    monkeypatch.setattr("jobfarming.pdf.subprocess.run", lambda command, **_: commands.append(command[2:]) or subprocess.CompletedProcess(command, 0))

    install_chromium()

    install = ["playwright", "install", "--only-shell", "chromium"]
    assert commands == [install, [*install, "--force"]]


def test_playwright_that_cant_start_is_reported_with_a_fix(tmp_path):
    """In a process of its own: a Playwright that fails to start leaves its event loop behind."""
    code = "from jobfarming.pdf import chromium_problem; print(chromium_problem())"
    for program in (tmp_path / "none.exe", sys.executable):  # blocked, and started but broken
        done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60, check=False,
                              env={**os.environ, "PLAYWRIGHT_NODEJS_PATH": str(program)})

        assert done.returncode == 0, done.stderr
        assert "uv sync --reinstall-package playwright" in done.stdout
        assert "Traceback" not in done.stderr


@pytest.mark.chromium
def test_printing_runs_no_script_asks_for_nothing_and_tags_the_pdf():
    asked = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            asked.append(self.path)
            self.send_response(404)
            self.end_headers()

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        pdf = print_pdf(f'<p id="a">static</p><img src="http://127.0.0.1:{server.server_port}/x.png">'
                        '<script>document.getElementById("a").textContent = "scripted"</script>')
    finally:
        server.shutdown()
        server.server_close()

    reader = PdfReader(io.BytesIO(pdf))
    assert asked == []
    assert "static" in reader.pages[0].extract_text()
    assert reader.trailer["/Root"]["/MarkInfo"]["/Marked"]


def test_the_classic_cv_keeps_a_long_place_and_a_long_address_on_the_page():
    from playwright.sync_api import sync_playwright

    contact = CONTACT.model_copy(update={"links": [Link(label="LinkedIn", url="https://linkedin.com/in/" + "maya-lin-product-" * 9)]})
    role = {"title": {"text": "Lead, Acme", "cites": ["acme"]}, "dates": line("2021 – 2022"), "bullets": [line("Led.")],
            "meta": line("Karachi, Pakistan · Remote · AI consultancy building automation for agencies and startups across Europe and the Gulf region")}
    html = render_cv({"sections": [{"heading": "Experience", "items": [role]}]}, contact, template="classic", employers={"acme": "Acme"})

    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": 680, "height": 900})
        page.set_content(html)
        width = page.evaluate("document.documentElement.scrollWidth")
        browser.close()
    assert width == 680


@pytest.mark.parametrize("lines, count", [(3, 1), (70, 3)])
def test_a_printed_pdf_knows_how_many_pages_it_has(lines, count):
    printed = print_pdf(render_cv({"sections": [{"heading": "Summary", "items": [{"text": line(f"Filler {n}")} for n in range(lines)]}]}, CONTACT))

    assert page_count(printed) == len(pages(printed)) == count
