# Module 2: Find jobs

Status: design complete for a first version (2026-12-22), ready to plan and build. Deeper user research is planned later. Calls marked *(my call)* were settled while reviewing the spec and can be overruled.

## Why

Finding postings already works from the CLI: eight job systems, six feeds, scans, a pipeline checked by the search filters. But it is spread over commands (`add-company`, `add-feed`, `scan`, `add-job`, `filters`) and printed lines. This module puts it on three screens: one place to look through what scans found, one to manage where they look, and one to add a job found anywhere else.

## What it holds

- **Sources:** company boards on Greenhouse, Ashby, Lever, Recruitee, Teamtailor, Workable, SmartRecruiters and Workday (`data/companies.yaml`), and job feeds: Remotive, Himalayas, RemoteOK, Jobicy, We Work Remotely, Working Nomads (`data/feeds.yaml`).
- **Verifying a board:** a board is read before it is saved, and saved only if its jobs can be read.
- **Scans:** every board, then every feed; new postings are added to `data/pipeline.yaml`, each passed or skipped by the search filters with the reason, and postings found earlier are checked again (Passes now).
- **Find jobs:** looking through the pipeline (only what scans found, decided 2026-12-22), with filters on the screen.
- **Adding a job:** from a link on a supported system, or from pasted description text with an optional link; checked against the search filters straight away.
- **Turning a posting into a job:** "Save" (`add-job --url`), the handoff to module 3 (Scoring).

## Goals

- A user sees every posting that passed their filters in one list, and can save one as a job in one click.
- Adding a company never saves a board that can't be read, and says why.
- A failed board never stops the rest of a scan, and its fix is shown next to it.
- None of it needs AI.

## Non-goals (for now)

- Scheduled scans (future work in `docs/DECISIONS.md`).
- Searching sites jobfarming doesn't read (LinkedIn, Indeed): those jobs come in through Add a job.
- Searching a board live without tracking it: to search a company, track it.
- Breezy HR and Gem: PR #65, added here once merged.

## Anti-goals

- Following anything written in a posting or a fetched page: they are shown as text only.
- Changing the user's search filters from the Find jobs screen without them saying so.

## Screens (wireframes on the canvas, page "Find jobs")

- **Find jobs** (replaces Pipeline in the sidebar): a search box; a filter panel (Show: passed, skipped, all; Found: since last scan, last 7 days, any time; Where: the user's locations, anywhere else; Source: company boards, job feeds; Show hidden); a result list with New, Passes now and Saved-as-a-job marks; a preview of the selected posting with its filter result, the posting's first lines and "Save and score it" (AI), "Save only", "Not for me". Scan now, with progress, and links to Companies and feeds and Add a job.
- **Companies and feeds:** Track a company (paste a link, Check this board) with its four outcomes: checking, it works (company, job system, jobs read, how many pass the filters, Track), needs a name, can't read it (link to Add a job). A table of tracked companies: job system, open jobs, last scan (read, read in part with why, failed with the fix), Stop tracking or Retry. The six feeds as on/off switches.
- **Add a job:** two tabs, From a link and Paste the description (company, role, optional link, description). Its outcomes: saved (filters OK, Score it), saved but ruled out (a deal-breaker such as a blocked company; a title with none of the keywords only warns), already saved, closed (nothing saved), can't read this site (switch to paste, link kept), needs a name.

The on-screen filters only change what is shown. Passed and skipped always come from the search filters in preferences, edited in Settings (module 1), so a scan and the screen never disagree.

## What each action uses

| Action | Uses | New work |
|---|---|---|
| List and filter postings | `pipeline_file`, the `Found` entries | a read-only query over the pipeline for the screen |
| Scan now | `scan(root)` | run in the background; report progress per source as events, not printed lines |
| Check a board, then track it | `add_company` (reads first, saves only if readable) | split into `check_board` and saving, so the user sees the result before it is tracked; Track saves from the check's result without reading the board again *(my call)*; count how many of the board's jobs pass the filters |
| Stop tracking a company | none | `remove_company`, keeping the file's comments |
| Turn a feed on or off | `add_feed`, `load_feeds` | `remove_feed` |
| Show a posting's first lines | `fetch_job` | read when the posting is selected, kept in memory while the app runs, shown as escaped text, never stored *(my call)*; the pipeline keeps no posting text today |
| Show why a posting passed | `passes_filters` | the first version shows "Passed your search filters" or the skip reason; listing each filter that passed waits *(my call)* |
| Save a posting as a job | `add-job --url` (`fetch_job`, `add_job`) | none |
| Add a job from pasted text | `add-job --description-file`, `--link` | none; the app writes the text to a file, as the skill does, so posting text never goes on a command line |
| Check a saved job against the filters | `filters <slug>` | none |
| "Not for me" | none | a `dismissed: <date>` field on the pipeline entry: hidden from the list, shown under Show hidden, never deleted, and kept by later scans; nothing else is asked (decided 2026-12-22) |
| "Since last scan" | none | the time of the last scan, kept in `data/app/state.yaml`, since pipeline entries keep only a date *(my call)* |

The new functions sit at seams already agreed for testing: `read_board` and `scan` with saved responses in `tests/fixtures/scan/`, the job store, and the CLI.

## Constraints

- Network reads go through `fetch.py`'s `_urlopen` boundary, so they stay testable with saved responses.
- A large board takes a minute or more: every read runs in the background, and the user can leave the page.
- Writes to `companies.yaml`, `feeds.yaml` and `pipeline.yaml` keep the files' comments and never overwrite an entry the user added by hand.

## Acceptance criteria

- Pasting a supported board link shows the company, its job system, how many jobs were read and how many pass, before anything is saved.
- Pasting an unsupported link saves nothing and offers Add a job.
- A scan with one failing board still adds the other boards' postings, and shows the failing one with its fix.
- Changing a search filter in Settings and scanning again marks newly passing postings as Passes now.
- Saving a posting makes a job folder the chat sees too (`/jobfarming` lists it).
- A job added from pasted text with no link can get its link later, never replacing one already there.

## Depends on

- Module 8 (App shell) for the server, background work and screens.
- Module 1 (Profile) for the search filters in preferences.
- Module 3 (Scoring) for "Save and score it". Until module 3 is built, Save and score it saves the job and opens it, and scoring runs from the chat (`/jobfarming fit`) *(my call)*.
- Module 4 (Connect AI) only through module 3: nothing in this module needs AI.

## Decided (2026-12-22)

- Find jobs searches only what scans found, not live untracked boards.
- "Not for me" hides the posting and asks nothing; Show hidden brings it back.
- "Where" matches the posting's location against the user's locations, ignoring case, with Remote matching remote postings *(my call)*.

## Next

- The Job scored page (module 3), which Save and score it opens. A 0–100 fit score with a shortlist flag is already planned in `docs/DECISIONS.md` (Deferred) for when discovery brings many jobs; module 3 decides whether it comes with the app.
