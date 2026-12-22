# Module 8: App shell (first version)

Status: design for what modules 1 and 2 need (2026-12-22). Calls marked *(my call)* were settled while reviewing the specs and can be overruled.

## What it is

The local server, the pages' frame (sidebar, Today, Settings), background work, and the rules that keep the app safe on the user's machine. ADR 0003 records why it exists.

## Starting it

- `uv run jobfarming app` starts the server and opens the browser. `--port N` picks a port; `--no-browser` only prints the address. *(my call)*
- It listens on `127.0.0.1` only. Default port 8765, or the next free one if that is taken; the address it prints is the one to use. *(my call)*
- With no profile yet, the first page is onboarding (module 1); otherwise Today.
- Stopping it (Ctrl+C) stops any background run it started; a run's files stay as they were, and the task shows as stopped next time. *(my call)*

## How it's built

- Python standard library only (`http.server`'s threading server): no new dependency. *(my call; the user chose "Python server, plain pages")*
- Pages are HTML made on the server, with a little JavaScript for forms and progress. No single-page app, no Node, no build step.
- Code lives in `src/jobfarming/app/`: the server and routes, page templates, `static/` for CSS and JS. Routes stay thin and call the same modules the CLI does (`profile.py`, `scan.py`, `jobs.py`, ...), as the CLI does today.
- Every page reads the files fresh: no cache, so a change made in the chat or by hand shows on the next load. *(my call: no file watcher in the first version)*
- A form carries the version of the file it was loaded from; saving is refused, with "This changed since you opened it. Reload to see the new version.", if the file changed meanwhile. *(my call)*
- Background work (a scan, a board check, a Claude Code run) runs in a worker thread; pages ask for progress every second or two. *(my call: polling, not server-sent events)*

## Safety

- **Token.** Each start makes a random token. The address it opens carries it once; the server then sets it as an `HttpOnly`, `SameSite=Strict` cookie and redirects to a clean address. Every request without the cookie is refused. *(my call)*
- **Host and Origin.** Requests whose `Host` isn't `127.0.0.1:<port>` or `localhost:<port>` are refused (against DNS rebinding), and so are writes whose `Origin` isn't the app's own. *(my call)*
- **Untrusted text.** Text from CVs, postings and fetched pages is always escaped when shown, never put in a page as HTML, and never followed as instructions.
- **Files.** The app serves files only from known places (a job's rendered documents, the master CV) by name, never a path from the request. *(my call)*
- **Nothing is sent.** The app reads job boards and runs Claude Code; it never submits an application or sends a message.

## Frame and shared screens

- Sidebar: Today, Find jobs, My jobs, Interviews, My profile, Settings. Screens of modules not built yet show what they will do and that they aren't ready, not an error. *(my call)*
- **Today (first version):** setup state, new postings since the last scan with a link to Find jobs, profile to-dos (thin entries), and AI tasks (running, needs you, done). The rest of Today waits for modules 3 and 6.
- **Settings:** Connect AI (module 4), Search filters and Writing rules (module 1), Companies and feeds (module 2), Health check.
- **Health check:** the existing checks (data area, profile, Chromium), plus Claude Code (found, signed in). Each failure shows its fix as a button where one exists (for example "Download it" for Chromium).
- Every failure shown to the user carries its fix, as in the CLI.

## Tests (seams to agree before building)

The project tests only at seams agreed with the user. Proposed:
- The app's routes, called through a test client in a temp repo (like `main([...])` for the CLI): status codes, the token and Host checks, the version check on save.
- Background work: a task started, its progress and its end, with the work itself faked at the existing boundaries (`jobfarming.fetch._urlopen`, and the Claude Code boundary from module 4).

## Acceptance criteria

- `uv run jobfarming app` on a fresh clone after `uv run jobfarming setup` opens the app, with no other install.
- A request from another origin, without the cookie or with a wrong Host, is refused.
- A profile edited in the chat while the app is open shows the edit on the next page load, and a form opened before that edit refuses to save over it.
- It runs on Windows and Ubuntu, like the CI.
