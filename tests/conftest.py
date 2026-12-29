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


@pytest.fixture(autouse=True)
def no_public_list(tmp_path_factory, monkeypatch):
    """The public job list is on the network: a test that needs it publishes a small one of its own."""
    monkeypatch.setattr("jobfarming.search.public_list.SOURCE", (tmp_path_factory.getbasetemp() / "no-public-list").as_posix() + "/")


@pytest.fixture(autouse=True)
def no_web_pages(monkeypatch):
    """A posting's own page is on the network: a test that needs one serves it."""
    monkeypatch.setattr("jobfarming.search.page._get", lambda url: (404, b"", None))
    monkeypatch.setattr("jobfarming.search.page._public", lambda url: True)
