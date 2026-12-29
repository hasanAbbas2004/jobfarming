# Agreed test seams

Tests go only at these seams, agreed with the user beforehand (the rule itself is in the root `CLAUDE.md` > Testing). Add a seam here only after the user agrees to it. "The CLI" below is the tools' dispatcher, `jobfarming.tools.main([...])`, run with `JOBFARMING_HOME` set to a temp folder.

- Setup, the health check, the profile store (`load_profile`, `validate`, `add_entry`), the trace checker (`check_lines`, `check_document`, `check_source`), the renderer (`render_cv`), and the CLI (`main([...])` run in a temp repo, a few tests for exit codes and output).
- #7: the job store, the fit report check (evidence cites real profile IDs, a deal-breaker forces Skip) and the fit report renderer.
- #8: the job fetcher (`fetch_job(url, opener)`, with saved API responses in `tests/fixtures/fetch/` passed through `opener`; CLI tests replace `jobfarming.search.fetch._urlopen`, the network boundary).
- #33 uses the same seams: `check_open(url, opener)`, `record_check` in the job store, and the CLI.
- #34: `set_status`, `list_jobs` and `find_job` in the job store, and the CLI.
- #35: `years_required` (a table of real phrasings), `passes_filters`, the new preference fields in the profile store, `check_fit` with the job, and the CLI.
- #36: `read_board(link, opener)` with saved board responses in `tests/fixtures/scan/`, `scan(root, opener, wait)` in a temp folder, and the CLI (`add-company`, `scan`; tests replace `jobfarming.search.fetch._urlopen` and `jobfarming.search.scan.time.sleep`).
- #48 (five more job systems) uses the seams of #8, #33 and #36, with made-up answers in `tests/fixtures/systems/`; an opener gets a second argument, the body, for a POST (Workday's boards).
- #37: `import_career_ops(root, path, today)` on a made-up career-ops folder in `tests/fixtures/career-ops/`, and the CLI. Since the phase 1 review it is `import_career_ops(root, path, today, opener, wait, reading)`, since it reads each board before tracking it: tests give saved board answers through `opener` (or replace `jobfarming.search.fetch._urlopen`) and `jobfarming.career_ops.time.sleep`.
- #11: `check_document` and `check_lines` with answers, `render_answers`, and the CLI.
- #12: `check_prep(document, fit_report, profile)`, `render_prep`, and the CLI (`prep`).
- #4: `add_bullet` in the profile store, `thin_entries(profile)`, and the CLI (`log`, `thin`).
- #13 (chosen by analogy with #12): `check_mock(document, profile)`, `render_mock`, and the CLI (`mock`).
- #14: `tests/test_prompts.py` reads the skill's files and fails if a prompt that reads job text loses its untrusted-data rule.
- #6: `print_pdf(html)` with real Chromium (marked `chromium`; `tests/conftest.py` fakes it everywhere else, and always fakes the download), setup, the health check, and the CLI.
- Finding jobs (`find`): the CLI only. `jobfarming.search.public_list.SOURCE` points at a temp folder of small Parquet files, read by the real DuckDB; the network is the only thing left out.
- Checking several postings (`matches`, `add-jobs`): the CLI, replacing `jobfarming.search.fetch._urlopen` as #8 does.
- Suggested companies (`companies`, `add-companies`): the CLI, with `jobfarming.search.companies.FILE` pointed at a small list; one test reads the shipped list.
- The public job list beyond `find` (`companies` by name or title, `add-company` and `scan` of a company on it): the same folder of Parquet files, through the CLI, and `scan(root, opener, wait)`. Chosen by analogy with `find`.
- A posting read from its own page: `add-job --url` and `add-jobs`, through the CLI, replacing `jobfarming.search.page._get`, the one place that opens a page; `open_page` itself for the addresses it must refuse. Chosen by analogy with `fetch._urlopen`, not yet confirmed by the user.
