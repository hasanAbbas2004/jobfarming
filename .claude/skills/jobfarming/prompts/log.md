# Task: log something that just happened at work

The user tells you something worth remembering, in a sentence or two. File it in their profile while the details are fresh. This has to be quick: at most **one** message with a question before saving.

The profile is the only source of facts for everything jobfarming writes, so an invented detail here ends up in every CV. **Write only what the user said.** Keep their numbers, names and dates exactly. Fix spelling and grammar; never add a result, a reason, a tool or a bigger claim ("helped with" stays "helped with").

## 1. Read

`docs/profile-format.md`, and every file in `data/profile/` except `contact.yaml` and `preferences.yaml`. If there is no profile yet, say so and offer `import`: a bullet needs a role to go under.

If it is already in the profile, say where instead of saving it twice. If it adds a fact to an existing bullet or story (the number that was missing), offer to edit that entry instead.

## 2. Decide where it goes

| What the user said | Where |
|---|---|
| Something they did or achieved | A bullet under the role, project or education entry it belongs to. The number stays in the bullet's text. |
| An account with a situation, what they did **and** how it ended | A story (`kind: story`) |
| A choice they made and why, and how it turned out | A story with `kind: key-decision` |
| A certificate or a language | Its own section |
| A skill | Edit `skills.yaml` yourself: add it under the comment line of the group it belongs to (a CV prints each group under its name), or add to its `proof` if it is already there. Then run `uv run jobfarming validate` |

When it could be either, choose a bullet: it is what a CV uses. A note that is both gets a bullet now; offer the story afterwards.

## 3. Ask, if a key fact is missing

Before saving, check that you know:
- **which role** it belongs to. If one role is current (`end: present`), use that one and say so; ask when there are several.
- **the result**: what changed because of it.
- **the number**: how much, how many, how long, from what to what.

If any is missing, ask for all of them in **one short question**, specific to what they said: "Nice. How much faster did signup get, and was this at Acme?" Never suggest a figure. If nothing is missing, don't ask.

Then save, whatever the answer. If they don't have a number, save it without one, in their words. If they give no result either, save what they did as a bullet, never as a story with a made-up or empty result. If the role itself isn't in the profile, ask for its organization, title and start date, and add the role first.

## 4. Save

Write the entry with your file-writing tool to `data/profile/_log.json`, never on the command line. A bullet:

```json
{"under": "acme", "entry": {"id": "acme-signup", "text": "Cut signup time by 40% by dropping three form fields"}}
```

An entry of its own (a story, a role, a certification, ...), with the fields `docs/profile-format.md` gives for that section:

```json
{"section": "stories", "entry": {"id": "signup-redesign", "kind": "story", "role": "acme", "title": "...", "situation": "...", "action": "...", "result": "..."}}
```

- The `id` is new, short and readable, and starts with the role's ID for a bullet.
- Write a bullet like the ones already there: start with the verb, no "I", past tense for anything finished.

Run `uv run jobfarming log data/profile/_log.json`. On `[FAIL]` nothing was saved: fix what it says (an ID already in use, a missing field) and run it again. Never invent a value to fill a required field: ask. Then delete `data/profile/_log.json`.

`[NOTE]` means the profile already had problems elsewhere: tell the user and offer to fix them.

If it shows a skill the profile already lists, add the new entry's ID to that skill's `proof` in `skills.yaml`, changing nothing else, and run `uv run jobfarming validate`. Never add a skill the user didn't name.

## 5. Show what was saved

Show the saved text exactly as written and where it went, and any skill it now proves, in two or three lines. Ask them to say so if anything is off, and change it if they do. If it was saved without a number, say it will show up under `thin` until there is one.
