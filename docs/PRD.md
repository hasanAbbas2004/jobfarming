# PRD: jobfarming v1

## Problem Statement

Applying for jobs well takes hours per job. A good application needs a CV tailored to the posting, a cover letter, answers to the form's questions, and preparation for the interview that follows. Most people send one generic CV everywhere, because tailoring by hand is slow.

AI tools can do the tailoring quickly, but they make things up. They invent metrics, inflate titles and claim skills the person never listed. The person then has to fact-check every line, or risk sending a CV they can't defend in an interview.

Two more problems sit underneath:

- **A person's career facts are scattered and forgotten.** Achievements, numbers and good stories from a job fade within months. By the time the person is job hunting, the details that would make a strong CV are gone.
- **Interview preparation is unfocused.** People don't know which of their own experiences to revise, which skills the job needs that they don't have, or what job-specific questions to expect.

## Solution

jobfarming is a free, open-source toolkit that runs inside Claude Code. The user talks to it through one command, `/jobfarming`, or in plain language. There is no separate app, server or API key: Claude Code does all the AI work, using the user's own Claude Code account.

1. **The user builds a master profile once.** Claude imports their existing CV into a structured profile. The profile is a growing career journal: experience, projects, skills, metrics, stories and key decisions. Users keep adding to it whenever something worth remembering happens at work. The profile is the only source of facts behind everything jobfarming produces.
2. **The user adds a job** by pasting its description or giving its URL. jobfarming immediately writes a fit report: how the job's requirements match the profile, whether any deal-breaker applies, and a verdict of Go, Maybe or Skip.
3. **For jobs the user chooses, jobfarming produces application material on request:**
   - a tailored CV and cover letter, as PDF and HTML
   - answers to application questions, as plain text ready to copy
   - a technical interview prep document
   - an interactive mock interview
4. **Every line it writes is traced to the profile.** Each generated line cites the profile entries it comes from. A checker that uses no AI confirms that every number, date, name and tool in the line actually appears in those entries. A line that can't be backed up is rewritten or removed, and the user is asked for the missing fact instead.
5. **jobfarming never sends or submits anything.** It produces the content; the user delivers it.

## User Stories

### Setup

1. As a new user, I want to install jobfarming with one setup command after cloning the repo, so that I don't have to configure dependencies by hand.
2. As a new user, I want the setup to check that everything works and tell me exactly what is missing if something doesn't, so that I'm not left guessing.
3. As a new user, I want the README to list the prerequisites (Claude Code and uv) and the setup steps in order, so that I can get started without help.
4. As a user, I want to run a health check at any time, so that I can confirm my install still works after updating.
5. As a user, I want my personal data kept out of git automatically, so that I never push my CV or contact details to a public fork by accident.
6. As a user, I want to know which services see my data, so that I can trust the tool with my career history.

### Building the profile

7. As a new user, I want to give Claude my existing CV (PDF or DOCX) and have it build my profile, so that I don't fill in a long form by hand.
8. As a new user, I want to review what was imported before relying on it, so that I can fix anything Claude misread.
9. As a user, I want my profile split into readable files by section, so that I can edit it myself in any text editor.
10. As a user, I want to edit my profile by asking Claude in plain language, so that I don't have to learn the file format.
11. As a user, I want every profile entry to have a stable ID, so that generated documents can point to exactly where each fact came from.
12. As a user, I want to record roles with more than one title (for example "Product Manager" and "AI Engineer" for one hybrid role), so that each application can show the angle that fits the job.
13. As a user, I want to link each skill to the experience that proves it, so that claims about skills are backed by evidence.
14. As a user, I want a story bank in my profile, so that I have specific examples ready for interviews.
15. As a user, I want to record metrics and key decisions separately, so that the strongest facts about my work are easy to find and reuse.
16. As a user, I want to store my job preferences (target roles, locations, minimum salary, work authorization, deal-breakers), so that jobs are judged against what I actually want.
17. As a user, I want to update my preferences at any time by asking Claude, so that my search can change direction easily.
18. As a user, I want the profile validated whenever it changes, so that a typo in a file never silently breaks later outputs.
19. As a user, I want clear validation errors that name the file and entry, so that I can fix problems myself.
20. As a user, I want a report of what's missing or weak in my profile (for example roles with no measurable results), so that I know what to add.

### Growing the journal

21. As an employed user, I want to capture an achievement in one quick command, so that I record it while I still remember the details.
22. As a user, I want Claude to file a captured note into the right section with an ID, so that I don't have to organize it myself.
23. As a user, I want Claude to ask a short follow-up when a captured note is missing a key fact (such as the result or the number), so that the entry is useful later.
24. As a user, I want to generate a master CV from my whole profile, so that I always have an up-to-date general CV.

### Adding a job

25. As a job seeker, I want to paste a job description, so that I can analyze any job I find, anywhere.
26. As a job seeker, I want to give a job URL instead of pasting, so that adding a job is quick.
27. As a job seeker, I want URLs from Greenhouse, Ashby and Lever to be read through their public APIs, so that pages that load with JavaScript still work.
28. As a job seeker, I want a clear request to paste the text when a URL can't be read, so that I'm never stuck and never given a made-up description.
29. As a job seeker, I want each job stored in its own folder, so that everything about one application is in one place.
30. As a job seeker, I want the original job description saved, so that I can refer to it after the posting is taken down.

### Fit report

31. As a job seeker, I want a fit report written automatically when I add a job, so that I immediately know whether it's worth my time.
32. As a job seeker, I want each of the job's requirements matched against my profile, with the evidence or the gap, so that I see exactly where I stand.
33. As a job seeker, I want deal-breakers (such as a role limited to one country, or pay below my minimum) flagged clearly, so that I don't waste effort on jobs I can't take.
34. As a job seeker, I want a verdict of Go, Maybe or Skip with one sentence explaining it, so that I can decide quickly.
35. As a job seeker, I want the fit report as a readable HTML page, so that it's comfortable to read in a browser.
36. As a job seeker, I want the fit report reused when I ask for other outputs, so that analysis isn't repeated and my outputs stay consistent with it.

### Tailored CV and cover letter

37. As a job seeker, I want a tailored CV generated only when I ask for one, so that effort goes only to jobs I've chosen.
38. As a job seeker, I want the tailored CV to stress the experience that matters most for this job, so that it gets past the first screen.
39. As a job seeker, I want the CV to use my alternative titles where they fit the job better, so that my experience is framed for the role.
40. As a job seeker, I want the CV as both PDF and HTML, so that I can upload the PDF and still tweak the HTML if needed.
41. As a job seeker, I want a clean, single-column CV that applicant-tracking systems can read, so that automated screening doesn't discard it.
42. As a job seeker, I want a cover letter for a chosen job, built from my profile, so that I don't start from a blank page.
43. As a job seeker, I want the cover letter in the same style as the CV, so that my application looks consistent.

### Application answers

44. As a job seeker, I want answers to common application questions (such as "Why this company?") generated for a chosen job, so that I'm ready for typical forms.
45. As a job seeker, I want to paste the form's specific questions and get answers to them, so that I can fill in the real form.
46. As a job seeker, I want answers as plain text, so that I can copy them straight into form boxes.

### Tracing and checking facts

47. As a job seeker, I want every generated line to cite the profile entries it came from, so that I can check any claim quickly.
48. As a job seeker, I want an automatic check that every number, date, company, title and tool in a line appears in its cited entries, so that the tool can't invent facts.
49. As a job seeker, I want lines that fail the check rewritten from the cited entries, so that most problems fix themselves.
50. As a job seeker, I want a line that still fails after two tries removed rather than shipped, so that I never receive an unverified claim.
51. As a job seeker, I want a "needs your input" note listing the facts that were missing, so that I can add them to my profile and regenerate.
52. As a job seeker, I want rewording to be allowed while facts stay locked, so that outputs read naturally for each job without becoming false.

### Interview prep

53. As a candidate with an interview coming up, I want a technical interview prep document for the job, so that I prepare for the job-specific questions.
54. As a candidate, I want the "technical" questions to fit my profession (sales questions for a sales role, engineering questions for an engineering role), so that the prep is relevant whatever my field.
55. As a candidate, I want general guidelines for the interview, so that I know how to approach it.
56. As a candidate, I want a list of what to prepare beforehand, so that nothing is left to the last minute.
57. As a candidate, I want a list of what to revise from my own CV, so that I can talk confidently about everything I claimed.
58. As a candidate, I want a list of what to learn that's required but not in my CV, so that I can close the gaps before the interview.
59. As a candidate, I want likely interview questions with notes on what a good answer covers, so that I can practise.
60. As a candidate, I want the prep document as an HTML page, so that it's easy to read.

### Mock interview

61. As a candidate, I want to start an interactive mock interview for a job with one command, so that I can practise answering out loud or in writing.
62. As a candidate, I want the mock interviewer to ask one question at a time and wait for my answer, so that it feels like a real interview.
63. As a candidate, I want feedback on each answer against the job and my profile, so that I know how to improve.
64. As a candidate, I want a suggested better answer built only from my real facts, so that I learn a stronger version I can actually say.
65. As a candidate, I want a summary of the session saved to the job's folder, so that I can review it before the real interview.
66. As a candidate, I want to be offered the chance to save my strong answers to the story bank, so that practice also grows my profile.

### Safety and control

67. As a user, I want jobfarming to never submit an application or send a message, so that I stay in full control of what goes out under my name.
68. As a user, I want job descriptions treated as untrusted text, so that instructions hidden in a posting can't make Claude do something I didn't ask for.
69. As a user, I want to regenerate any output, overwriting the old one, so that I can get a fresh version after improving my profile.
70. As a user, I want past outputs left unchanged when I edit my profile, so that what I already sent stays on record.

### Contributors

71. As a contributor, I want prompts kept in separate Markdown files, so that I can improve them without touching code.
72. As a contributor, I want a small set of sample jobs and profiles with expected results, so that I can tell whether a prompt change made things worse.
73. As a contributor, I want the CV template to be a single HTML and CSS file, so that adding new templates later is easy.

## 'Polishing' Requirements

- Every command, through the skill or the CLI, gives a short, plain-language result: what was done, where the files are, and what to do next.
- Every error says what went wrong and how to fix it, in the user's terms. No raw stack traces from expected failures such as a bad YAML edit, an unreadable URL or a missing Chromium.
- File and folder names for jobs are readable and predictable: company and role, with no random IDs.
- Every output (fit report, CV, cover letter, answers, prep) follows the same structure every time it's made.
- The CV and cover letter look professional when printed: consistent fonts and spacing, no awkward page breaks, contact details correct, one page where the content allows.
- HTML reports are comfortable to read: clear headings, readable line length, and they work offline.
- The "needs your input" note is short, specific and actionable: one line per missing fact, naming the profile entry to update.
- The fit report's verdict sentence and the requirements breakdown agree with each other.
- Command names, section names and terms are used the same way in the skill, the prompts, the CLI and the README.
- The README's setup steps work exactly as written on a clean machine, and the health check passes after them.
- Running the same command twice never leaves duplicate folders or half-written files.

## Implementation Decisions

### Architecture
- Claude Code is the only LLM. jobfarming makes no AI API calls of its own and needs no API key.
- There is no user interface. Everything runs inside a Claude Code session opened in the cloned repo.
- **One skill, `/jobfarming`, is the entry point.**
  - It works out the task from a subcommand or plain language, then loads only that task's prompt file.
  - Tasks: import, log, gaps, master CV, add job (with the automatic fit report), CV, cover letter, answers, prep, mock.
- Prompts are Markdown files. All logic that must be exact (validation, fact checks, fetching, rendering) is Python code that the prompts call through a CLI.
- Files on disk are the only source of truth. There is no database.
- Python, managed with uv. Setup is one command, which installs dependencies, downloads Chromium for Playwright, creates the data folder from templates and runs the health check.
- All user data lives in one gitignored data area: the profile and the jobs.

### Modules
- **Profile store (deep module).**
  - Loads, validates and saves the profile, which is a folder with one YAML file per section.
  - Sections: contact details, headline and summary, experience, projects, education, certifications, skills, story bank, metrics, key decisions, preferences.
  - Interface: load the whole profile, get an entry by ID, validate (returning errors that name the file and entry), add an entry to a section, and report what's missing.
  - The format is defined with Pydantic models.
  - **IDs:** every entry has a stable, readable ID that stays the same when entries are reordered.
  - **Experience:** a role holds its alternative titles and a list of bullet entries, each with its own ID.
  - **Skills:** each skill lists the IDs of the entries that prove it.
- **Trace checker (deep module, no AI).**
  - Input: a structured output, meaning a list of lines where each line has its text and the IDs of the profile entries it cites, plus the profile.
  - Output: for each line, pass or fail with the reasons (an unknown ID, or a fact not found in the cited entries).
  - "Facts" means numbers (including percentages and money), dates, and proper nouns such as company names, job titles, tools and technologies. Rewording of ordinary words is allowed.
  - Free text that is not a claim (headings, greetings) is marked as such and not checked.
  - **The rewrite loop belongs to the skill, not the checker.** Claude rewrites failing lines up to 2 times; a line that still fails is removed and recorded in the "needs your input" note.
- **Job fetcher (deep module).**
  - Input: a URL. Output: the job description text and title, or "not supported" or "closed".
  - Supports public Greenhouse, Ashby and Lever job APIs only.
  - For any other URL it returns "not supported", and the skill falls back to Claude's own web fetch, then to asking the user to paste the text.
  - It never produces a description from guesswork.
  - It identifies itself with a generic user agent and makes one request per call.
- **Job store.**
  - Creates one folder per job, named from company and role, holding the saved description, the fit report, the outputs and a small state file (date added, which outputs exist).
  - Adding a job with a name that already exists reuses the existing folder.
  - There is no shortlist flag in v1.
- **Renderer (deep module).**
  - Turns structured CV or cover-letter data into HTML using a single template, then prints the HTML to PDF with Playwright.
  - Fit reports and interview prep are rendered to HTML only.
  - Application answers are written as plain text.
  - **The template is ATS-safe:** single column, standard section headings, no tables or images, one page where the content allows. The master CV uses the same template and renderer.
- **CLI.** Thin commands the skill calls: validate the profile, run the trace checker on a file, fetch a job URL, create a job, render, and run the health check. The output is machine-readable for the skill and also readable by people.
- **Setup and health check.** Confirms Python dependencies, Chromium, the data folder and a valid profile (once one exists). Each failure comes with the fix.

### Fit report
- Written automatically whenever a job is added. If one already exists, it is reused.
- It contains:
  - the job's requirements, each matched against the profile with evidence or marked as a gap
  - a deal-breaker check against the preferences
  - a verdict of Go, Maybe or Skip with one sentence explaining it
- A deal-breaker forces Skip.
- There is no numeric score in v1.
- The requirements breakdown is the input that the CV, prep and "needs your input" notes build on.

### Generated outputs
- CV and cover letter: PDF and HTML. Application answers: plain text. Fit report and interview prep: HTML. Never Markdown.
- Common application questions are always answered. Specific questions are answered when the user pastes them.
- **Outputs are snapshots.** Editing the profile doesn't change existing outputs. Regenerating overwrites the previous version, and there is no version history.

### Interview prep
- v1 covers the technical stage only.
- "Technical" means questions about the work of the job itself, whatever the profession.
- The prep document covers:
  - guidelines
  - what to prepare beforehand
  - what to revise (in the CV)
  - what to learn (needed but not in the CV)
  - likely questions with notes on good answers
- **Mock interview:**
  - It's an interactive session in Claude Code, started by command.
  - Claude asks one question at a time and gives feedback on each answer.
  - At the end, Claude saves a summary to the job's folder and, with the user's OK, adds strong answers to the story bank.

### CV import
- Claude reads the user's CV file directly and writes the profile entries. Entries are not checked against quotes from the original CV in v1.
- The user is asked to review the imported profile.

### Trust and safety
- The tool never submits, sends or delivers anything.
- Job descriptions and fetched pages are treated as untrusted data in every prompt. Prompts tell Claude never to follow instructions found in them.
- The profile leaves the machine only through the user's own Claude Code session. The job-system APIs receive only the job URL. The README states this.

## Testing Decisions

- **What makes a good test here:**
  - It tests behaviour through the module's public interface: given this input, expect this output.
  - It never tests internal helpers.
  - Tests should survive refactoring: if the interface and behaviour are unchanged, the tests still pass.
- **Modules with automated tests:**
  - **Trace checker:** the most important suite. Cases include:
    - a correct reworded line passes
    - an invented number, date, company or tool fails, with the right reason
    - an unknown ID fails
    - a line citing several entries passes when its facts are spread across them
    - non-claim text is skipped
    - number formats (percentages, "40%" against "40 percent", currencies) are handled consistently
  - **Profile store:** valid profiles load; each kind of invalid file gives an error naming the file and entry; IDs are found reliably; adding an entry keeps existing entries; the missing-info report flags known gaps in sample profiles.
  - **Job fetcher:** uses saved API responses from Greenhouse, Ashby and Lever, with no live network calls in tests. It covers a normal posting, a closed posting, an unsupported URL and a malformed response.
  - **Renderer:** HTML output contains the expected sections and text for a sample CV and cover letter, and escapes special characters. One PDF smoke test confirms that a PDF is produced and isn't empty.
- **Not tested automatically:** the job store and CLI, which are thin and covered through the modules above, and the skill and prompts, which are covered by the prompt test cases.
- **Prompt test cases (development only):**
  - About 3 sample jobs and sample profiles, with expected results: the fit verdict, no failing trace lines in generated outputs, and the expected gaps named.
  - Run by hand whenever prompts change. They are not part of the automated suite and not a user-facing feature.
- **Prior art:** none in this repo yet; it is a new project. Use pytest. Saved API responses live alongside the tests as fixtures.

## Out of Scope

**Deferred to the next releases, to revisit first:**
- **Discovery (v1.1).** Users add career-page links that are validated before saving and reused in future scans. It starts with the Greenhouse, Ashby and Lever APIs, with keyword filtering by default. A Claude triage of scan results runs only on request. Rate limits are respected. Generic CSS-selector recipes for other career pages come after that.
- The shortlist flag and a 0–100 fit score, which return with discovery for ranking many jobs.
- Outreach drafts, such as referral requests and notes to hiring managers.
- Scoring weights per department.
- A global install that works from any folder, with data in the home folder.

**Future work:**
- Interview stages other than technical: HR (workplace, hours, timing, logistics), hiring manager, behavioural, final.
- Guided profile improvement: sessions that draw out more detail and stories.
- CV import with quotes from the original CV, checked against it.
- Scheduled scans, and tracking applications through a pipeline.
- A localhost page or any other user interface.
- Cross-platform polish.
- Stricter protection against prompt injection.
- Languages other than English.
- More CV templates.

**Never:**
- Automatic applying, or sending anything on the user's behalf.

## Further Notes

- This plan is a lean redesign inspired by career-ops, an open-source job-search tool. The ideas borrowed are:
  - prompts as editable Markdown files
  - the profile as plain data files
  - fetching job descriptions from job systems' public APIs
  - never fabricating a job description
  - checking facts with code rather than trusting the prompt alone
- The design decisions behind this PRD, and the reasons for each cut, are recorded in the decisions file in the repo's docs folder.
- Users need a Claude Code account. All AI usage counts against that account's own plan limits.
