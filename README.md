# jobfarming

Need a job? Well, I can't help with that, but a tailored resume, interview practice, a clear breakdown of each job's requirements and a personalized cover letter can definitely help.

jobfarming runs inside [Claude Code](https://claude.com/claude-code). You build one career profile, and it turns that profile into material for each job you choose. Every line it writes traces back to your profile, so it never invents facts about you. It never sends or submits anything: you stay in control of what goes out.

> **Status:** early development. Setup and the health check work today; the other tasks are being built. See the [PRD](docs/PRD.md).

## Before you start

You need:

- [Claude Code](https://claude.com/claude-code), signed in
- [uv](https://docs.astral.sh/uv/getting-started/installation/), the Python package manager (it installs the right Python for you)
- git

## Setup

1. Clone the repo and go into it:
   ```
   git clone https://github.com/hasanAbbas2004/jobfarming.git
   cd jobfarming
   ```
2. Run setup. It installs dependencies, creates your private `data/` folder and runs the health check:
   ```
   uv run jobfarming setup
   ```
   It ends with `All checks passed.` If a check fails, the line tells you how to fix it.
3. Open Claude Code in this folder and type:
   ```
   /jobfarming
   ```

## Check that everything works

Run this at any time, for example after updating:

```
uv run jobfarming doctor
```

Each check prints `[ok]` or `[FAIL]` with the fix. The command exits with an error code if anything fails.

## Your data

Everything about you lives in `data/`: your profile and one folder per job. That folder is ignored by git, so it is never committed or pushed, even from a fork. Running setup again never overwrites it.

## For contributors

Run the tests:

```
uv run pytest
```

The `/jobfarming` skill lives in `.claude/skills/jobfarming/`. Task prompts are Markdown files in its `prompts/` folder; anything that must be exact (validation, fact checks, rendering) lives in the Python package under `src/jobfarming/`.

## License

MIT
