# jobfarming

Need a job? Well, I can't get you one. But I can find openings, tell you which are worth your time, write a CV and cover letter for each, and help you practise the interview.

It's a free plugin for [Claude Code](https://claude.com/claude-code). You give it your CV once, then just say what you want. It never applies or sends anything for you.

## What it does

- **Finds jobs:** searches about 7 million listings on about 120 job systems and sites.
- **Judges them:** Go, Maybe or Skip, with your proof for each thing the job asks for.
- **Writes the application:** a CV, cover letter and form answers for that job, with the numbers, dates and names about you checked against your profile.
- **Gets you ready:** interview prep, and practice questions with feedback.
- **Keeps track:** applications, follow-ups, interviews and offers.

| Fit report | CV | Interview prep |
|---|---|---|
| [<img src="docs/images/fit.png" width="270" alt="A fit report: Maybe, with evidence for 5 of 6 requirements">](docs/images/fit.png) | [<img src="docs/images/cv.png" width="270" alt="A one-page CV">](docs/images/cv.png) | [<img src="docs/images/prep.png" width="270" alt="Part of an interview prep page">](docs/images/prep.png) |

*Made by jobfarming for a made-up person and job. Click one to see it full size.*

## Install

You need [Claude Code](https://claude.com/claude-code) (with a paid Claude plan or API credit) and [uv](https://docs.astral.sh/uv/getting-started/installation/), which runs jobfarming's Python code.

In Claude Code, type these one at a time:

```
/plugin marketplace add hasanAbbas2004/jobfarming
/plugin install jobfarming@jobfarming
```

Restart Claude Code and type `/jobfarming`. The first run sets itself up and downloads a small browser that makes your PDFs (about 100 MB).

## Use it

Type `/jobfarming` and say what you want:

| Say | You get |
|---|---|
| "import my CV" | your profile, which everything else is built from |
| "find me remote product manager jobs in the UK" | new jobs that fit your filters, in about four minutes |
| "check my best 10 matches" | one table, ranked, with a verdict for each |
| "apply to Globex" | the CV, cover letter and form answers, ready for you to send |
| "interview me for Globex" | practice questions about the work, one at a time, with feedback |
| "what should I follow up on?" | who to chase, and a draft message |

The [guide](docs/guide.md) covers everything else: tracking companies, search filters, writing rules, offers and more.

## Good to know

- **Read everything before you send it.** The check catches made-up numbers, dates and most names, but not a claim in plain words, like "expert in sales". [What it can't catch](docs/guide.md#known-limits).
- **Your files stay on your computer**, in the `jobfarming` folder in your home folder. What Claude reads goes to Anthropic, as in any Claude Code session. jobfarming has no server, account or tracking. [More on privacy](docs/guide.md#privacy-and-safety).
- **It's an early release.** Stuck? Type `/jobfarming doctor`, or [open an issue](https://github.com/hasanAbbas2004/jobfarming/issues).

## For contributors

Help is welcome, and not only with code: [CONTRIBUTING.md](CONTRIBUTING.md) says how to start, and the [good first issues](https://github.com/hasanAbbas2004/jobfarming/issues?q=is%3Aissue+is%3Aopen+label%3A%22good+first+issue%22) are a good place to look.

In short: clone the repo, run the tests with `uv run pytest`, and try your copy with `claude --plugin-dir <your clone>`. [CLAUDE.md](CLAUDE.md) explains how it's built, and [the prompt cases](tests/prompt-cases/README.md) how to test a changed prompt.

## License

MIT. The job fetcher follows the design of career-ops, also MIT: see `THIRD_PARTY_NOTICES.md`.
