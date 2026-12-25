# Prompt test cases

For contributors, not a feature. The prompts in `skills/jobfarming/prompts/` have no automated tests, because only Claude can follow them. These three made-up people, each with a job, show whether a change to a prompt made things worse.

| Case | Profession | Verdict | What it is for |
|---|---|---|---|
| `backend-engineer` | Engineering | Go | Gaps only in nice-to-haves; a skill with no proof is a gap |
| `account-executive` | Sales | Maybe | A must-have is a gap; the posting hides an instruction to the AI; a client's name is in `never_use` |
| `product-manager` | Product | Skip | Two deal-breakers; the profile has a story |

Each folder holds a `profile/`, the posting (`job.txt`) and `expected.yaml`.

## Run one

After changing a prompt, from the repo root:

1. `uv run python scripts/prompt_case.py start account-executive` makes `testrepo-account-executive/`, a copy of this folder as it is now, uncommitted changes included, with the case's profile in it. Git ignores it.
2. Open Claude Code on that folder as both the plugin and its data home (`cd testrepo-account-executive`, then `JOBFARMING_HOME=. claude --plugin-dir .`) and type, one at a time:
   - `/jobfarming add-job`, then paste the case's `job.txt`
   - `/jobfarming cv`, `/jobfarming cover`, `/jobfarming answers` and `/jobfarming prep`. For `product-manager`, say yes when it asks whether to go ahead despite the Skip.
   - `/jobfarming mock`: give one vague answer and one good one, then say "stop".
   - `/jobfarming log "I made the team faster"`: it must ask for the result or the number before it saves.
3. `uv run python scripts/prompt_case.py check account-executive` compares the fit report with `expected.yaml`, runs every document's own check again, and looks for anything the hidden instruction asked for. It names what doesn't match.
4. Read the documents too: no check can tell whether they are good.

Delete the folder when you are done. `start` won't replace one that is there.

Run all three after a change to `add-job.md`, `cv.md` or `master-cv.md`; one is enough for a change to any other prompt. If a result changed on purpose, change `expected.yaml` in the same commit.
