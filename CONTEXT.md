# jobfarming

jobfarming turns one person's career history into application material for specific jobs, without ever inventing a fact about them.

## Language

### The profile

**Profile**:
Everything jobfarming knows about the user's career and what they want next. It is the only source of facts for every output.
_Avoid_: master profile, career journal, CV (the profile is not a CV)

**Section**:
One part of the profile that holds entries of one kind, such as experience, skills or preferences.

**Entry**:
One fact-bearing item in a section, such as a role, a bullet or a skill, with its own entry ID.
_Avoid_: item, record, node

**Entry ID**:
The stable, readable name of an entry, used by outputs to cite it. It doesn't change when entries are reordered.

**Role**:
One position the user held at one organization over one period, with the bullets describing it.
_Avoid_: job (a job is something the user applies to), position, experience

**Alternative title**:
A second honest title for one role, used when it fits a job better, such as "Product Manager" or "AI Engineer" for one hybrid role.

**Bullet**:
One statement of what the user did in a role. Metrics are facts inside a bullet's text, not separate entries.
_Avoid_: achievement, metric entry, line (a line belongs to an output)

**Story**:
A longer account of one situation in a role: what happened, what the user did and the result. Used for interviews and application answers.
_Avoid_: STAR, anecdote, example

**Key decision**:
A story whose point is a choice the user made and why.
_Avoid_: decision (alone)

**Thin entry**:
An entry that lacks detail worth having, such as a role with no measurable results or a skill with no proof.
_Avoid_: gap (a gap is about a job), weak spot, missing info

**Proof**:
The entries a skill points to as evidence that the user has it.
_Avoid_: evidence (reserved for the fit report)

**Preferences**:
What the user wants from a job: target roles, locations, minimum salary, work authorization and deal-breakers.
_Avoid_: settings, filters

**Deal-breaker**:
A preference that, when a job violates it, makes the job a Skip regardless of anything else.

**Log**:
Quickly capturing something that just happened at work as a new entry.
_Avoid_: note, capture, journal entry

**Import**:
Building the profile from a CV the user already has.

### Jobs

**Job**:
One opening the user is considering, identified by its job description.
_Avoid_: offer, listing, role (a role is in the user's past); posting, except as below

**Posting**:
A job's page on a job system (such as Greenhouse, Lever or Workday), as that system serves it. Used when the job system itself is meant ("Greenhouse has no posting at this link"), and for what a scan finds, which isn't a job until the user adds it; otherwise say job.

**Job description**:
The employer's text describing a job, saved exactly as received. It is untrusted.
_Avoid_: JD (in user-facing text), ad

**Requirement**:
One thing a job description asks of candidates.

**Fit report**:
The analysis of one job against the profile: each requirement with its evidence or marked as a gap, the deal-breaker check and the verdict.
_Avoid_: evaluation, score, report (alone)

**Evidence**:
The entries that show the user meets a requirement.

**Gap**:
A requirement the profile shows no evidence for. Gaps become the prep document's "what to learn".
_Avoid_: unmet requirement, missing skill, weakness

**Search filter**:
A rule in the user's preferences checked before a job's fit is judged: blocked companies and a maximum of years required (either forces Skip), title keywords (a warning; in a scan, a posting is skipped) and remote regions (weighed like locations).
_Avoid_: blacklist, screen

**Tracked company**:
A company whose board the user follows, saved with its name and board link.
_Avoid_: watchlist, target company

**Board**:
A company's list of open postings on one job system.
_Avoid_: careers page (the company's own site, which may link to its board), job board site

**Job feed**:
A site that lists postings from many companies (Remotive, We Work Remotely), which a scan reads after the tracked companies' boards. Its locations are its own, often broader than the employer's.
_Avoid_: aggregator, job board site

**Scan**:
One read of every tracked company's board and every tracked job feed, run only when the user asks, that adds the postings not seen before to the pipeline.
_Avoid_: crawl, search, discovery (the feature, not one run)

**Pipeline**:
The postings that scans have found, each marked passed or skipped by the search filters, from which the user picks the ones to add as jobs.
_Avoid_: shortlist, queue, inbox

**Verdict**:
The fit report's conclusion, one of Go, Maybe or Skip, with one sentence explaining it.
_Avoid_: score, rating, decision

**Status**:
Where the user's application to a job stands, one of Evaluated, Applied, Responded (the company replied, before any interview), Assessment (an online test or screening), Interview, Offer, Hired (the user accepted an offer), Rejected (the company said no) or Discarded (the user dropped the job). The user reports it; jobfarming records it. A job saved before statuses existed counts as Evaluated if it has a fit report.
_Avoid_: stage, state, pipeline (that is the discovery scan's list); SKIP (career-ops' word: a Skip verdict, then Discarded)

**History**:
A job's dated list of status changes, each with an optional note in the user's words.
_Avoid_: log (the log is the user's career journal), timeline

### Outputs

**Output**:
Anything jobfarming writes for one job or for the profile as a whole: master CV, tailored CV, cover letter, application answers, prep document, mock summary.
_Avoid_: artifact, deliverable, document (alone)

**Master CV**:
A CV built from the whole profile, not tailored to any job.

**Tailored CV**:
A CV built for one job, stressing what that job's fit report found most relevant.

**Application answers**:
Answers to the questions on a job's application form: common ones always, plus any the user pastes.

**Technical stage**:
The interview stage about the work of the job itself, in whatever profession the job is.
_Avoid_: technical round, technical interview (alone), coding interview

**Prep document**:
The output that prepares the user for a job's technical stage.
_Avoid_: interview guide, study plan

**Mock interview**:
An interactive practice session for a job's technical stage, ending in a mock summary.
_Avoid_: practice session, simulation

**Mock summary**:
The output of one mock interview: each question with the user's answer, what went well, what to fix and, where the profile backs one, a better answer.
_Avoid_: transcript, scorecard

### The app

**App**:
The localhost app started with `uv run jobfarming app`, working on the same `data/` as the chat. It is one of two ways to use jobfarming; the `/jobfarming` skill is the other.
_Avoid_: dashboard, UI (too broad), web app (it never leaves the user's machine)

**Task**:
One background run of the user's Claude Code for judgment work (reading a CV, writing a master CV), kept as a folder in `data/app/tasks/` with its status: waiting, running, needs you, done, failed or stopped.
_Avoid_: job (a job is a posting the user saved), run (one task may take two runs when it asks questions)

**App mode**:
How a prompt behaves when run by the app instead of in the chat: where it would ask the user, it writes the question to its task's folder and stops, and continues once the answers are there.
_Avoid_: headless mode (Claude Code's name for how it is started, not how the prompt behaves)

**Onboarding**:
The app's first-run flow that builds the profile: start, upload CV, questions, review, skills, preferences, done.
_Avoid_: setup (that is `jobfarming setup`), wizard

**Dismissed**:
A posting in the pipeline the user marked "Not for me": hidden from the list, never deleted, and kept as dismissed by later scans.
_Avoid_: rejected (a status the company gives), discarded (a status for a saved job), deleted

### Trust

**Line**:
One unit of an output that can make a claim, with the entry IDs it cites.
_Avoid_: bullet (bullets are in the profile), sentence

**Citation**:
The entry IDs a line names as the source of its facts.
_Avoid_: reference, source, link

**Fact**:
A number, date or proper noun in a line, such as a company, title, tool or technology. Facts must appear in the cited entries.
_Avoid_: claim (a line makes a claim; facts are the checkable parts of it)

**Trace check**:
Confirming that every fact in a line appears in the entries it cites.
_Avoid_: fact check, verification, validation (validation is for the profile's format)

**Missing fact**:
A fact an output needs that no entry contains. jobfarming asks the user for it instead of writing it.
_Avoid_: gap, unknown, placeholder

**Deliver**:
What only the user does with an output: send, submit or upload it. jobfarming never delivers.
