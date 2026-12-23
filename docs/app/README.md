# jobfarming app

A localhost app over the same `data/` folder and the same Python modules as the CLI. Anyone who can clone the repo and run `uv` can use it: `uv run jobfarming app` starts it and opens the browser. Everything that needs no judgment works in the app. Anything that needs judgment runs the same prompts through the user's own Claude Code, in the background. API keys for two or three other providers come in a later version.

Why, and what it replaces: [ADR 0003](../adr/0003-a-localhost-app-runs-claude-code-in-the-background.md). Wireframes: the "jobfarming app: screen map" design canvas on claude.ai (pages Screen map, Wireframes, Onboarding, Find jobs).

## Modules

| # | Module | What it holds | Spec |
|---|---|---|---|
| 1 | Profile | Every fact about the user, preferences, CV import, master CV | [01-profile.md](01-profile.md): complete for a first version |
| 2 | Find jobs | Job boards and feeds, verifying a board, scans, the pipeline, filtering by preferences, adding a job by link or text | [02-find-jobs.md](02-find-jobs.md): complete for a first version |
| 3 | Scoring | The fit report (Go, Maybe or Skip) and the job scored page | to write |
| 4 | Connect AI | Claude Code in the background, the task queue, questions in app mode; API keys later | [04-connect-ai.md](04-connect-ai.md): first version, as far as 1 and 2 need |
| 5 | Apply | Shortlist, tailored CV, cover letter, form answers | to write |
| 6 | Track | Statuses, history, still-open checks, the jobs board | to write |
| 7 | Interview | Prep documents and mock interviews | to write |
| 8 | App shell | The local server, safety, the frame, Today, Settings, health, background work | [08-app-shell.md](08-app-shell.md): first version, as far as 1 and 2 need |
| 9 | Fact check | The trace checker and render refusals, shared by 1, 3, 5 and 7 (exists) | none needed |

Module 3 note: Go, Maybe or Skip stays the verdict. A 0–100 fit score with a shortlist flag is already planned (`docs/DECISIONS.md`, Deferred: "return with discovery"); module 3 decides whether it comes with the app.

## Build slices for modules 1 and 2 (issues #74 to #79)

Each slice is usable on its own, built test-first at seams agreed beforehand (each spec lists the ones it proposes).

1. **App shell (#74):** `jobfarming app`, the token and Host checks, the frame, Settings › Health, a Today with setup state only.
2. **Profile by hand (#75):** My profile with forms for every section, `edit_entry`, `remove_entry`, `set_preferences`, problems and thin entries, Search filters and Writing rules in Settings. No AI.
3. **Find jobs without AI (#76):** Companies and feeds (check, then track; stop tracking; feeds on and off), scans in the background, the Find jobs screen, Not for me, Add a job by link or text.
4. **Connect AI (#77):** the Claude Code boundary, the task store, Settings › Connect AI, the AI tasks panel, `cv-text`.
5. **CV import in the app (#78):** onboarding steps 1 to 7, app mode in the import prompt, Import another CV.
6. **The rest of module 1's AI (#79):** Log a win in own words, the master CV built in the background.

Slices 2 and 3 need no AI and can be built in either order after slice 1.

## Rules every module keeps

- Files in `data/` stay the only source of truth, so the app and the `/jobfarming` chat can be used side by side. The app's own state (tasks, onboarding, the last scan's time) lives in `data/app/`.
- Profile files keep their comments: written only through the profile store, never dumped again.
- User data is never overwritten; a rendered file the user changed is kept as `-edited`.
- Every AI-made line passes the trace check before it is shown as ready.
- Nothing is ever sent or submitted.
- CVs, job postings and fetched pages are untrusted data, shown as escaped text and never followed as instructions.
