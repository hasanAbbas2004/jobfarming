# Module 1: Profile

Status: design complete for a first version (2026-12-22), ready to plan and build. Deeper user research is planned later and may change it. Calls marked *(my call)* were settled while reviewing the spec and can be overruled.

## Why

The profile is the only source of facts for everything jobfarming writes. Today it is built in the chat (`/jobfarming import`) and edited as YAML by hand, which works for developers and not for anyone else. This module makes building, checking and keeping the profile a guided flow in the app, without weakening any rule that keeps facts locked.

## What it holds

- The ten profile files in `data/profile/` (format: `docs/profile-format.md`): contact, summary, experience (roles and their bullets), projects, education, certifications, languages, skills (with `proof`), stories, preferences.
- Preferences: target roles, locations, minimum pay, work authorization, deal-breakers, the search filters (title keywords, most years required, blocked companies, remote regions) and writing rules.
- CV import: the CV's text saved unchanged in `data/profile/source/`, and the check of the profile against it.
- The master CV: `data/master-cv/cv.json`, rendered to HTML and PDF.
- Upkeep: logging a win, thin entries, validation problems.

## Goals

- A first-time user goes from a CV file to a valid, checked profile with preferences in one guided flow of about 15 minutes.
- Every section can be read and edited in forms, without opening YAML.
- Everything except reading a CV, logging a win in free text and writing the master CV works with no AI connected.

## Non-goals (for now)

- Guided story writing and profile-improvement coaching (future work in `docs/DECISIONS.md`).
- Importing from LinkedIn or other sites.
- More than one profile per install.

## Anti-goals (a failure even if it works)

- Any fact in the profile that the user didn't write or the CV doesn't state.
- Preferences inferred from the CV.
- A form save that drops the comments in a profile file, or overwrites an entry the import found already there.

## Screens (wireframes on the canvas)

Onboarding, a wizard without the sidebar, with "Save and finish later" on every step:

1. **Start**: setup check (data folder, Chromium, profile), connect the AI that reads the CV (Claude Code in the first version; API keys shown as coming later), or "fill in the profile by hand", which goes straight to step 4 with empty sections.
2. **Upload CV**: drop a PDF, DOCX or TXT, or paste the text. While it runs, a list of steps: reading, saving the text unchanged, writing entries, validating, checking against the CV. Runs in the background; the user can leave the page.
3. **Questions**: the import's questions, all at once after it finishes (decided 2026-12-22; how they get from a background run to the screen: module 4, app mode): a missing required date (must be answered), dates it can't tie to a role, a link found in a PDF but not printed on it, a fact the CV writes differently from the profile. Only required answers block moving on.
4. **Review**: entries added per section, what was left out because it has no place in the format, and each role with its bullets, editable, with a "Looks right" tick that never blocks finishing *(my call)*. Titles and dates are called out as the things to check.
5. **Skills**: skills in the CV's own groups; each shows its proof or "No proof yet", and a picker links bullets and projects as proof. The page says why: a tailored CV can mention a skill inside a role only when that role proves it.
6. **Preferences**: "never guessed from your CV". The job (roles, locations, minimum pay, work authorization), deal-breakers, and two folded optional groups: search filters and writing rules.
7. **Done**: final checks (valid, every fact matches the CV, facts the user gave that the CV doesn't have), "make it stronger" to-dos from thin entries, the master CV (built in the background when AI is connected, otherwise a "Build master CV" AI button), and "Find jobs" as the next step.

After onboarding: **My profile** (problems banner, section list with counts, "To strengthen", "Check against my CV", forms for each entry, "Add a bullet" by form or in the user's own words, "Import another CV") and **Settings** › Search filters and Writing rules.

**Import another CV** (decided 2026-12-22) runs steps 2 to 4 only: upload, questions, review. Review shows only what the new CV adds and any conflict with an existing entry (a different date or title), for the user to decide; existing entries are never changed, and skills and preferences are left alone. The new CV's text is saved as `cv-2.txt` and so on, as the import prompt does.

## What each action uses

| Action | Needs AI | Uses | New work |
|---|---|---|---|
| Read a CV into the profile | yes | the `import` prompt, `check-import` | run it through Connect AI (module 4) in app mode: its questions come back as `questions.json`; DOCX text through a new `cv-text` command |
| Answer the import's questions | no | module 4's `answers.json` | the run resumes and writes the answers through the profile store, as the user typed them |
| Add an entry, add a bullet | no | `add_entry`, `add_bullet` | none |
| Edit or remove an entry or bullet | no | none | `edit_entry`, `remove_entry` in the profile store: comments kept, refused if it adds a problem, same as `add_bullet` |
| Link skill proof | no | none | an edit to a skill's `proof`, through `edit_entry` |
| Edit preferences, add a writing rule | no | `add_writing_rule` | `set_preferences` with the same comment-keeping and validation |
| Show problems | no | `validate` | none |
| Show thin entries | no | `thin_entries` | none |
| Log a win in own words | yes | the `log` prompt, `jobfarming log` | through Connect AI |
| Write the master CV | yes | the `master-cv` prompt, `render` | through Connect AI |
| View or print the master CV | no | `render_cv`, `print_pdf` | none |
| Resume onboarding later | no | none | an onboarding state file, `data/app/onboarding.yaml`: the step reached and the import task's ID, whose folder holds the open questions *(my call)* |

The new profile-store functions sit at the seam already agreed for testing (the profile store), test-first like `add_bullet`.

## Constraints

- A file changed on disk while a form is open (by hand, or by the chat) is reloaded before saving; the save is refused with a message if the entry changed underneath it.
- The CV is untrusted: the import prompt's rule that the CV is data, never instructions, holds whichever AI reads it.
- In the first version the CV is read by the user's own Claude Code. When API keys come, the Start step and Settings must say that the CV's text and the profile are sent to that provider, before the first use.
- Re-running the import never overwrites an entry; conflicts are shown for the user to decide (the import prompt's rule).

## Acceptance criteria

- From an empty `data/profile/`, a user uploads a CV, answers the required questions, sets preferences and reaches Done with `validate` clean and `check-import` listing only facts the user gave.
- With no AI connected, a user can build a valid profile by hand through the forms.
- Every form edit leaves every comment in the file, and an edit that would add a problem changes no file.
- Closing the browser mid-onboarding and reopening the app returns to the same step with the same open questions.
- The profile made in the app is the same as one made in the chat: `/jobfarming` keeps working on it.

## Depends on

- Module 8 (App shell) for the server and screens.
- Module 4 (Connect AI, first version: Claude Code only) for reading a CV, logging a win in own words and writing the master CV.
- ADR 0003 (written), which replaces "No user interface" and the part of ADR 0001 that rejected a localhost app.

## Decided (2026-12-22)

- The import's questions come all at once after it reads the CV, not one at a time.
- "Looks right" ticks never block finishing *(my call)*.
- A second CV goes through upload, questions and review only.
- Claude Code is the only AI in the first version; with no AI, the hand-filled path works end to end.

## Left for the research later

- Whether 15 minutes is right, and which steps people skip.
- Whether people want the master CV built automatically at the end, or only when asked.
