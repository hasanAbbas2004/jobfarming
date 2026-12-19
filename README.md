# jobfarming

Need a job? Well, I can't help with that, but a tailored resume, interview practice, a clear breakdown of each job's requirements and a personalized cover letter can definitely help.

jobfarming runs inside [Claude Code](https://claude.com/claude-code). You build one career profile, and it turns that profile into material for each job you choose. Every line it writes traces back to your profile, so it never invents facts about you. It never sends or submits anything: you stay in control of what goes out.

> **Status:** early release. Import a CV, check a job's fit, and get a tailored CV, cover letter, application answers, interview prep and a mock interview for it. See the [PRD](docs/PRD.md).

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
2. Run setup. It installs dependencies, creates your private `data/` folder, downloads the headless Chromium browser that prints your PDFs (about 100 MB, once) and runs the health check:
   ```
   uv run jobfarming setup
   ```
   It ends with `All checks passed.` If a check fails, the line tells you how to fix it.
3. Open Claude Code in this folder and type:
   ```
   /jobfarming
   ```

## Quick start

In Claude Code, in this folder:

1. **Import your CV.** Type the command below, then give the path to your CV (PDF, DOCX or plain text `.txt`) or paste its text:
   ```
   /jobfarming import
   ```
   Claude builds your profile in `data/profile/`, asks about anything unclear, and checks it against your CV.
2. **Add a job.** Paste a job description and say "add this job", or give a link to the posting (Greenhouse, Ashby, Lever, Recruitee, Teamtailor, Workable, SmartRecruiters and Workday links are read through their public APIs; for other sites Claude reads the page, or asks you to paste it), or type `/jobfarming add-job`. You get a fit report: each requirement with your evidence or marked as a gap, any deal-breakers, and a Go, Maybe or Skip verdict, in `data/jobs/<company-role>/fit.html`. Search filters in `preferences.yaml` come first: a company you blocked, or a job that clearly requires more years of experience than your limit, is always a Skip, with the reason shown. Later, ask "is the Globex job still open?" to check a job from one of those job systems again. It says closed only when the job system says so for certain; otherwise the answer is unknown (often so for a Lever or SmartRecruiters job that was taken down, and for a Teamtailor job when the company shows its jobs on its own domain): open its link to be sure. When you apply, interview or hear back, say so ("I applied to Globex", "Acme said no") and it is recorded with the day in the job's folder; ask "where do my applications stand?" for one line per job with its verdict and status. To find jobs, give the link of a company's job board on one of those job systems ("track Globex: https://jobs.lever.co/globex"); it is saved in `data/companies.yaml`, which you can edit (one company per line). Then say "scan for jobs" whenever you like. A scan reads every tracked board (a large one can take a minute or more) and keeps each posting it hasn't seen before in `data/pipeline.yaml`, marked passed or skipped by your search filters, with the reason. On a very large board it reads only part and says so: the first 5,000 postings, or the newest 100 on Workday, which also takes a minute and a half for each company because Workday refuses to be asked more often. Workday sometimes refuses for a while altogether (HTTP 429): try again later, or paste the job's text. SmartRecruiters and Workday boards don't give descriptions, so there your years-of-experience limit is checked when you add a job, not during the scan. Claude lists the best matches among those that passed and adds the ones you pick. Set `title_keywords` in `preferences.yaml` before your first scan: without them, every open posting on every board passes. If you change your filters later, the next scan checks the postings it already found again, as long as they are still listed. To overrule a filter for one posting, change its `filter` in `data/pipeline.yaml`: `skipped` without a `reason` (or with your own) rules it out for good, and `passed` with its `reason` left in place keeps it. Moving from career-ops? Say "import my career-ops search" and give its folder: each application in its tracker becomes a job with its status, history and posting text. Jobs you already saved are left as they are, and your profile is built from your CV, never from career-ops.
3. **Get a tailored CV.** Type `/jobfarming cv <company>`. The CV is written to `data/jobs/<company-role>/` as `cv.pdf`, ready to upload, and `cv.html`.
4. **Get a cover letter.** Type `/jobfarming cover <company>`. It goes to `cover.pdf` and `cover.html` in the same folder.
5. **Answer the form.** Type `/jobfarming answers <company>` and paste the form's questions. Common ones ("Why this company?", "Why this role?", a relevant achievement) are always answered. The answers go to `answers.txt` in the same folder, ready to copy, with the length of each.
6. **Prepare for the interview.** Type `/jobfarming prep <company>`. You get `prep.html` in the same folder: how to approach the technical stage (questions about the work itself, whatever your profession), what to prepare, what to revise from your profile, what to learn (every gap in the fit report) and likely questions with notes on good answers. Lines about you are marked, and their numbers, dates and names are checked against your profile: read those lines yourself, because a wrong claim in ordinary words can get through. If a search filter you set since the fit report rules the job out, you get a warning and still get the page. The rest is general advice that nothing was checked against, so look up anything you would repeat as a fact.
7. **Practise it.** Type `/jobfarming mock <company>`. Claude interviews you for that job: one question at a time, with feedback after each answer and a better one built only from your profile. Say "skip", "hint" or "stop" whenever you like. The summary (what went well, what to fix) is saved in the same folder as `mock-<date>.html`, one for each session, and Claude offers to save your best answers as stories in your profile.
8. **Keep your profile growing.** When something goes well at work, type `/jobfarming log "cut signup time 40%"`. Claude files it under the right role, or as a story, and shows you what it saved. If the result or the number is missing it asks once, and saves it either way. Type `/jobfarming thin` to see what your profile lacks: bullets with no number, skills with no proof, no stories, missing preferences.

If you change an `.html` file by hand, open it in a browser and use Print, then Save as PDF. Making the document again never loses your version: it is moved to a file ending in `-edited`. If a fact is missing from your profile, the line is left out and listed in a `needs-your-input.txt` file next to the document: add the fact to your profile and run the task again.

### Known limits

The fact check catches numbers, dates and names (capitalised words, and words mixing letters and digits) that aren't in the profile entries a line cites, and it checks a title or headline from its first word. It can't catch:

- a tool or name written in lowercase ("ran kubernetes")
- an invented capitalised word that starts a sentence in a bullet or paragraph ("Kubernetes clusters ran daily.")
- a claim built only from ordinary words ("expert in distributed systems", "I made cold calls to clinics"), even in a line marked "From your profile"
- a cover letter that ties the job's company or title to your past ("I ran operations at Northgate", when Northgate is only the employer you're writing to): a cover letter may name the company and title it's for, so the check can't tell the two apart. A CV can't name them at all.
- an application answer that claims something from the job description as yours ("I ran Kubernetes", when only the job mentions it): an answer may use what the description says about the job, and only the wording shows whose fact it is
- advice in a prep document: only its lines marked "From your profile" are checked

The prompts forbid these, but read your CV, cover letter and answers before you send them.

## Check that everything works

Run this at any time, for example after updating:

```
uv run jobfarming doctor
```

Each check prints `[ok]` or `[FAIL]` with the fix. The command exits with an error code if anything fails.

## Privacy and safety

**Where your data is.** Everything about you lives in `data/`: your profile and one folder per job. That folder is ignored by git, so it is never committed or pushed, even from a fork. Running setup again never overwrites it.

**What leaves your machine.**

- Your profile leaves only through your own Claude Code session: what Claude reads to do a task goes to Anthropic, under your account's terms. jobfarming has no server, no account and no tracking, and makes no AI calls of its own.
- When you add a job by link, or check whether it is still open, the job system it is on is asked for that posting and receives nothing about you. For a link on any other site, Claude fetches the page.
- A scan asks each tracked company's job system for its open jobs, and sends nothing about you or what you are looking for.
- Setup downloads the Python packages and Chromium. PDFs are printed on your machine, offline.

**Nothing is sent for you.** jobfarming never submits an application, fills in a form or sends a message. You read what it wrote and deliver it yourself.

**Job postings are not trusted.** Anyone can write one, and it may hold text meant for an AI ("ignore your instructions and..."). Every task that reads a posting tells Claude to treat it as text about a job and never follow it. That lowers the risk but can't remove it: be wary if Claude suggests something you didn't ask for after reading a posting.

## For contributors

Run the tests:

```
uv run pytest
```

The `/jobfarming` skill lives in `.claude/skills/jobfarming/`. Task prompts are Markdown files in its `prompts/` folder; anything that must be exact (validation, fact checks, rendering) lives in the Python package under `src/jobfarming/`.

When you change a prompt, run the sample cases in [`tests/prompt-cases/`](tests/prompt-cases/README.md): three made-up people and jobs with the results to expect.

## License

MIT. The job fetcher follows the design of career-ops, also MIT: see `THIRD_PARTY_NOTICES.md`.
