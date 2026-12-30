# Profile format

Your profile lives in `data/profile/`, one YAML file per section. Every file is optional: add sections as you go. After editing by hand, ask Claude to check it (`/jobfarming validate`), which lists every problem with its file and entry.

## IDs

Every entry has an `id`. Outputs cite IDs to show where each fact came from, so:

- use lowercase letters, numbers and single hyphens: `wonka`, `wonka-signup`, `python`
- make each ID unique across the whole profile, not just its file
- don't change an ID once you've generated outputs that cite it

`data/profile/source/cv.txt` holds the text of the CV you imported (a later import adds `cv-2.txt`, and so on). `/jobfarming check-import` lists every number, date, name and address in your profile that isn't in any of those files: useful right after an import to catch anything copied wrong. Preferences and stories aren't checked, because you write them yourself. Facts you add yourself to other sections will show up too, and that's fine.

What it can't catch: a wrong ordinary lowercase word (only numbers, dates, names and addresses are compared), and a date that is in the CV but given to the wrong role. For a PDF, the saved text is Claude's own reading of it, so a misreading would be in both.

Dates are `YYYY-MM`, like `2024-03`. If you only know the year, write just the year, like `2024`. An end date can also be `present`. `validate` reports an end date before its start date, and a role that starts in the future.

## Sections with entries

Each of these files is a list. Every entry starts with `- id:`.

### `summary.yaml`
Short statements about you, such as a headline and a summary.
```yaml
- id: headline
  text: Product manager who ships AI products end to end
```

### `experience.yaml`
One entry per position. If you held several positions at one organization, each with its own dates, make each its own entry. `titles` is for other names of the same position: the first is your main title, and the others are used when they fit a job better. Put metrics in the bullet text.
```yaml
- id: wonka
  organization: Wonka Labs
  url: https://wonka.example                 # optional
  location: Leeds, UK (remote)   # optional
  start: 2024-03
  end: present
  titles: [Product Manager, Product Owner]
  bullets:
    - id: wonka-signup
      text: Cut onboarding time 40% by redesigning signup
```

### `projects.yaml`
```yaml
- id: resume-bot
  name: Resume Bot
  url: https://github.com/you/resume-bot   # optional
  start: 2023-06                           # optional
  end: 2023-09                             # optional
  bullets:
    - id: resume-bot-users
      text: Grew to 2,000 weekly users in three months
```

### `education.yaml`
```yaml
- id: riverside
  institution: Riverside University
  location: Leeds, UK   # optional
  degree: BSc Computer Science
  start: 2019       # optional: just the year is fine
  end: 2023-06      # optional
  bullets: []       # optional: honours, thesis, ...
```

### `certifications.yaml`
```yaml
- id: aws-saa
  name: AWS Solutions Architect Associate
  issuer: Amazon Web Services   # optional
  date: 2024-01     # optional
```

### `languages.yaml`
```yaml
- id: english
  name: English
  level: Fluent
```

### `skills.yaml`
`proof` lists the IDs of the entries that show you have the skill. A comment line names a group of skills, as your CV groups them; a CV prints each group under its name.
```yaml
# Programming
- id: python
  name: Python
  proof: [wonka-signup, resume-bot-users]
```

### `stories.yaml`
Longer accounts for interviews and application answers. `kind` is `story`, or `key-decision` for a story about a choice you made and why. `role` optionally links the story to a role's ID.
```yaml
- id: signup-redesign
  kind: story
  role: wonka
  title: Redesigning signup
  situation: New users dropped off during a long signup.
  action: Cut the form to three fields and moved the rest after first use.
  result: Onboarding time fell 40%.
```

## Sections without entries

These are single blocks, not lists, and have no IDs.

### `contact.yaml`
```yaml
name: Your Name
email: you@example.com      # optional
phone: "+1 555 0100"        # optional; quote it
location: City, Country     # optional
links:                      # optional
  - {label: LinkedIn, url: https://linkedin.com/in/you}
```

### `preferences.yaml`
Used to judge each job. A job that hits a deal-breaker gets a Skip.
```yaml
target_roles: [Product Manager, AI Engineer]
locations: [Remote, Worldwide]
min_salary: {amount: 30000, currency: USD, period: year}   # period: year, month or hour
work_authorization: Citizen of Pakistan; needs sponsorship elsewhere
deal_breakers:
  - Roles limited to a country I can't work in
  - Pay below my minimum
# Search filters (all optional), checked by `jobfarming filters` before a job's fit is judged:
title_keywords: [product, program]   # a title with none of these gets a warning in a fit report, and is skipped by a scan; each matches at the start of a word, so `AI` isn't in "Retail"
max_years_required: 3                # a job that clearly requires more years than this gets a Skip: one asking for 4+ is over 3, one asking for 3+ or 3-5 isn't (set 2 to skip 3+)
blocked_companies:                   # a job from one of these gets a Skip (case, accents, spaces, punctuation and a suffix like Inc or Technologies don't matter)
  - {name: Initech, reason: Interviewed in 2025; the process was a mess}
remote_regions: [Worldwide, EMEA, Pakistan]   # where a remote job must be open to: one limited to a region not listed here is a deal-breaker; a posting naming one is never ruled out by the three filters below
only_remote_regions: true            # a posting whose location names a place, and none of remote_regions, is ruled out: Romania, Prague or Texas too (off unless you set it)
blocked_locations: [United States, US, Europe, San Francisco]   # a posting whose every place names one of these, and none of remote_regions, is ruled out
blocked_location_phrases: [US only, must be based in the US]    # a description that says one of these, and names none of remote_regions, is ruled out
blocked_title_words: [Senior, Staff, Principal, "word: Lead"]   # a title with one of these is ruled out; `word:` (quoted) matches only the whole word
max_posting_age_days: 45             # a scan skips a posting its board says is older than this many days
# Your own rules for every CV, cover letter and application answer (optional):
writing_rules:
  - Keep the summary to two or three sentences
  - "Cover letters: three short paragraphs"    # quote a rule that holds a colon
  - Never call me a founder
# Words and phrases no CV, cover letter or application answer may use (optional):
never_use: [Co-Founder, Bluth Company]
# The look of every CV and cover letter (optional): standard, or classic
cv_template: classic
```
`cv_template` picks one of the built-in designs. `standard`, used when it isn't set, puts your name on the left and each job title and employer on one line. `classic` centres your name, and gives each employer and its place a row of its own, with the job titles you held there under it. The words and the checks are the same in both. A CV or letter already rendered keeps its look until it is rendered again.

`writing_rules` are your own rules, in plain words, for every CV, cover letter and application answer: what to keep short, what to lead with, a word never to use. Each is one line of text. A rule shapes wording and what is left out; it never adds a fact, so a rule asking for one the profile doesn't have can't be kept, and Claude says so. Tell Claude a rule ("never call me a founder") and it is saved here.

**What the newer filters rule out, and how.** None of them forces a Skip in a fit report: each can misread a posting, so `filters` and `fit` only warn, and Claude judges the job (you chose it). A scan skips every posting any filter rules out, with the reason in `data/pipeline.yaml`. All matching ignores case and spacing, and a word never matches inside another word (`US` isn't in "Austin").
- `blocked_locations` reads only the posting's location: the board's, or the `Location:` and `Additional locations:` lines a fetched description starts with. Places are split at `;`, `/`, `|` and "or", and the posting is ruled out only when every place names a blocked location: "Remote - US" is, "New York / Remote" isn't. A posting with no location, or "Remote" or "Worldwide" alone, is never ruled out (unless you block those words yourself).
- `blocked_location_phrases` reads the whole description. A hyphen and a space count as the same (`US-based` is `US based`). A phrase must end where a word ends: `US only` isn't in "focus only", and `based in the US` isn't in "based in the USA".
- `remote_regions` rescues a posting from both: one whose location names one of your regions, such as "Remote - US or EMEA", or whose blocked phrase has one of your regions in its own sentence ("US only, or remote from Pakistan"), is left for the fit report. A region named elsewhere in the description ("we are a global team") doesn't rescue it. List your own country here too.
- `only_remote_regions: true` turns `remote_regions` into the list of the only places you take: a posting whose location names a place, and none of your regions, is ruled out, whether or not you blocked that place ("Romania", "Prague, Czech Republic", "Remote - US", "Home Based - Americas"). A posting that names one of your regions passes, also beside other places ("Remote - US or EMEA"), and so does one that names no place at all ("Remote", "Hybrid", "Remote - Anywhere", or no location). It reads the same location lines as `blocked_locations`, and does nothing while `remote_regions` is empty. List your own country and every region you can work from (`Worldwide`, `Global`, `Anywhere`, `EMEA`, `APAC`, `Asia`), since the region words are matched, not their meaning: "Asia" doesn't cover "Singapore".
- `blocked_title_words` match at the start of a word, like `title_keywords`: `Intern` also rules out "Internship" and "International". Write `"word: Intern"` (quoted, because of the colon) to match only the whole word.
- `max_posting_age_days` counts from the day the board says a posting was first published. A board that gives no date (and Workday's "Posted 30+ Days Ago") never rules a posting out for its age. A saved job has no posting date, so `filters` and `fit` don't check it.
`never_use` lists words and phrases no CV, cover letter or application answer may use: a client's name, a title you don't use. Unlike a writing rule, it is checked: the trace check fails any line, heading, label or title that uses one, in any case (fullwidth letters too), and as a plural or possessive. A phrase of two or more words also matches with any spacing or dash between its words, or none, and its last word with -ed or -ing, also after an -er or -or is dropped (`Co-Founder` also finds "co founder", "Cofounder", "Co-Founders" and "co-founded"); a single word takes no other ending (`Bluth` doesn't find "Bluthton"). It fails even when the entry the line cites says it, which is the point: your experience can say Co-Founder and your CV still won't. The profile itself may hold the word, and the fit report, prep and mock notes, which only you read, are not checked for it. Each is one line of up to 100 characters. Tell Claude a word ("never use the name Bluth") and it is saved here, without the spaces around it, unless one already in the list matches it (`co founder` when `Co-Founder` is there, which is named); to remove one, delete it from the list.

A years figure counts only when the job clearly requires it of everyone: "5+ years of experience", and also experience in a field, discipline or role, written out or short ("3+ years of PM experience", "3 years in product management", "4+ years of UX experience"). It is compared by its lowest reading: a job asking for 3+ or 3-5 years is over a limit of 2, not over a limit of 3, so set it to the most years a job may ask for and still be worth applying to (your own years, plus any stretch). A preferred figure ("ideally 5 years"), one for a single tool or language ("3 years with SQL", "5+ years of Python", "experience in Java"), years offered instead of a degree, a figure with "or an equivalent combination" a ceiling ("up to 10 years") and the company's or a colleague's experience ("Globex has 12 years of experience") never do.
