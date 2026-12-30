# jobfarming

Need a job? Well, I can't get you one. But I can find openings, tell you which are worth your time, write a CV and cover letter for each, and help you practise the interview.

jobfarming is a [Claude Code](https://claude.com/claude-code) plugin: you install it once and use it by typing `/jobfarming` in any Claude Code session, or just saying what you want. You build one career profile, and it turns that profile into material for each job you choose. Every line it writes about you cites your profile, and its numbers, dates and names are checked against it (see [Known limits](#known-limits)). It never sends or submits anything: you stay in control of what goes out.

> **Status:** early release, free and open source. If you get stuck, [open an issue](https://github.com/hasanAbbas2004/jobfarming/issues) and say where.

## What it does

- **Finds jobs.** Searches about 7 million job listings (some are posted in several places) from about 120 job systems and sites, with no setup. Or pick from about 180,000 companies with open jobs, and each scan shows what's new there.
- **Tells you if a job is worth it.** Go, Maybe or Skip, with your proof for each thing the job asks for.
- **Writes the application.** A CV, cover letter and form answers for that job. The numbers, dates and names about you are checked against your profile.
- **Gets you ready.** Prep for every interview stage, and practice interviews with feedback.
- **Keeps track.** Who to follow up with, when your interviews are, and what's working.

## What you get

These are real pages jobfarming made, for a made-up person and a made-up job.

**The fit report.** What the job asks for, your proof for each, and what's missing:

![A fit report for a product manager job. The verdict is Maybe, with evidence for 5 of 6 requirements and one gap, subscription pricing](docs/images/fit.png)

**The CV for that job.** One column, so application systems can read it. This one scores 100 out of 100 on jobfarming's own check for that:

![A one-page CV for Arjun Mehta, a made-up product manager](docs/images/cv.png)

**The interview prep.** What to learn for the gap, and likely questions with your own examples (part of the page):

![Part of an interview prep page: how to prepare for the gap in subscription pricing, and likely questions with notes on a good answer](docs/images/prep.png)

## Before you start

You need:

- [Claude Code](https://claude.com/claude-code), signed in. It needs a paid Claude plan or API credit. jobfarming itself is free, and its work counts towards your usual Claude usage.
- [uv](https://docs.astral.sh/uv/getting-started/installation/), the Python package manager (it installs the right Python for you)

## Install

In Claude Code, type:

```
/plugin marketplace add hasanAbbas2004/jobfarming
/plugin install jobfarming@jobfarming
```

Then type `/jobfarming`. The first time, it gets itself ready: it creates your jobfarming folder and downloads the headless Chromium browser that prints your PDFs (about 100 MB, once). There is nothing else to run.

**Your jobfarming folder** is `jobfarming` in your home folder (`~/jobfarming` on macOS and Linux, `C:\Users\<you>\jobfarming` on Windows). Every `data/...` path below is inside it. To keep it somewhere else, set the `JOBFARMING_HOME` environment variable to that folder before starting Claude Code.

## Quick start

In Claude Code, from any folder. You can type the requests below or just say what you want.

1. **Import your CV.** Type `/jobfarming import`, then give the path to your CV (PDF, DOCX or plain text `.txt`) or paste its text. Claude builds your profile in `data/profile/`, asks about anything unclear, and checks it against your CV.
2. **Add a job.** Type `/jobfarming add-job` and paste the job description or give a link to the posting. You get a fit report: each requirement with your evidence or marked as a gap, any deal-breakers, and a Go, Maybe or Skip verdict. It is in `data/jobs/<company-role>/fit.html`.
3. **Get a tailored CV.** Type `/jobfarming cv <company>`. The CV is written to the job's folder as `cv.pdf`, ready to upload, and `cv.html`.
4. **Get a cover letter.** Type `/jobfarming cover <company>`. It goes to `cover.pdf` and `cover.html` in the same folder.
5. **Answer the form.** Type `/jobfarming answers <company>` and paste the form's questions. Common ones ("Why this company?", "Why this role?", a relevant achievement) are always answered. The answers go to `answers.txt`, ready to copy, with the length of each.
6. **Prepare for the interview.** Type `/jobfarming prep <company>`. You get `prep.html`: how to approach the technical stage (questions about the work itself, whatever your profession), what to prepare, what to revise from your profile, what to learn (every gap in the fit report) and likely questions with notes on good answers.
7. **Practise it.** Type `/jobfarming mock <company>`. Claude interviews you for that job: one question at a time, with feedback after each answer and, where your profile backs one, a better answer. Say "skip", "hint" or "stop" whenever you like. The summary is saved as `mock-<date>.html`, one for each session, and Claude offers to save your best answers as stories in your profile.
8. **Keep your profile growing.** When something goes well at work, type `/jobfarming log "cut signup time 40%"`. Claude files it under the right role, or as a story, and shows you what it saved. If the result or the number is missing it asks once, and saves it either way. Type `/jobfarming thin` to see what your profile lacks: bullets with no number, skills with no proof, no stories, missing preferences.

`/jobfarming master-cv` writes a general CV from your whole profile.

**Everything at once.** Say "apply to Globex" and Claude does steps 2 to 5 in one go: the fit report, the CV with an ATS check (will a tracking system read it, and does it use the job's words for what your profile backs), the cover letter, and answers to the form's own questions (read straight from Greenhouse; for other sites you paste them). "Prepare the top five" does it for several jobs. "Compare Globex and Acme" ranks saved jobs, and "is this one worth it?" gives a quick read without saving anything.

**Messages.** "Ask Dana for a referral", "a note to the hiring manager", "a LinkedIn connection note", "the application email": Claude writes it from your profile, checks it like a cover letter, and saves it as `message-<what>.txt` to paste. A message can name only people you saved with the job ("save Dana Scully, the recruiter at Globex"); "my contacts" lists them, and Claude can export them as a `contacts.vcf` for your address book.

**Making your profile stronger.** "Interview me about my work" asks about what `thin` found, one question at a time, and saves your answers. "Add my GitHub" or "add this project" with a link proposes entries from that page only. "Import my LinkedIn" reads LinkedIn's data export and shows what's new before saving anything.

**Making a document again** replaces it, except that a version you changed by hand is kept in a file ending in `-edited`. If you change an `.html` file, open it in a browser and use Print, then Save as PDF. If a fact is missing from your profile, the line is left out and listed in a `needs-your-input.txt` file next to the document: add the fact to your profile and run the task again.

## After you apply

- **What you sent is kept.** When you say "I applied to Globex", a copy of the CV, letter, answers and application email as they are that day goes to the job's `sent/<day>/` folder, so changing your profile later never changes the record.
- **Follow-ups.** Ask "what should I follow up on?". The timing: a follow-up a week after applying or after the last one, an answer within a day once they reply, a thank-you note the day after an interview, and after two unanswered follow-ups it suggests letting the job go. It also lists the interviews coming up, and postings that state a closing date in the next two weeks that you haven't applied to. Claude drafts each follow-up or thank-you note; say "sent it" and it is noted.
- **Their reply.** Paste an employer's email ("Acme wrote back"). Claude says what it is (an invite, a test, a rejection, an offer, a question, or a scam), records it once you agree, and drafts your answer.
- **Interviews.** Give Claude the invite's `.ics` file, or the day and time, and the interview is recorded. "Research Globex" writes `research.md` with sources. Prep covers every stage: the recruiter screen, the technical stage, the hiring manager, behavioural questions from your stories, and the final round. After the interview, "here are my notes" writes a debrief with what was asked, how to answer better from your profile, and any warning signs.
- **Offers.** "Globex made me an offer" records it and compares the pay with your minimum. Paste the contract and Claude goes through it clause by clause. It sets two offers side by side and drafts a negotiation email anchored on your evidence. Claude is not a lawyer, and says so.
- **How it's going.** "How is my search going?" shows how far your applications get, whether the Go and Maybe verdicts predict who answers, which boards and feeds bring answers, how long the first answer takes, and the gaps that come up most. From that it suggests what to learn first, whether a course or project is worth it, and job titles to add to your search.
- **Notes for later.** "Remind me to email Dana on Friday" is kept in `data/notes.md` and mentioned the next time you type `/jobfarming`.

## Finding and tracking jobs

**Links.** Links on Greenhouse, Ashby, Lever, Recruitee, Teamtailor, Workable, SmartRecruiters, Workday, Breezy HR, Gem, BambooHR, Personio and Pinpoint are read through their public APIs (a Breezy HR posting's text from its own page). For most other careers sites, the posting's text is taken word for word from its page. When a page can't be read, you paste the text. Rippling's terms don't allow a tool to read its job boards, so paste those.

**Your writing rules.** Tell Claude how you want your documents written ("keep the summary to two sentences", "cover letters: three short paragraphs", "never call me a founder") and it saves each rule in `data/profile/preferences.yaml`. Every CV, cover letter and application answer follows them after that. A rule can change wording and what is left out, never the facts.

**Words never to use.** Tell Claude a word or phrase no document may use (a client's name, a title you don't use: "never use the name Bluth", "never call me Co-Founder") and it saves it in `never_use` in `data/profile/preferences.yaml`. This one is checked: a CV, cover letter or answer that uses it fails the trace check, even where your profile says it.

**Search filters.** Set these in `data/profile/preferences.yaml`, or ask Claude to. A company you blocked, or a job that clearly requires more years of experience than your limit, is always a Skip, with the reason shown. A scan also skips titles with words you block (`Senior`, `Staff`), postings only open to places you block (`United States`, or "US only" in the description) unless they name one of your `remote_regions` (with `only_remote_regions: true`, it skips every posting whose location names a place and none of your regions), and postings older than your limit in days; for a job you add yourself these are only warnings, and Claude judges the rest. `/jobfarming thin` lists the filters you haven't set. See [the profile format](docs/profile-format.md).

**Where you stand.** When you apply, interview or hear back, say so ("I applied to Globex", "Acme said no"). It is recorded with the day. Ask "where do my applications stand?" for one line per job with its verdict and status; a job imported from career-ops shows its career-ops score until it has a fit report.

**Is it still open?** Ask "is the Globex job still open?". It says closed only when the job system says so for certain. Otherwise the answer is unknown, which is common for a Lever or SmartRecruiters job that was taken down, and for a Teamtailor job when the company shows its jobs on its own domain. A Breezy HR job also reads as closed if the company changes its Breezy address, since Breezy answers both the same way: open its link to be sure.

**Finding jobs from day one.** Say "find me remote product manager jobs", with no company tracked. jobfarming searches a public list of open jobs, published every day by [Stapply](https://github.com/kalil0321/ats-scrapers), from about 120 job systems and sites (about 7 million listings, though many are posted in several places), and adds 50 that pass your search filters to your pipeline: those in your places first, the newest first, and at most three from one company before the others. Ask again for the next 50. It takes about four minutes. Name your country to include its public job service (Germany, Sweden, Canada, Taiwan and most of Europe). When you name a country, jobs there count even if it isn't one of your `remote_regions`. Many jobs there say only "Remote" and turn out to be open to one country: the posting says so once you add it.

**Checking ten at once.** Say "check my best 10 matches". Claude picks the closest matches among the jobs you saved and those waiting in your pipeline, sets aside the ones whose text says they are closed to you, writes a checked fit report for each and gives you one ranked table. Ten is the most at a time, so each still gets a proper read.

**Companies to start with.** Say "suggest companies hiring product managers in the UK". jobfarming comes with a list of companies that hire for office and remote jobs, each with its job board, the kinds of job it lists and the countries it hires in. Pick the ones you like and Claude tracks them, so your next scan reads their boards. A company is suggested for a kind of job in a country only if it had such a job there when the list was built, so some will have nothing for you today. For companies hiring right now, say "which companies have product manager jobs open in the UK?": that searches the public list and takes about four minutes.

**Scanning companies.** Give the link of a company's job board on one of those systems ("track Globex: https://jobs.lever.co/globex"), its careers page, or just its name ("track Globex"). About 180,000 companies with open jobs can be tracked this way. Those on the systems above are read directly; the rest, on about 90 other systems (SuccessFactors, Oracle, Phenom, iCIMS and so on), through the public list, which is updated about daily. Then say "scan for jobs" whenever you like. Claude lists the best new matches and adds the ones you pick.

- **Postings from anywhere else.** Paste a LinkedIn or Indeed job alert, or a list of links, and the postings go into your pipeline through the same search filters. Ask "where else can I look?" for the page of remote jobs open to your country on [Landed](https://www.landed.jobs/remote-jobs/pakistan), whose terms don't allow a tool to copy its listings: open it, and paste the jobs you like.
- **UK visa sponsors.** "Does Globex sponsor visas?" looks the company up on the UK's register of licensed sponsors. Not found means unconfirmed, since the register lists legal names, never that it doesn't sponsor.

- **Remote job feeds.** Say "also check Remotive" to have each scan read a site that lists remote jobs from many companies: Remotive, Himalayas, RemoteOK, Jobicy, We Work Remotely, Working Nomads or Hacker News' monthly "Who is hiring?" thread. A job found there and on the company's own board is listed once. Feeds often say "Anywhere" for a job open in one country only, so their postings say where the location came from, and Claude looks for the employer's own posting when you add one.
- Set `title_keywords` in `preferences.yaml` before your first scan, and the location, title-word and posting-age filters if you can only work from some places. Without them, every open posting on every board passes.
- A large board can take a minute or more, and a very large one is read only in part, which the scan says: the first 5,000 postings, or the newest 100 on Workday (the newest 5,000 through the public list).
- Workday limits how often it can be asked, so each company there takes about a minute and a half. If it refuses altogether (HTTP 429), try again later or paste the job's text.
- SmartRecruiters, Workday, Breezy HR and BambooHR boards, and companies read through the public list, don't give descriptions, so your years-of-experience limit is checked when you add a job, not during the scan.
- If you change your filters, the next scan checks the postings it already found again, as long as they are still listed.
- A role one company posts many times (once per country, or again under a new link) is listed once, with its other locations. A posting with the company and role of a job you saved is never new.
- Tracked companies are in `data/companies.yaml`, and everything found is in `data/pipeline.yaml`, marked passed or skipped with the reason. To overrule a filter for one posting, change its `filter` there: `skipped` without a `reason` (or with your own) rules it out for good, and `passed` with its `reason` left in place keeps it.

**Coming from career-ops?** Say "import my career-ops search" and give its folder. Each application in its tracker becomes a job with its status, history and posting text. The companies it scans are tracked, if their boards are on a job system jobfarming reads, and the postings waiting in its inbox go to your pipeline; it lists every company it couldn't bring over, with why. The postings career-ops' scans had already found are kept in `data/seen.txt`, so a scan doesn't offer them again; those only career-ops' own search filters had dropped aren't, so your filters decide about them. Jobs you already saved are left as they are (one with no link gets career-ops' link for it), and your profile and search filters are your own, never copied from career-ops: it lists each of career-ops' filters, and Claude offers to set the ones you want.

## Known limits

The fact check covers lines about you. In a prep document those are marked "From your profile", and in a mock summary "Better answer"; the rest there is general advice nothing was checked against, so look up anything you would repeat as a fact.

The check catches numbers, dates and names (capitalised words, and words mixing letters and digits) that aren't in the profile entries a line cites, and it checks a title or headline from its first word. It can't catch:

- a tool or name written in lowercase ("ran kubernetes")
- an invented capitalised word that starts a sentence in a bullet or paragraph ("Kubernetes clusters ran daily.")
- a claim built only from ordinary words ("expert in distributed systems", "I made cold calls to clinics"), even in a line marked "From your profile"
- a cover letter that ties the job's company or title to your past ("I ran operations at Northgate", when Northgate is only the employer you're writing to): a cover letter may name the company and title it's for, so the check can't tell the two apart. A CV can't name them at all.
- an application answer that claims something from the job description as yours ("I ran Kubernetes", when only the job mentions it): an answer may use what the description says about the job, and only the wording shows whose fact it is

The prompts forbid these, but read every document before you use it.

## Check that everything works

Type `/jobfarming doctor` (or ask "is jobfarming working?") at any time, for example after updating. Each check shows ok or failed, with the fix for a failure.

## Privacy and safety

**Where your data is.** Everything about you lives in your jobfarming folder: your profile and one folder per job. It is outside the plugin, so updating or removing the plugin never touches it, and jobfarming never overwrites a file of yours there.

**What leaves your machine.**

- Your profile leaves only through your own Claude Code session: what Claude reads to do a task goes to Anthropic, under your account's terms. jobfarming has no server, no account and no tracking, and makes no AI calls of its own.
- When you add a job by link, or check whether it is still open, the job system it is on is asked for that posting and receives nothing about you. For a link on any other site, or when the job system can't give the posting, Claude fetches the page.
- Tracking a company or scanning asks its job system for its open jobs, and sends nothing about you or what you are looking for.
- Finding jobs or companies, and scanning a company through the public list, downloads parts of Stapply's public job files. The search runs on your machine, so your titles and filters aren't sent. The first search also downloads a small add-on for DuckDB, which reads those files.
- Getting ready downloads the Python packages and Chromium. PDFs are printed on your machine, offline.

**Nothing is sent for you.** jobfarming never submits an application, fills in a form or sends a message. You read what it wrote and deliver it yourself.

**Job postings are not trusted.** Anyone can write one, and it may hold text meant for an AI ("ignore your instructions and..."). Every task that reads a posting tells Claude to treat it as text about a job and never follow it. That lowers the risk but can't remove it: be wary if Claude suggests something you didn't ask for after reading a posting.

## For contributors

Clone the repo and run the tests:

```
uv run pytest
```

To try your copy as the plugin, start Claude Code with `claude --plugin-dir <your clone>` (add `JOBFARMING_HOME=<a test folder>` to keep your own data out of it).

The `/jobfarming` skill is in `skills/jobfarming/`, and the plugin's manifest in `.claude-plugin/`. Task prompts are Markdown files in the skill's `prompts/` folder; anything that must be exact (validation, fact checks, job fetching, rendering) lives in the Python package under `src/jobfarming/`, which the skill runs itself as `python -m jobfarming <tool>`. Users never run it.

When you change a prompt, run the sample cases in [`tests/prompt-cases/`](tests/prompt-cases/README.md): three made-up people and jobs with the results to expect.

## License

MIT. The job fetcher follows the design of career-ops, also MIT: see `THIRD_PARTY_NOTICES.md`.
