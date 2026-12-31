"""PDF printing: the rendered HTML page, printed by the headless Chromium that setup downloads."""

import logging
import re
import subprocess
import sys
from collections.abc import Iterator
from contextlib import contextmanager

SETUP = "Run `jobfarming setup`"


class PdfError(Exception):
    """A PDF that can't be made. The message says what to do about it."""


def install_chromium() -> bool:
    """Download the headless Chromium this version of Playwright needs, showing its progress; quick if it is there."""
    command = [sys.executable, "-m", "playwright", "install", "--only-shell", "chromium"]
    if subprocess.run(command, check=False).returncode != 0:
        return False
    # Playwright downloads nothing while its folder looks complete, even if the program in it is gone or damaged.
    if SETUP in (chromium_problem() or ""):
        return subprocess.run([*command, "--force"], check=False).returncode == 0
    return True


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


def page_count(printed: bytes) -> int:
    """How many pages a PDF that print_pdf made has: Chromium writes each page's entry as plain text."""
    return len(re.findall(rb"/Type\s*/Page\b", printed))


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

    try:
        playwright = sync_playwright().start()
    except Exception as e:  # Playwright raises a plain Exception when its own program stops at once
        logging.getLogger("asyncio").setLevel(logging.CRITICAL)  # or the same error is printed again, as a traceback
        raise PdfError(
            f"Playwright, which runs Chromium to print PDFs, didn't start ({_first_line(e)}). "
            "Run `uv sync --reinstall-package playwright`; if it still fails, check that your antivirus isn't blocking it."
        ) from e
    try:
        try:
            browser = playwright.chromium.launch()
        except Error as e:
            raise PdfError(_launch_fix(e)) from e
        try:
            yield browser
        finally:
            browser.close()
    finally:
        playwright.stop()


def _launch_fix(error) -> str:
    if "Executable doesn't exist" in error.message:
        return f"Chromium, which prints PDFs, isn't installed. {SETUP} to download it."
    if "missing dependencies" in error.message or "shared libraries" in error.message:
        return "Chromium, which prints PDFs, needs system libraries. Run `uv run playwright install-deps chromium` (it asks for your password)."
    return f"Chromium, which prints PDFs, didn't start ({_first_line(error)}). {SETUP} to download it again."


def _first_line(error) -> str:
    return next(iter(str(error).strip().splitlines()), "no reason given")
