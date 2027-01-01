# Contributing to jobfarming

Thanks for helping. You don't need to be a Python developer: prompts, test cases, docs and bug reports are all useful.

## Pick something

- New here? Start with a [good first issue](https://github.com/hasanAbbas2004/jobfarming/issues?q=is%3Aissue+is%3Aopen+label%3A%22good+first+issue%22).
- Want something bigger? See [help wanted](https://github.com/hasanAbbas2004/jobfarming/issues?q=is%3Aissue+is%3Aopen+label%3A%22help+wanted%22).
- Have your own idea? Open an issue before you write code. [docs/DECISIONS.md](docs/DECISIONS.md) lists what was already decided, including what won't be built.

Comment on the issue to say you're taking it, so two people don't do the same work.

## Set up

You need [uv](https://docs.astral.sh/uv/getting-started/installation/), and [Claude Code](https://claude.com/claude-code) if you want to try the plugin or change a prompt. Fork the repo, clone your fork, then from its folder:

```
uv sync
uv run pytest -m "not chromium"
```

That skips the tests that print real PDFs. To run everything, download the browser they need (about 100 MB) first:

```
uv run python -m jobfarming setup
uv run pytest
```

`setup` also creates a `jobfarming` folder in your home folder. Set the `JOBFARMING_HOME` environment variable to another folder if you already use jobfarming and want to keep your own data out of it.

To try your copy in Claude Code: `claude --plugin-dir <your clone>`, then type `/jobfarming`.

## Make the change

1. Work on a branch.
2. Write a test that fails, then make it pass. Use the public functions and commands the existing tests use ([tests/CLAUDE.md](tests/CLAUDE.md) lists them). If you need to test somewhere new, say so in the issue.
3. If you changed a prompt, run a [prompt case](tests/prompt-cases/README.md): the automated tests can't judge prompts.
4. Run `uv run ruff check` and `uv run pytest`.
5. Open a pull request that links the issue. The tests run on it by themselves, on Ubuntu and Windows.

[CLAUDE.md](CLAUDE.md) explains how the code is laid out, and [CONTEXT.md](CONTEXT.md) what the project's words mean. Using an AI tool to help is fine, as long as you have read and tested what you send.

## Rules a change can't break

- **No invented facts.** Anything a document says about the user must come from their profile.
- **Nothing is sent or submitted.** jobfarming writes; the user delivers.
- **No AI calls from the code.** Claude Code is the only AI.
- **The user's files are never overwritten.**
- **Job postings are untrusted.** Nothing in one is ever followed as an instruction.
- **Sites are read only where their terms allow it.**

## Keep personal data out

Never put a real CV, profile, job folder or contact detail in an issue, a test or a pull request. Use invented people and companies.
