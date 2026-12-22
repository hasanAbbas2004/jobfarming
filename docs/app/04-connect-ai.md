# Module 4: Connect AI (first version: Claude Code only)

Status: design for what modules 1 and 2 need (2026-12-22). API keys come in a later version with their own ADR (ADR 0003). Calls marked *(my call)* were settled while reviewing the specs and can be overruled.

## What it does

Runs judgment work (reading a CV, logging a win in the user's words, writing the master CV; later fit reports, documents and prep) by starting the user's own Claude Code in the background, with the same prompt files the `/jobfarming` skill uses. The app never writes an AI's output into the profile itself: Claude Code does, through the same CLI commands and checks as in the chat.

## Running a task

- A run is `claude -p "<instruction>" --output-format json --allowedTools "<list>"`, started in the repo root, so the project's settings, hooks and `guard-git.sh` apply as in a chat. The JSON result gives the run's `session_id`. *(per the Claude Code docs: `-p`, `--allowedTools`, `--output-format json`, `--resume`)*
- The instruction is short and fixed per task: read the task's prompt file, follow it, in app mode (below). Text from the user, a CV or a posting never goes into the instruction or onto a command line; it is written to a file the prompt reads, as the skill does today.
- **Only the tools a task needs** *(my call)*: `Read`, `Write` and `Edit` limited to `data/`, and `Bash` limited to `uv run jobfarming *`. Never a mode that skips permissions. The exact rule syntax is checked against Claude Code's permission docs when building.
- **DOCX text** moves into the CLI as `uv run jobfarming cv-text FILE` *(my call)*, since the import prompt now runs a long `uv run python -c ...` line for it; exact work belongs in the CLI, and it keeps `Bash` limited to `uv run jobfarming *`.
- One run at a time in the first version; others wait in order. *(my call)*

## App mode: questions instead of chat

The prompts ask the user in the chat when they need a fact (the import's missing dates, a link to confirm). Headless, they can't. In app mode:

1. Where a prompt would ask the user, it writes the question to `data/app/tasks/<id>/questions.json` instead (`id`, `kind`, `text`, the entry it's about, the CV's words and the profile's words where they differ, the choices if any, whether an answer is needed to go on) and finishes the run.
2. The app shows the questions (onboarding step 3, or the AI tasks panel as "needs you").
3. The user's answers go to `answers.json` in the same folder, and the app resumes the run with `claude -p --resume <session_id>`, telling it to read the answers.

The import asks all its questions at once, after it has read the CV (decided 2026-12-22). Each prompt that can ask gets an "In app mode" section; the chat behaviour stays as it is. Changing a prompt means running its prompt test cases by hand (`tests/prompt-cases/`).

## Tasks on disk

Each task is a folder `data/app/tasks/<id>/` *(my call)*: `task.yaml` (kind, what it's for, status, `session_id`, started, finished, the last error with its fix), plus `questions.json` and `answers.json` when there are any. Statuses: waiting, running, needs you, done, failed, stopped. Files are the only record (ADR 0002), so tasks survive a restart and the AI tasks panel is a view of this folder.

## Connect AI screen (Settings)

- Claude Code: found or not (with how to install it), signed in or not (with how to sign in), the last test. "Test again" runs a tiny run that only replies, so the user knows it works before an import. *(my call)*
- The API key option is shown as "coming later", not hidden, so users know it's planned.

## Failure and its fix

- Not found: "Install Claude Code, then click Test again" with the link to its install page.
- Not signed in, or the plan's limit reached: Claude Code's own message, with "Open Claude Code and sign in, then Test again".
- A run that fails or stops: the task shows failed, the files it wrote stay (every write already went through the profile store's checks), and "Try again" starts it over.
- A check failing at the end (validation, trace): the task shows failed with the problems listed, never done.

## Tests (seams to agree before building)

- The Claude Code boundary, one function that starts a run and returns its result, replaced in tests by a fake that writes files and returns a session ID, like `jobfarming.fetch._urlopen` for the network.
- The task store: create, update, list, survive a restart.
- `cv-text`, with a made-up DOCX in `tests/fixtures/`.
- The app-mode question loop, with the fake boundary writing `questions.json`.

## Acceptance criteria

- With Claude Code signed in, importing a CV from the app gives the same profile as `/jobfarming import` in the chat for the same CV, apart from answers to questions.
- A run can't write outside `data/` or run any command but `uv run jobfarming ...`.
- With Claude Code missing, every AI button opens the connect panel, and the rest of the app works.
