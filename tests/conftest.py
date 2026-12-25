import pytest


@pytest.fixture(autouse=True)
def no_browser(request, monkeypatch):
    """Chromium is a system boundary: only tests marked `chromium` start it (tests/test_pdf.py). No test downloads it."""
    if "chromium" not in request.keywords:
        monkeypatch.setattr("jobfarming.pdf.install_chromium", lambda: True)
        monkeypatch.setattr("jobfarming.pdf.chromium_problem", lambda: None)
        monkeypatch.setattr("jobfarming.pdf.print_pdf", lambda html: b"%PDF-" + html.encode("utf-8"))


@pytest.fixture(autouse=True)
def no_real_home(tmp_path_factory, monkeypatch):
    """No test reads or writes the user's own jobfarming folder: a test that doesn't set its own home gets an empty one."""
    monkeypatch.setenv("JOBFARMING_HOME", str(tmp_path_factory.mktemp("home")))
