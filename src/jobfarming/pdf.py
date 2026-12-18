"""PDF printing: the rendered HTML page, printed by the headless Chromium that setup downloads."""

import subprocess
import sys
from collections.abc import Iterator
from contextlib import contextmanager


class PdfError(Exception):
    """A PDF that can't be made. The message says what to do about it."""


def install_chromium() -> bool:
    """Download the headless Chromium this version of Playwright needs, showing its progress; quick if it is there."""
    command = [sys.executable, "-m", "playwright", "install", "--only-shell", "chromium"]
    return subprocess.run(command, check=False).returncode == 0


def print_pdf(html: str) -> bytes:
    """The page as a PDF, on the paper its CSS asks for. The page can run no script and load nothing from the network."""
    from playwright.sync_api import Error

    with _chromium() as browser:
        try:
            page = browser.new_context(offline=True, java_script_enabled=False).new_page()
            page.set_content(html)
            return page.pdf(prefer_css_page_size=True, print_background=True, tagged=True)
        except Error as e:
            raise PdfError(f"Chromium could not print the page ({_first_line(e)}). Run this again.") from e


def chromium_problem() -> str | None:
    """Why PDFs can't be printed here, with the fix, or None if Chromium starts."""
    try:
        with _chromium():
            return None
    except PdfError as e:
        return str(e)


@contextmanager
def _chromium() -> Iterator:
    from playwright.sync_api import Error, sync_playwright

    with sync_playwright() as playwright:
        try:
            browser = playwright.chromium.launch()
        except Error as e:
            raise PdfError(_launch_fix(e)) from e
        try:
            yield browser
        finally:
            browser.close()


def _launch_fix(error) -> str:
    if "Executable doesn't exist" in error.message:
        return "Chromium, which prints PDFs, isn't installed. Run `uv run jobfarming setup` to download it."
    if "missing dependencies" in error.message or "shared libraries" in error.message:
        return "Chromium, which prints PDFs, needs system libraries. Run `uv run playwright install-deps chromium` (it asks for your password)."
    return f"Chromium, which prints PDFs, didn't start ({_first_line(error)}). Run `uv run jobfarming setup` to download it again."


def _first_line(error) -> str:
    return error.message.strip().splitlines()[0] if error.message.strip() else "no reason given"
