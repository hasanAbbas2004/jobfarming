"""Printing a rendered document to PDF, with the real Chromium that `jobfarming setup` downloads."""

import io
import re

import pytest
from pypdf import PdfReader

from jobfarming.health import health_check
from jobfarming.pdf import PdfError, print_pdf
from jobfarming.profile import Contact
from jobfarming.render import render_cover_letter, render_cv
from jobfarming.setup import run_setup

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


def test_without_chromium_printing_and_the_health_check_say_how_to_get_it(tmp_path, monkeypatch):
    monkeypatch.setenv("PLAYWRIGHT_BROWSERS_PATH", str(tmp_path / "none"))
    run_setup(tmp_path)

    with pytest.raises(PdfError, match="uv run jobfarming setup"):
        print_pdf("<p>Hello</p>")
    [failed] = [c for c in health_check(tmp_path) if not c.ok]
    assert failed.name == "Chromium (prints PDFs)"
    assert "uv run jobfarming setup" in failed.fix
