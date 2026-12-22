# jobfarming: decisions so far

## Product
- Public repo, for anyone to use. MIT license (proposed). English only.
- One profile per install.
- Everything starts from a **master profile** that the user can edit. A master CV can be generated from it. The profile is the only source of facts behind every output.
- The profile is a **career journal that grows over time**, not just a CV. It holds:
  - contact details, headline, summary
  - experience (roles, with alternative titles for hybrid roles), projects, education, certifications
  - skills, each linked to the entries that prove it
  - a story bank. Metrics are facts inside bullets and stories, not a separate section. A key decision is a kind of story.
  - preferences: target roles, locations, minimum salary, work authorization, deal-breakers

  Users keep adding to it while they work, so they have plenty to draw on when they apply later.
- **Quick capture:** `/jobfarming log "..."` files a new achievement or story into the right section with an id, asking a follow-up question if a fact is missing. Decided 2026-12-19 (#4): it saves first and then shows the entry, rather than waiting for an OK. If the user has no number, it is saved without one and listed as thin.
- The master CV uses the same template, renderer and tracing as the tailored CVs.
- **CV import:** Claude reads the user's CV file and writes the profile directly (lean option). The CV's text is saved to `data/profile/source/cv.txt`, and `jobfarming check-import` lists every fact in the profile that isn't in it, using the trace checker's fact rules (brought forward from future work after testing a real import).
- The profile shows its **thin entries** (entries lacking detail) with `/jobfarming thin`: a suggestion, never an error, since some work honestly has no number. When an output needs a fact the profile doesn't have, Claude asks the user for the missing fact instead of inventing it.

## Architecture
- **The LLM is Claude Code.** jobfarming makes no API calls of its own.
- **No user interface.** Everything runs inside a Claude Code session. Commands are the only interface, since users need Claude Code anyway.
- Files on disk are the only source of truth. Prompts live in Markdown files.
- Language: Python, for the parts that need code.
- Prerequisites: Claude Code and `uv`. One-command setup, `uv run setup`, installs dependencies and Chromium, creates `data/` from templates and runs a self-check. The README gives the setup steps and a basic check that everything works.
- User data lives in a gitignored data folder and is never committed.
- **The user clones the repo and runs Claude Code inside it.** The skill lives in `.claude/skills/`, and data lives in `data/`.
- **One command, `/jobfarming`.** It handles subcommands and plain language, and loads one prompt file per task.
- The profile is a `profile/` folder with one YAML file per section (`experience.yaml`, `stories.yaml`, `skills.yaml`, `preferences.yaml`, ...). Pydantic checks the format, and every entry has a stable `id`.

## Job intake (v1)
- The user pastes a job description or gives a URL for one posting.
- For a URL, a small Python fetcher calls the job system's public API when the URL belongs to one it knows (Greenhouse, Ashby, Lever, Recruitee, Teamtailor, Workable, SmartRecruiters, Workday, Breezy HR or Gem). Otherwise Claude fetches the page itself. If that fails, it asks the user to paste the text.
- Search preferences are set and updated by the user through Claude, before or during the job search.

## Per-job outputs
- **Every job added gets a fit report automatically.** If one already exists, it is reused. It contains:
  - a breakdown of the job's requirements against the profile, which the CV, interview prep and gap notes build on
  - a deal-breaker check
  - a verdict, **Go**, **Maybe** or **Skip**, with one sentence explaining why. No numeric score in v1.
- Outputs are snapshots: editing the profile doesn't regenerate them. Re-running an output overwrites it, with no version history.
- CV template: one page where possible, single column, standard section headings, no tables or images, so applicant-tracking systems can read it.
- **Only for jobs the user selects or shortlists** (by hand or by asking the agent):
  - a tailored CV
  - a cover letter
  - answers to application questions: common questions are generated, and the user pastes the specific ones
- The CV is generated only for jobs the user picks and asks for. One template.
- Output formats (no Markdown):
  - CV and cover letter: **PDF and HTML**
  - application answers: `.txt`, ready to copy. Decided on 2026-12-18 (#11): unlike a cover letter, an answer may cite the saved job description, because "Why this company?" needs something about the company. Such a line can't also cite the profile, so a fact about the job can't be mixed into one about the user. The check can't catch a line that cites only the description and still claims it as the user's ("I ran Kubernetes"): the prompt forbids it and the user is asked to read every answer.
  - fit report and interview prep: HTML
- PDFs are made with Playwright (Chromium). Decided on 2026-12-18 (#6): when Chromium is missing, the HTML is still written, the old PDF is removed so it can't be sent by mistake, and the user gets the command that fixes it. The page is printed offline with scripts off. Pages break between bullets, so a long role is split rather than moved whole to the next page.
- Each job gets its own folder, `data/jobs/<slug>/`, holding the job description, fit report, outputs and a small `state.yaml` (date, and which outputs exist). No shortlist flag in v1; it returns with discovery in v1.1.

## Trust and safety
- **Every generated line traces back to a profile entry.** This is a checked mechanism, not just a prompt rule.
- **Rewording is allowed, but facts are locked.** Every number, date, company, title and tool in a generated line must appear in the profile entries it cites.
- **When a line fails the check,** Claude rewrites it from the cited entries, up to 2 tries. A line that still fails is removed and listed in a "needs your input" note asking the user for the missing fact.
- **The import check** compares the profile's numbers, dates, names and addresses with the saved text of the imported CV (every saved CV, so an older one can back a fact). Known limits: it can't see a wrong lowercase word, or a date given to the wrong role; and for a PDF the saved text is Claude's own reading, so a misreading appears in both. The import prompt asks the user whenever a flagged fact or a role's dates are unclear, instead of changing an entry.
- Nothing is ever submitted, sent or delivered by the tool. It produces content; the user delivers it.
- **Privacy:** the profile leaves the machine only through the user's own Claude Code session. The job-system APIs receive only the job URL. The README says so.
- Basic protection against prompt injection in v1: job descriptions and pages are treated as untrusted, and tools are limited. Stricter security is future work.

## Interview prep: v1 covers the technical stage only
The technical stage means **questions about the job itself, for any profession**. A sales role gets questions like "what is a conversion rate" or "how do you open a cold call". An engineering role gets engineering questions.
- Guidelines
- What to prepare beforehand
- What to revise (already in the CV)
- What to learn (not in the CV)
- Mock interview questions, listed in the prep document
- Decided 2026-12-19 (#12): the prep document holds two kinds of text. A line about the user cites the profile and is trace-checked; advice about the interview, the job or the field is plain text, since no profile entry can back it, and the page says it wasn't checked. "What to learn" is every gap of the fit report, word for word, and nothing else: a gap nobody can study (travel, a degree) says how to answer honestly. `prep` refuses to run on a fit report that doesn't pass its check. A search filter changed since only prints a warning: the user may already have the interview. The page says the check covers numbers, dates and names only, and asks the user to read the lines about them.
- An interactive mock interview session in Claude Code, started by command. Afterwards Claude saves a summary to the job's folder (questions, what went well, what to fix) and, with the user's OK, adds strong answers to the story bank. Decided 2026-12-19 (#13): each session keeps its own dated file, unlike other outputs, because a session can't be made again. It is saved after every answer, so one that is interrupted is not lost. A better answer is checked before the user sees it, and may not use a fact the user only said in the session: that has to go into the profile first.

## Porting from career-ops (decided 2026-12-15)
jobfarming takes over the job-search engine of career-ops (an open-source Node project, MIT licence), one slice at a time, so the maintainer's live search keeps running on career-ops until slice 6 is done. jobfarming's ideas and rules stay; career-ops supplies proven design and techniques, rewritten in Python.
- **Rules for every slice:** one issue per slice, built test-first at an agreed seam; files on disk only; Claude Code is the only LLM (no model calls from Python); the CLI stays thin; every failure carries its fix; user data is never overwritten; job pages are untrusted; HTTP through the standard library unless a slice proves it needs more. Where logic is translated closely, `THIRD_PARTY_NOTICES.md` carries career-ops' MIT copyright line.
- **Slices, in order:**
  1. Fetch a job by URL from Greenhouse, Ashby and Lever (#8).
  2. Is the posting still open? A liveness check, recorded in the job's `state.yaml` (#33).
  3. Application tracker: a status (Evaluated, Applied, Responded, Assessment, Interview, Offer, Hired, Rejected, Discarded) and a dated history in each job's `state.yaml`, and a one-line-per-job list. No separate tracker file and no board (#34). Responded, Assessment and Hired were added on 2026-12-15 so a career-ops tracker imports without losing a stage (#37); career-ops' SKIP imports as Discarded, since the Skip verdict already says the job doesn't fit.
  4. Search filters in preferences: title keywords, maximum years required, blocked companies with reasons, remote regions. Applied as a deal-breaker check before the fit report (#35). Decided 2026-12-16: a blocked company or a clear years requirement over the limit forces Skip, and `fit` refuses a report that doesn't list it. A title without the keywords is only a warning in a fit report (the user chose the job); the discovery scan (#36) will use it to skip. Remote regions need judgment, so Claude weighs them as a deal-breaker like `locations`. The years parser is a close translation of career-ops' English rules; its Chinese rules are not ported. Decided 2026-12-17, after review: where career-ops would force a Skip that the user can't overrule, jobfarming leans to letting the job through, because a wrong Skip costs a real job. So it also reads "5+ years of Python" and "experience in SQL" (a named skill) as skill-only, and "Globex has 12 years" as not about the candidate. A blocked company matches whatever its case, accents, spacing, punctuation or legal suffix; a title keyword matches at the start of a word. A figure in words like "a decade" is not read yet.
  5. Discovery scan of tracked company boards (Greenhouse, Ashby and Lever first), into a pipeline file. Nothing becomes a job until the user picks it (#36). Decided 2026-12-17: `add-company` reads a board before saving it to `data/companies.yaml` (which the user can also edit). A scan reads each board in one request (Greenhouse with descriptions), waits a second between requests to the same job system, and applies every search filter, the years one included; in a scan a title without the keywords is skipped too. A rejected posting is kept in `data/pipeline.yaml` marked skipped, with its reason, so it isn't offered again; a posting already in the pipeline or saved as a job is never added twice. Claude picks the best matches from titles and locations only, and the user chooses which to add with `add-job`. Location and posting-age filters are left to Claude's summary for now. After review and user testing: a posting's link is built on its own board from its id, never taken from the board's answer; board text is kept to one plain line; a whole board may be up to 100 MB and take 3 minutes. Decided 2026-12-19: a scan also checks the postings found earlier that are still on their board against the filters as they are now, and updates their result, because a filter added after the first scan did nothing for what that scan had found. One no longer listed, saved as a job, or whose result the user changed by hand (skipped with no reason or their own, or passed with the skip reason still there) is left alone. Deferred: a `doctor` check of `companies.yaml`, and Greenhouse's EU boards, which are read through the same API as the others (unverified).
     - Five more systems, decided 2026-12-18 (#48): Recruitee, Teamtailor, Workable, SmartRecruiters and Workday, each through its public API only (no account, browser or scraping), in all four places: add by link, `check-open`, `add-company` and `scan`. Their APIs were checked against live boards that day. A board that comes in pages is read up to 50 of them, a second apart; on Workday 5 (the newest 100 postings), 20 seconds apart, because its bot check refuses an honest client that asks more often, and jobfarming never poses as a browser as career-ops does. After many requests it can refuse every Workday site for a while: the user is told to try later, and a job can always be pasted. The scan says when postings were left unread; a job system that answers "too many requests" is asked again after 10 and then 30 seconds; splitting a Workday board past its count limit of 2,000, as career-ops does, is not ported. "Closed" needs a certain answer: Recruitee and Workable no longer having the posting, SmartRecruiters marking it inactive, Workday saying it is gone or withdrawn, Teamtailor neither listing it nor having its page. SmartRecruiters and Workday boards give no descriptions, and asking for each posting would be thousands of requests, so the years filter applies there when a job is added. A SmartRecruiters company with no jobs isn't tracked, because its API answers the same for one that doesn't exist. A careers page on the company's own domain isn't recognised: nothing in its address says which system it is.
  6. A one-time import of an existing career-ops tracker into job folders, never overwriting a job (#37). Decided on 2026-12-17: the history is one dated entry for each status change in career-ops' `status-log.tsv`, replayed as career-ops does (a change to `-` takes back the last one, a `correction` redates it), starting from the status the job first left on the tracker's date (or one entry on that date when the ledger has none). The tracker's status has the last word: one the ledger doesn't record comes last, dated the last day career-ops records, never the import day. A status career-ops doesn't have keeps the ledger's last one, or is Evaluated, its text kept in the note. A row with no posting text is imported with an empty description and a note. The posting text is the report's archived section, which runs to its Machine Summary since a posting may have headings, or the `jds/` file it points to. A job already saved, by the same posting link or the same company and role (unless both links name different postings), is skipped and never changed, not even to add its link; if its status differs from career-ops', the skip says how to match it. A job the import can't finish saving is removed, so a second import completes it. Files that aren't UTF-8 text, a PDF capture, and links that leave the career-ops folder are never read as posting text.
- Slices 1 to 3 may interleave with the remaining v1 issues; 4 to 6 come after v1.
- **Not ported:** numeric fit scores from free models (Go, Maybe or Skip stays), OpenRouter and other model providers, translations, plugins, the dashboard, LaTeX, and career-ops' scanner as a whole (only its core loop).

## Leaving career-ops (decided 2026-12-21, #61)
The maintainer's search moves to jobfarming and career-ops is then removed. Phase 1 is what that search needs: career-ops' tracked companies and inbox (#55), three more job systems it uses (#56), the user's own writing rules (#57), the CVs already sent and the evaluation reports (#58), remote job boards that list many companies (#59), then the cut-over (#60). Phase 2 brings over the rest of career-ops' features one issue each (outreach, follow-ups, replies, company research, later interview stages, the offer stage, ranking, insights across the search, board discovery, LinkedIn alerts, an ATS check, and possibly a form-filling assistant). Still not brought over: other AI providers and batch workers, translations, plugins, the dashboard, LaTeX, Docker, and job sites read by scraping.
- Decided 2026-12-21 (#55): the import tracks companies without reading their boards again (career-ops already reads them), and puts the inbox's postings in the pipeline checked by the search filters as they are then. career-ops' title filter is printed, never copied: search filters are the user's settings.
- Decided 2026-12-21 (#56): Breezy HR and Gem, in all four places, from career-ops' tracked companies. Gem through its public job board API (`api.gem.com/job_board/v0`). Breezy HR's board through its public `/json` list; that list has no posting text, so a posting is read from its own page on the company's `breezy.hr` subdomain (one request, by the posting's id alone), taking only the page's title, its facts and its description block: the one exception to "public API only", since Breezy has no other public source of the text. Greenhouse EU boards (`job-boards.eu.greenhouse.io`) were already read: Greenhouse serves them from its usual API, as career-ops does, and the EU API address #56 named doesn't exist.
- Decided 2026-12-21 (#57): the user's own writing rules are `writing_rules` in preferences.yaml, one line of plain text each, followed by the cv, master-cv, cover and answers prompts. A rule never adds a fact, and a rule that can't be kept is named at hand-over. They are saved through `log` (`{"writing_rule": ...}`), which adds the line and keeps every other character of the file; `thin` never lists them, since they are optional. Not taken from career-ops automatically: its rules sit in free text among facts, so the user states them again.
- Decided 2026-12-21 (#58): the import copies each row's report into its job's folder as `career-ops-report.md`, and every file in career-ops' `output/applied/<Company>/` (PDFs, and the answers and notes kept there) into the job's `sent/` folder, also for jobs an earlier import saved: a saved job's own files are never changed, and nothing is copied over a file already there. A folder is for the company it is named after, or whose name starts with its words when they are at least two (`Plum Tree` for Plum Tree Group; a single word such as `Scale` could be another company, so it is listed with the job it may be for); when the company has several jobs, the one applied to. A folder that still matches none or several, a file that can't be copied, a file linking outside career-ops' folder, and the report of a row that wasn't imported or repeats a job are listed with where they are, never guessed or dropped. A copy that fails partway is removed, so the next import makes it again.
- Decided 2026-12-21 (#59): job feeds, sites listing postings from many companies, kept in `data/feeds.yaml` by name (`add-feed`, not `add-board`: a board is one company's). Remotive, Himalayas (its newest 100), RemoteOK, Jobicy, We Work Remotely and Working Nomads, each through its public API or RSS. Each posting keeps the feed's own link, as Remotive, RemoteOK and Jobicy ask, and says which feed it came from, since feeds' locations are often too broad; the add-job prompt looks for the employer's own posting first. A posting on a feed and on its company's board (the same company and role) is one entry, with the board's link. HN Who's Hiring is left for later: its postings are free text, not fields.
- Decided 2026-12-22 (#71): words and phrases no document may use (a client's name, a title the user doesn't use) are `never_use` in preferences.yaml, one line each, saved through `log` (`{"never_use": ...}`) as a writing rule is. Unlike a writing rule they are checked: `check_document` fails any line, heading, label or title of a CV, cover letter or application answer that uses one, matched whole, in any case, with any spacing or dash between its words, and as a plural or possessive, even when the cited entry holds it (the profile may keep saying Co-Founder; the CV may not). The profile itself is never invalid for holding one. The fit report, prep document and mock notes are not checked for them: only the user reads them, and they work from the profile's facts as written. A word in `never_use` is not a deal-breaker and backs no fit report reason.
- Decided 2026-12-22 (#72): `log` adds nothing for a writing rule or a word never to use that is already saved, even in another case or with other spacing, and says so (`[OK] ... is already in preferences.yaml`). `validate` counts list items from one (`` `bullets` item 2, `text` ``), and a rule or phrase written with an unquoted colon, which YAML reads as a key, says to put it in quotes. The places in a generated document's check (`sections[0].items[2]`, a fit report's `requirements[4]`) still count from zero: Claude reads them, to find the line in the JSON. A CV role's heading stays with its first bullet and the rest may go on the next page, so a short role at a page's foot no longer leaves the page part empty. A job is found by the start of its name or its words when only one job has them; otherwise the closest few, or those it could be, are listed one per line. Feed links lose their tracking parameters (`utm_*`, and `ref` or `source` without a digit), as a saved link's key already did. A board that answers 404 says that a tracked one is gone and how to stop tracking it.

## Deferred: revisit after v1 (IMPORTANT)
These were cut from v1 to keep it lean, but they are planned. Revisit them first.
- **Discovery (v1.1), pulled forward as slice 5 of the career-ops port (2026-12-15):**
  - Users add career-page links, and each link is validated before it is saved (can we actually extract jobs from it?). Saved links are reused in future scans.
  - Start with the Greenhouse, Ashby and Lever APIs only. Generic CSS-selector recipes for other career pages come later.
  - Scans run only when asked, with keyword filtering (title, location, posting age) by default.
  - A Claude triage of scan results runs only when asked.
  - Respect rate limits.
- **Shortlist flag and 0–100 fit score:** return with discovery, when many jobs need ranking. Use one overall judgment over the dimensions skills, experience level, domain, preferences fit and gaps or risks, with a default threshold of 70 (apply) and 50 (maybe).
- **Outreach drafts:** referral requests and a note to the hiring manager. Right after v1.
- **Per-department scoring weights:** cut as overkill for now. Reconsider only if overall scores prove unreliable.
- **Global install:** the skill installed globally, with data in a home folder such as `~/.jobfarming/`, so it works from any folder.

## Out of scope for now (future work)
- Interview stages other than technical: HR (workplace, hours, timing, logistics), hiring manager, behavioural, final.
- Profile improvement: guided prompts to add more detail and write stories.
- Scheduled scans.
- A pipeline board (application tracking itself is now planned: slice 3 of the career-ops port).
- A localhost page or other user interface.
- Cross-platform polish.
- Stricter security against prompt injection.
- Languages other than English.

## Development tooling (not a feature)
- A small set of test cases for the prompts (sample jobs and profiles with expected results), run whenever the prompts change.
