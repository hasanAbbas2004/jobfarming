"""The localhost app, through its routes (the agreed seam): requests in, responses out, in a temp repo."""

from jobfarming.app import App, Request
from jobfarming.setup import run_setup

TOKEN = "test-token"
HOST = "127.0.0.1:8765"


def get(app, path, cookie=True, host=HOST, headers=None):
    sent = {"Host": host, **(headers or {})}
    if cookie:
        sent["Cookie"] = f"jobfarming={TOKEN}"
    return app.handle(Request("GET", path, sent))


def test_the_start_address_sets_the_token_cookie_and_redirects_to_a_clean_address(tmp_path):
    app = App(tmp_path, TOKEN, port=8765)

    response = get(app, f"/?token={TOKEN}", cookie=False)

    assert response.status == 303
    assert response.headers["Location"] == "/"
    cookie = response.headers["Set-Cookie"]
    assert f"jobfarming={TOKEN}" in cookie
    assert "HttpOnly" in cookie and "SameSite=Strict" in cookie


def test_a_request_without_the_token_cookie_is_refused_with_its_fix(tmp_path):
    app = App(tmp_path, TOKEN, port=8765)

    for response in (get(app, "/", cookie=False), get(app, "/", headers={"Cookie": "jobfarming=wrong"}, cookie=False)):
        assert response.status == 403
        assert "uv run jobfarming app" in response.body.decode()


def test_a_request_for_another_host_is_refused_even_with_the_token(tmp_path):
    app = App(tmp_path, TOKEN, port=8765)

    for host in ("evil.example:8765", "127.0.0.1:9999", "", "localhost"):
        assert get(app, "/", host=host).status == 403
        assert get(app, f"/?token={TOKEN}", cookie=False, host=host).status == 403
    assert get(app, f"/?token={TOKEN}", cookie=False, host="localhost:8765").status == 303


def post(app, path, origin=f"http://{HOST}", body=b""):
    headers = {"Host": HOST, "Cookie": f"jobfarming={TOKEN}"}
    if origin is not None:
        headers["Origin"] = origin
    return app.handle(Request("POST", path, headers, body))


def test_a_write_from_another_origin_is_refused(tmp_path):
    app = App(tmp_path, TOKEN, port=8765)

    for origin in ("https://evil.example", "http://127.0.0.1:9999", "null", None):
        assert post(app, "/settings/health", origin=origin).status == 403
    assert post(app, "/settings/health").status != 403
    assert post(app, "/settings/health", origin="http://localhost:8765").status != 403


def page(app, path):
    response = get(app, path)
    assert response.status == 200, response.body
    assert response.headers["Content-Type"] == "text/html; charset=utf-8"
    return response.body.decode("utf-8")


def test_today_before_setup_shows_what_is_missing_and_how_to_fix_it(tmp_path):
    text = page(App(tmp_path, TOKEN, port=8765), "/")

    for screen in ("Today", "Find jobs", "My jobs", "Interviews", "My profile", "Settings"):
        assert f">{screen}</a>" in text
    assert "data area" in text and "uv run jobfarming setup" in text


def test_today_after_setup_with_no_profile_says_how_to_make_one(tmp_path):
    run_setup(tmp_path)

    text = page(App(tmp_path, TOKEN, port=8765), "/")

    assert "No profile yet" in text
    assert "uv run jobfarming setup" not in text


def test_health_lists_every_check_and_says_how_to_get_claude_code_when_it_is_missing(tmp_path, monkeypatch):
    run_setup(tmp_path)
    monkeypatch.setattr("jobfarming.health._find_claude", lambda: None)

    text = page(App(tmp_path, TOKEN, port=8765), "/settings/health")

    for name in ("data area", "profile", "Chromium (prints PDFs)", "Claude Code"):
        assert name in text
    assert "1 check failed" in text
    assert "claude.com/claude-code" in text


def test_health_with_claude_code_found_passes_every_check(tmp_path, monkeypatch):
    run_setup(tmp_path)
    monkeypatch.setattr("jobfarming.health._find_claude", lambda: "/usr/bin/claude")

    text = page(App(tmp_path, TOKEN, port=8765), "/settings/health")

    assert "All checks passed" in text


def test_run_again_checks_again_and_shows_the_health_page(tmp_path):
    response = post(App(tmp_path, TOKEN, port=8765), "/settings/health")

    assert response.status == 303
    assert response.headers["Location"] == "/settings/health"


def test_screens_not_built_yet_say_so_instead_of_failing(tmp_path):
    app = App(tmp_path, TOKEN, port=8765)

    for path in ("/find", "/jobs", "/interviews", "/profile"):
        assert "isn't ready yet" in page(app, path)
    settings = page(app, "/settings")
    assert 'href="/settings/health"' in settings


def test_an_unknown_address_is_not_found(tmp_path):
    response = get(App(tmp_path, TOKEN, port=8765), "/nothing-here")

    assert response.status == 404
    assert 'href="/"' in response.body.decode()


def test_the_stylesheet_is_served(tmp_path):
    response = get(App(tmp_path, TOKEN, port=8765), "/static/app.css")

    assert response.status == 200
    assert response.headers["Content-Type"] == "text/css; charset=utf-8"
    assert b"nav" in response.body
