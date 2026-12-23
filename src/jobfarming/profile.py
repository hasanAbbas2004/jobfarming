"""Profile store: load, validate and add to the user's profile in data/profile/."""

import copy
import io
import json
import re
import textwrap
import unicodedata
from collections import Counter
from dataclasses import dataclass
from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, BeforeValidator, ConfigDict, Field, ValidationError
from ruamel.yaml import YAML
from ruamel.yaml.comments import CommentedMap
from ruamel.yaml.error import YAMLError
from ruamel.yaml.nodes import MappingNode, SequenceNode

from jobfarming.basics import at_line, is_number, not_utf8, write_atomic
from jobfarming.search import title_word

ID = r"^[a-z0-9]+(-[a-z0-9]+)*$"


def _year_as_text(value):
    """YAML reads `2022` as a number; a date is text."""
    return str(value) if type(value) is int else value  # not bool, nor 0x7E8 or 2_024, which ruamel loads as int subclasses


# A date is a year and month (2024-03), or just a year (2024) when the month isn't known.
Date = Annotated[str, BeforeValidator(_year_as_text), Field(pattern=r"^\d{4}(-(0[1-9]|1[0-2]))?$")]
DateOrPresent = Annotated[str, BeforeValidator(_year_as_text), Field(pattern=r"^(\d{4}(-(0[1-9]|1[0-2]))?|present)$")]


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Entry(_Model):
    id: str = Field(pattern=ID)


class Bullet(Entry):
    text: str


class Statement(Entry):
    text: str


class Role(Entry):
    organization: str
    url: str | None = None
    location: str | None = None
    start: Date
    end: DateOrPresent
    titles: list[str] = Field(min_length=1)
    bullets: list[Bullet] = []


class Project(Entry):
    name: str
    url: str | None = None
    start: Date | None = None
    end: DateOrPresent | None = None
    bullets: list[Bullet] = []


class Education(Entry):
    institution: str
    location: str | None = None
    degree: str
    start: Date | None = None
    end: DateOrPresent | None = None
    bullets: list[Bullet] = []


class Certification(Entry):
    name: str
    issuer: str | None = None
    date: Date | None = None


class Language(Entry):
    name: str
    level: str


class Skill(Entry):
    name: str
    proof: list[str] = []


class Story(Entry):
    kind: Literal["story", "key-decision"]
    role: str | None = None
    title: str
    situation: str
    action: str
    result: str


class Link(_Model):
    label: str
    url: str


class Contact(_Model):
    name: str
    email: str | None = None
    phone: str | None = None
    location: str | None = None
    links: list[Link] = []


class Salary(_Model):
    amount: int
    currency: str
    period: Literal["year", "month", "hour"]


WritingRule = Annotated[str, Field(pattern=r"\S", max_length=500)]
Place = Annotated[str, Field(pattern=r"\S")]  # a place or phrase of a search filter: some text, not blank


def _title_word(value: str) -> str:
    if not title_word(value)[1]:
        raise ValueError("a blank title word")
    return value


TitleWord = Annotated[str, AfterValidator(_title_word)]  # matches at the start of a word; `word: Lead` only the whole word
NeverUse = Annotated[str, Field(pattern=r"^[^\n\r\x85\u2028\u2029]*\w[^\n\r\x85\u2028\u2029]*$", max_length=100)]
_SPACE_OR_DASH = r"[\s\-‐‑‒–—]"


@lru_cache(maxsize=256)
def never_use_pattern(phrase: str) -> re.Pattern:
    """A word or phrase from `never_use`, matched whole and in any case (text is compared NFKC-normalized, so fullwidth
    letters count), and in its plural or possessive. A phrase of two or more words also matches with any spacing or dash
    between its words or none (`co-founder`: "co founder", "Cofounder"), and its last word with -ed or -ing, after the
    -er or -or of a name for someone is dropped ("co-founded", "co-founding"). A single word takes no other endings, so
    `Bluth` never matches "Bluthton"."""
    words = [re.escape(w) for w in re.split(f"{_SPACE_OR_DASH}+", unicodedata.normalize("NFKC", phrase).strip()) if w]
    if not words:
        return re.compile(r"(?!)")
    ending = r"(?:['’]s|s)?"
    *first, last = words
    if first:
        stem = re.sub(r"(?:er|or)$", "", last)
        last = f"(?:{last}{ending}|{last}(?:ed|ing)" + (f"|{stem}(?:ed|ing)" if stem != last else "") + ")"
        ending = ""
    return re.compile(rf"(?<!\w){f'{_SPACE_OR_DASH}*'.join([*first, last])}{ending}(?!\w)", re.IGNORECASE)


class BlockedCompany(_Model):
    name: str = Field(min_length=1)
    reason: str = Field(min_length=1)


class Preferences(_Model):
    target_roles: list[str] = []
    locations: list[str] = []
    min_salary: Salary | None = None
    work_authorization: str | None = None
    deal_breakers: list[str] = []
    # Search filters, checked before a job's fit is judged (see filters.py).
    title_keywords: list[str] = []
    max_years_required: int | None = Field(default=None, ge=0, le=50)
    blocked_companies: list[BlockedCompany] = []
    remote_regions: list[str] = []
    only_remote_regions: bool = False  # a posting's location must name one of remote_regions, or no place at all
    blocked_locations: list[Place] = []
    blocked_location_phrases: list[Place] = []
    blocked_title_words: list[TitleWord] = []
    max_posting_age_days: int | None = Field(default=None, ge=1, le=3650)
    # The user's own rules for every CV, cover letter and answer, such as "Keep the summary to two or three sentences".
    writing_rules: list[WritingRule] = []
    # Words and phrases no CV, cover letter or answer may use, such as a client's name or a title the user doesn't use.
    never_use: list[NeverUse] = []


STYLE_ONLY = ("writing_rules", "never_use")  # preferences for how documents are written: they rule out no job


# Sections that are lists of entries, and the model of one entry in each.
SECTIONS: dict[str, type[Entry]] = {
    "summary": Statement,
    "experience": Role,
    "projects": Project,
    "education": Education,
    "certifications": Certification,
    "languages": Language,
    "skills": Skill,
    "stories": Story,
}
# Sections that are a single mapping, not entries: no output cites them as facts.
SINGLES: dict[str, type[_Model]] = {"contact": Contact, "preferences": Preferences}


class Profile:
    def __init__(self, sections: dict[str, list[Entry]], singles: dict[str, _Model], comments: list[str] | None = None):
        self.sections = sections
        self.comments = comments or []  # whole-line comments, such as the name of a group of skills
        self.contact: Contact | None = singles.get("contact")
        self.preferences: Preferences | None = singles.get("preferences")
        self._by_id: dict[str, Entry] = {}
        self._family: dict[str, set[str]] = {}  # an entry and its bullets, or a bullet and its entry
        for entries in sections.values():
            for entry in entries:
                self._by_id[entry.id] = entry
                bullet_ids = {b.id for b in getattr(entry, "bullets", [])}
                self._family[entry.id] = {entry.id} | bullet_ids
                for bullet in getattr(entry, "bullets", []):
                    self._by_id[bullet.id] = bullet
                    self._family[bullet.id] = {bullet.id, entry.id}

    def get(self, entry_id: str) -> Entry | None:
        return self._by_id.get(entry_id)

    def family(self, entry_id: str) -> set[str]:
        """The entry's ID with its bullets' IDs, or a bullet's ID with its entry's: they are about the same work."""
        return self._family.get(entry_id, {entry_id})


def profile_folder(root: Path) -> Path:
    return Path(root) / "data" / "profile"


NO_PROFILE = "No profile yet. In Claude Code, type `/jobfarming import` and give Claude your CV."


def has_profile(root: Path) -> bool:
    """Whether the profile has a file yet: until the first import there is nothing to check."""
    return any(profile_folder(root).glob("*.yaml"))


@dataclass(frozen=True)
class Problem:
    """One thing wrong with the profile: which file, which entry (if known) and what."""

    file: str
    entry: str | None
    message: str


class AlreadyThere(ValueError):
    """What was to be added to the profile is there already, so nothing was written."""


def problems_found(n: int) -> str:
    """The one wording for a profile with problems, with its fix."""
    return f"The profile has {n} problem(s). Run `uv run jobfarming validate` to see them."


class ProfileInvalid(Exception):
    def __init__(self, problems: list[Problem]):
        self.problems = problems
        super().__init__(problems_found(len(problems)))


def _read(path: Path, problems: list[Problem], draft: str | None = None):
    try:
        return YAML(typ="rt").load(path.read_text(encoding="utf-8") if draft is None else draft)
    except UnicodeDecodeError:
        problems.append(Problem(path.name, None, not_utf8("This file")))
        return None
    except OSError as e:
        problems.append(Problem(path.name, None, f"This file can't be read ({e.strerror})."))
        return None
    except ValueError as e:  # ruamel reads `2024-02-30` as a date that can't be built
        problems.append(Problem(path.name, None, f"This file has a date that doesn't exist ({e}). Write dates as 2024-02, or just 2024."))
        return None
    except YAMLError as e:
        where = at_line(e)
        if "\\t" in str(getattr(e, "problem", "")) or "\t" in str(getattr(e, "problem", "")):
            problems.append(Problem(path.name, None, f"This file has a tab{where}. YAML indents with spaces only: replace the tab with spaces."))
            return None
        problems.append(
            Problem(
                path.name,
                None,
                f"This file is not valid YAML{where}: {getattr(e, 'problem', e)}. Check the indentation of that line and the "
                "one before it (entries line up under each other; each `- id:` starts at the same column), and that "
                "every opened bracket or quote is closed. Text with a colon or a `#` in it needs quotes around it: "
                "`text: \"Mentor: trained 4 people\"`.",
            )
        )
        return None


def _entry_label(item, loc: tuple) -> str | None:
    """The ID of the innermost entry the error is in, so it can be found in the file."""
    label = item.get("id") if isinstance(item, dict) else None
    node = item
    for key in loc:
        try:
            node = node[key]
        except (KeyError, IndexError, TypeError):
            break
        if isinstance(node, dict) and isinstance(node.get("id"), str):
            label = node["id"]
    return label


# How to write one entry of a list preference, and a preference that is a whole number.
LIST_ENTRY = {
    "blocked_locations": "write each place as text, like `- United States`.",
    "blocked_location_phrases": "write each phrase as text, like `- US only`.",
    "blocked_title_words": 'write each as a word or words from a job title, like `- Senior`, or `- "word: Lead"` to match the whole word only.',
    "writing_rules": "write each rule as one line of text of up to 500 characters, like `- Keep the summary to two or three sentences`.",
    "never_use": "write each word or phrase as one line of up to 100 characters, like `- Co-Founder`.",
}
WHOLE_NUMBER = {
    "max_posting_age_days": "write a whole number of days from 1 to 3650, like `max_posting_age_days: 45`.",
    "max_years_required": "write a whole number of years from 0 to 50, like `max_years_required: 3`.",
}


def _place(loc: tuple) -> str:
    """Where in an entry a problem is, for someone editing by hand: list items counted from one, like `bullets` item 2,
    `text`."""
    pieces, names = [], []
    for part in loc:
        if isinstance(part, int):
            pieces.append(f"`{'.'.join(names)}` item {part + 1}" if names else f"item {part + 1}")
            names = []
        else:
            names.append(str(part))
    if names:
        pieces.append(f"`{'.'.join(names)}`")
    return ", ".join(pieces) or "`entry`"


def _as_written(value) -> str | None:
    """The line a one-key mapping was written as, without braces (`- Cover letters: three short paragraphs`), or None for
    anything else, such as `- {short: yes}`, which was written as a mapping on purpose."""
    if isinstance(value, CommentedMap) and len(value) == 1 and not value.fa.flow_style():
        [(key, inner)] = value.items()
        if isinstance(key, str) and (isinstance(inner, str) or is_number(inner)):
            return f"{key}: {inner}"
    return None


def _plain(err) -> str:
    """Pydantic's error, reworded for someone editing YAML by hand."""
    first, last = (err["loc"][0], err["loc"][-1]) if err["loc"] else (None, "")
    if last in ("start", "end", "date") and err["type"] in ("string_pattern_mismatch", "string_type"):
        present = ", or `present`" if last == "end" else ""
        return f"write the date as YYYY-MM (like 2024-03), or just YYYY if you don't know the month{present}."
    if last == "id" and err["type"] == "string_pattern_mismatch":
        return "IDs use lowercase letters, numbers and single hyphens only (like `saynt-signup`)."
    if "blocked_companies" in err["loc"] and err["type"] in ("model_type", "missing", "string_too_short"):
        return "write each blocked company with its reason, like `- {name: Initech, reason: why you won't apply}`."
    if len(err["loc"]) == 2 and first in STYLE_ONLY and (line := _as_written(err.get("input"))):
        return (f"YAML read this as a key and its value, since a colon followed by a space starts a key. Put the "
                f"{'rule' if first == 'writing_rules' else 'phrase'} in quotes: `- {json.dumps(line, ensure_ascii=False)}`.")
    if first in WHOLE_NUMBER:
        return WHOLE_NUMBER[first]
    if first in LIST_ENTRY and err["type"] != "list_type":
        return LIST_ENTRY[first]
    if first == "min_salary" and last == "amount":
        return "write the whole amount in digits, like `amount: 50000`."
    if err["type"] == "list_type":
        return f"write a list, like `{err['loc'][0]}: [first, second]`."
    if err["type"] == "missing":
        return "this field is required."
    if err["type"] == "extra_forbidden":
        return "this field isn't part of the profile format. Check the spelling."
    field = next((part for part in reversed(err["loc"]) if isinstance(part, str)), "field")
    ctx = err.get("ctx") or {}
    if err["type"] in ("bool_type", "bool_parsing"):
        return f"use true or false, like `{field}: true`."
    if err["type"] == "literal_error":
        return f"write one of {ctx.get('expected')}."
    if err["type"] in ("model_type", "model_attributes_type", "dict_type"):
        return "write it as fields under it, each `name: value` on its own line, as docs/profile-format.md shows."
    if err["type"] == "string_type":
        return 'write it as one line of text, in quotes if it starts with [ or { or is only a number, like `"2024"`.'
    if err["type"] == "too_short":
        return f"give at least one, like `{field}: [first]`."
    if err["type"] in ("string_too_short", "string_pattern_mismatch"):
        return "write some text here: it can't be empty or blank."
    if err["type"] == "string_too_long":
        return f"shorten it to {ctx.get('max_length')} characters or fewer."
    if err["type"] in ("int_type", "int_parsing", "int_from_float"):
        return f"write a whole number in digits, like `{field}: 3`."
    return f"{err['msg']}. See docs/profile-format.md for how to write it."


def _check(model: type[_Model], item, file: str, problems: list[Problem], fallback: str | None):
    try:
        return model.model_validate(item)
    except ValidationError as e:
        for err in e.errors():
            label = _entry_label(item, err["loc"]) or fallback
            problems.append(Problem(file, label, f"{_place(err['loc'])}: {_plain(err)}"))
        return None


def _parse(
    root: Path, today: date | None = None, drafts: dict[str, str] | None = None
) -> tuple[dict[str, list[Entry]], dict[str, _Model], list[Problem]]:
    """Read and check the whole profile. `drafts` holds the text to read for a list section's file instead of what is on disk."""
    drafts = drafts or {}
    folder = profile_folder(root)
    sections: dict[str, list[Entry]] = {}
    singles: dict[str, _Model] = {}
    problems: list[Problem] = []
    invalid_ids: set[str] = set()  # IDs of entries that failed validation: still "exist" for references
    unreadable: set[str] = set()  # sections whose IDs are unknown, so references into them can't be judged
    for name, model in SECTIONS.items():
        path = folder / f"{name}.yaml"
        if path.exists() or path.name in drafts:
            count = len(problems)
            data = _read(path, problems, drafts.get(path.name))
            if data is not None and not isinstance(data, list):
                problems.append(Problem(path.name, None, "This file should be a list of entries, each starting with `- id:`."))
            if len(problems) > count:  # the file itself couldn't be read as a list of entries
                unreadable.add(name)
                continue
            sections[name] = []
            for n, item in enumerate(data or [], 1):
                entry = _check(model, item, path.name, problems, f"entry {n}")
                if entry is not None:
                    sections[name].append(entry)
                else:
                    invalid_ids |= _raw_ids(item)
    for name, model in SINGLES.items():
        path = folder / f"{name}.yaml"
        if path.exists() or path.name in drafts:
            data = _read(path, problems, drafts.get(path.name))
            if data is not None and not isinstance(data, dict):
                problems.append(Problem(path.name, None, "This file should be a single block of fields (like `name: ...`), not a list."))
                continue
            single = _check(model, data or {}, path.name, problems, None)
            if single is not None:
                singles[name] = single
    _check_ids(sections, problems)
    _check_dates(sections, problems, (today or date.today()).strftime("%Y-%m"))
    _check_references(sections, problems, invalid_ids, unreadable)
    return sections, singles, problems


def _raw_ids(item) -> set[str]:
    """IDs written in an entry that failed validation, so references to it aren't reported twice."""
    if not isinstance(item, dict):
        return set()
    ids = {item["id"]} if isinstance(item.get("id"), str) else set()
    for bullet in item.get("bullets") or []:
        if isinstance(bullet, dict) and isinstance(bullet.get("id"), str):
            ids.add(bullet["id"])
    return ids


def _check_references(
    sections: dict[str, list[Entry]], problems: list[Problem], invalid_ids: set[str], unreadable: set[str]
) -> None:
    all_ids = {i for entries in sections.values() for entry in entries for i in _ids_in(entry)} | invalid_ids
    role_ids = {role.id for role in sections.get("experience", [])} | invalid_ids
    for skill in sections.get("skills", []) if not unreadable else []:
        for ref in skill.proof:
            if ref not in all_ids:
                problems.append(Problem("skills.yaml", skill.id, f"`proof` names `{ref}`, but no entry has that ID."))
    for story in sections.get("stories", []) if "experience" not in unreadable else []:
        if story.role is not None and story.role not in role_ids:
            problems.append(
                Problem("stories.yaml", story.id, f"`role` names `{story.role}`, but no role in experience.yaml has that ID.")
            )


def _check_dates(sections: dict[str, list[Entry]], problems: list[Problem], this_month: str) -> None:
    for name, entries in sections.items():
        for entry in entries:
            start, end = getattr(entry, "start", None), getattr(entry, "end", None)
            if start and end and end != "present" and _before(end, start):
                problems.append(
                    Problem(f"{name}.yaml", entry.id, f"`end` ({end}) is before `start` ({start}). Check both dates: one of them is wrong.")
                )
            # Only roles: an upcoming degree or project can rightly start later; a job on a CV has started.
            if name == "experience" and _before(this_month, start):
                problems.append(
                    Problem(f"{name}.yaml", entry.id, f"`start` ({start}) is in the future. Check the year, or leave the role out until it starts.")
                )


def _before(a: str, b: str) -> bool:
    """Whether date a is before date b. A bare year only compares by year, so 2026 is not before 2026-05."""
    n = min(len(a), len(b))
    return a[:n] < b[:n]


def _ids_in(entry: Entry):
    yield entry.id
    for bullet in getattr(entry, "bullets", []):
        yield bullet.id


def _check_ids(sections: dict[str, list[Entry]], problems: list[Problem]) -> None:
    seen: dict[str, str] = {}
    for name, entries in sections.items():
        file = f"{name}.yaml"
        for entry in entries:
            for entry_id in _ids_in(entry):
                if entry_id in seen:
                    problems.append(
                        Problem(file, entry_id, f"The ID `{entry_id}` is already used in {seen[entry_id]}. Every ID must be unique.")
                    )
                else:
                    seen[entry_id] = file


def validate(root: Path, today: date | None = None) -> list[Problem]:
    return _parse(root, today)[2]


def load_profile(root: Path) -> Profile:
    sections, singles, problems = _parse(root)
    if problems:
        raise ProfileInvalid(problems)
    return Profile(sections, singles, _comments(root))


COMMENT = re.compile(r"^[ \t]*#(.*)$", re.MULTILINE)  # whole-line comments only: not `name: X  # a note`


def _comments(root: Path) -> list[str]:
    """Every whole-line comment in the list sections' files, such as the name of a group of skills."""
    folder = profile_folder(root)
    texts = [path.read_text(encoding="utf-8") for name in SECTIONS if (path := folder / f"{name}.yaml").exists()]
    return [m.group(1).strip() for text in texts for m in COMMENT.finditer(text) if m.group(1).strip()]


def add_entry(root: Path, section: str, data: dict) -> str:
    """Append one entry to a list section, keeping the file's existing text and comments. Returns the section.

    Raises ProfileInvalid, and leaves the file untouched, if the entry adds any problem.
    """
    if section not in SECTIONS:
        raise ValueError(f"`{section}` is not a list section. Use one of: {', '.join(SECTIONS)}.")
    path = profile_folder(root) / f"{section}.yaml"
    today = date.today()  # once, so both checks agree even if the month turns in between
    before = validate(root, today)
    file_level = [p for p in before if p.file == path.name and p.entry is None]
    if file_level:  # the file can't be read as a list of entries, so there is nothing safe to append to
        raise ProfileInvalid(file_level)
    old_text = path.read_bytes().decode("utf-8") if path.exists() else None
    _write_if_valid(root, path, _with_entry_appended(old_text, data), None, before, today)
    return section


def _write_if_valid(root: Path, path: Path, new_text: str | None, entry_id: str | None, before: list[Problem], today: date) -> None:
    """Write a profile file, unless its new text adds a problem to those there were `before`. The text is checked
    first, so a refused entry never reaches the file. None means the entry couldn't be placed in the file as written."""
    if new_text is None:
        raise ProfileInvalid([Problem(path.name, entry_id, "This file is written in a way that can't be added to automatically. "
                                      "Add it by hand, as docs/profile-format.md shows.")])
    # Count problems rather than test membership: a second identical problem is still a new one.
    added = list((Counter(_parse(root, today, {path.name: new_text})[2]) - Counter(before)).elements())
    if added:
        raise ProfileInvalid(added)
    path.parent.mkdir(parents=True, exist_ok=True)
    write_atomic(path, new_text.encode("utf-8"))


def add_bullet(root: Path, entry_id: str, bullet: dict) -> str:
    """Add a bullet (`id`, `text`) after the last one of a role, project or education entry, changing nothing else in
    its file. Returns the entry's section. Raises ValueError if no such entry holds bullets, and ProfileInvalid, with the
    file left untouched, if the bullet adds any problem."""
    today = date.today()
    sections, _, before = _parse(root, today)
    holders = [name for name, model in SECTIONS.items() if "bullets" in model.model_fields]
    section = next((name for name in holders for e in sections.get(name, []) if e.id == entry_id), None)
    if section is None:
        files = {f"{name}.yaml" for name in holders}
        unread = {None} | {i for name in holders for i in _ids_written(root, name, entry_id)}
        why = [p for p in before if p.file in files and p.entry in unread]
        if why:  # it may be there, but its file or the entry itself can't be read
            raise ProfileInvalid(why)
        ids = [e.id for name in holders for e in sections.get(name, [])]
        raise ValueError(f"No role, project or education entry has the ID `{entry_id}`. Use one of: {', '.join(ids) or 'none yet'}.")
    path = profile_folder(root) / f"{section}.yaml"
    new_text = _with_bullet_added(path.read_bytes().decode("utf-8"), entry_id, bullet)
    _write_if_valid(root, path, new_text, entry_id, before, today)
    return section


LINE_BREAKS = "\n\r\x85\u2028\u2029"  # every character YAML reads as the end of a line


def add_writing_rule(root: Path, rule: str) -> str:
    """Add one of the user's writing rules after the others in preferences.yaml, changing nothing else in the file (which
    is made if there is none). Returns the rule as saved. Raises ValueError for a rule that isn't one line of text, and
    ProfileInvalid, with the file left untouched, if the rule adds a problem or the file is written in a way this can't extend."""
    if not rule.strip() or any(c in rule for c in LINE_BREAKS):
        raise ValueError("A writing rule is one line of text, like `Keep the summary to two or three sentences`.")
    _add_to_preferences(root, "writing_rules", rule)
    return rule


def add_never_use(root: Path, phrase: str) -> str:
    """Add a word or phrase no document may use to `never_use` in preferences.yaml, as `add_writing_rule` adds a rule.
    Returns the phrase as saved, without the spaces around it. One that a phrase already there matches (the same words in
    any case, with any space or dash, or a form `never_use_pattern` already catches) is refused, naming that phrase."""
    if not any(c.isalnum() for c in phrase) or any(c in phrase for c in LINE_BREAKS):
        raise ValueError("A word never to use is one word or phrase on one line, like `Co-Founder`.")
    phrase = phrase.strip()
    _add_to_preferences(root, "never_use", phrase, same=lambda saved, new: bool(
        never_use_pattern(saved).fullmatch(unicodedata.normalize("NFKC", new))))
    return phrase


# What `log` may add to preferences: the key in the logged file, the field in preferences.yaml, the function that adds
# it, and what it then does.
LOGGED_PREFERENCES = {
    "writing_rule": ("writing_rules", add_writing_rule, "Every CV, cover letter and application answer from now on follows it."),
    "never_use": ("never_use", add_never_use,
                  "No CV, cover letter or application answer may use it from now on: the trace check fails any line that does."),
}


def _add_to_preferences(root: Path, field: str, value: str, same=None) -> None:
    """Add a line of text after the others in a list in preferences.yaml, changing nothing else in the file (which is made
    if there is none). Raises ProfileInvalid, with the file left untouched, if it adds a problem or the file is written in
    a way this can't extend."""
    today = date.today()
    _, singles, before = _parse(root, today)
    path = profile_folder(root) / "preferences.yaml"
    if there := [p for p in before if p.file == path.name]:  # fixed first: they may be why it can't be read
        raise ProfileInvalid(there)
    if preferences := singles.get("preferences"):  # the same line again, in another case or with spaces, would add nothing
        if there := next((v for v in getattr(preferences, field) if _same_text(v, value)), None):
            raise AlreadyThere(f"`{there}` is already in preferences.yaml, under `{field}`.")
        if same and (there := next((v for v in getattr(preferences, field) if same(v, value)), None)):
            raise AlreadyThere(f"`{there}` is already in preferences.yaml, under `{field}`, and it already matches `{value}`.")
    old_text = path.read_bytes().decode("utf-8") if path.exists() else ""
    _write_if_valid(root, path, _with_item_added(old_text, field, value), None, before, today)


def _same_text(a: str, b: str) -> bool:
    return " ".join(a.casefold().split()) == " ".join(b.casefold().split())


def _with_item_added(old_text: str, field: str, value: str) -> str | None:
    """The preferences file's text with a line of text added to the list `field`, every other character kept as written;
    None if the file is written in a way this can't extend (the result is always read back and compared)."""
    if "\r\n" in old_text:
        if "\n" in old_text.replace("\r\n", ""):  # mixed line breaks: they couldn't all be kept
            return None
        new_text = _with_item_added(old_text.replace("\r\n", "\n"), field, value)
        return new_text and new_text.replace("\n", "\r\n")
    text, quoted = old_text, json.dumps(value, ensure_ascii=False)  # a JSON string is a double-quoted YAML string
    try:
        top = YAML(typ="rt").compose(text)
    except YAMLError:
        return None
    if top is not None and not isinstance(top, MappingNode):
        return None
    items = next((v for k, v in top.value if k.value == field), None) if top is not None else None
    if items is None:
        new_text = _on_new_line(text) if text.strip() else ""
        new_text += f"{field}:\n  - {quoted}\n"
    elif not isinstance(items, SequenceNode):
        return None
    elif items.flow_style:
        at = items.value[-1].end_mark.index if items.value else items.start_mark.index + 1
        new_text = f"{text[:at]}{', ' if items.value else ''}{quoted}{text[at:]}"
    else:
        end = text.find("\n", items.value[-1].end_mark.index - 1)
        end = len(text) if end == -1 else end + 1
        new_text = _on_new_line(text[:end]) + " " * items.start_mark.column + f"- {quoted}\n" + text[end:]
    try:
        expected = YAML(typ="safe").load(old_text) or {}
        expected[field] = [*(expected.get(field) or []), value]
        return new_text if YAML(typ="safe").load(new_text) == expected else None
    except (YAMLError, ValueError, TypeError):
        return None


def _ids_written(root: Path, section: str, entry_id: str) -> set[str]:
    """The IDs of an entry and its bullets as written in the file, even if the entry fails its check."""
    path = profile_folder(root) / f"{section}.yaml"
    items = _read(path, []) if path.exists() else None
    return {i for item in items if entry_id in (ids := _raw_ids(item)) and item.get("id") == entry_id for i in ids
            } if isinstance(items, list) else set()


def entry_yaml(data: dict, one_line: bool = False) -> str:
    """One entry as YAML, in the layout docs/profile-format.md uses (or as one `{...}` line), never wrapping long text."""
    yaml = YAML(typ="rt")
    yaml.indent(mapping=2, sequence=4, offset=2)
    yaml.width = 4096
    entry = CommentedMap(data)
    if one_line:
        entry.fa.set_flow_style()
    buffer = io.StringIO()
    yaml.dump([entry], buffer)
    return textwrap.dedent(buffer.getvalue())  # ruamel offsets the top-level list too; entries start at column 0


def _with_entry_appended(old_text: str | None, data: dict) -> str | None:
    """The file's text with one entry added at the end. Existing text, comments included, is kept as written. None if
    the file is written in a way this can't extend."""
    if not old_text:
        return entry_yaml(data)
    if "\r\n" in old_text:  # a file written on Windows keeps its line breaks
        new_text = _with_entry_appended(old_text.replace("\r\n", "\n"), data)
        return new_text and new_text.replace("\n", "\r\n")
    entries = YAML(typ="rt").compose(old_text)
    if entries is None or not isinstance(entries.value, list):  # only comments
        new_text = _on_new_line(old_text) + entry_yaml(data)
    elif not entries.value:  # an explicit empty list, `[]`
        new_text = old_text[:entries.start_mark.index] + entry_yaml(data) + old_text[entries.end_mark.index:].lstrip("\r\n")
    elif entries.flow_style:
        at = entries.value[-1].end_mark.index
        new_text = f"{old_text[:at]}, {_in_one_line(data)}{old_text[at:]}"
    else:  # match the file: if every entry is written on one line as `- {...}`, so is the new one
        new = entry_yaml(data, one_line=all(e.flow_style for e in entries.value))
        new_text = _on_new_line(old_text) + textwrap.indent(new, " " * entries.start_mark.column)
    expected = [*(YAML(typ="rt").load(old_text) or []), data]
    return new_text if _holds(new_text, expected) else None


def _on_new_line(text: str) -> str:
    return text if text.endswith("\n") else text + "\n"


def _in_one_line(data: dict) -> str:
    return entry_yaml(data, one_line=True).removeprefix("- ").rstrip("\n")


def _holds(text: str, expected: list) -> bool:
    """Whether a file's new text reads back as exactly what it should hold."""
    try:
        return YAML(typ="rt").load(text) == expected
    except YAMLError:
        return False


def _with_bullet_added(old_text: str, entry_id: str, bullet: dict) -> str | None:
    """The file's text with a bullet added to one entry, every other character kept as written; None if the entry is
    written in a way this can't extend (the result is always read back and compared)."""
    text = old_text.replace("\r\n", "\n")

    def value(node, key: str):
        pairs = node.value if isinstance(node, MappingNode) else []  # a stray `- oops` is skipped
        return next((v for k, v in pairs if k.value == key), None)

    entry = next(node for node in YAML(typ="rt").compose(text).value if getattr(value(node, "id"), "value", None) == entry_id)
    column = entry.start_mark.column
    key = next((k for k, _ in entry.value if k.value == "bullets"), None)
    bullets = value(entry, "bullets")
    has_some = bool(bullets is not None and bullets.value and isinstance(bullets.value, list))
    one_line = _in_one_line(bullet)

    def insert(at: int, new: str, until: int | None = None) -> str:
        return text[:at] + new + text[at if until is None else until:]

    def as_lines(after: int, indent: int, heading: str = "", one_line_each: bool = False) -> str:
        """The bullet on lines of its own, under the line holding the character before `after`."""
        new = heading + textwrap.indent(entry_yaml(bullet, one_line_each), " " * indent)
        end = after if text[after - 1] == "\n" else text.find("\n", after) + 1
        return insert(end, new) if end else text + "\n" + new

    if has_some and bullets.flow_style:
        new_text = insert(bullets.value[-1].end_mark.index, f", {one_line}")
    elif has_some:
        each = all(b.flow_style for b in bullets.value)
        new_text = as_lines(_end(bullets), bullets.start_mark.column, one_line_each=each)
    elif entry.flow_style:
        if key is None:
            new_text = insert(entry.value[-1][1].end_mark.index, f", bullets: [{one_line}]")
        else:
            new_text = insert(key.end_mark.index, f": [{one_line}]", until=bullets.end_mark.index)
    elif key is None:
        new_text = as_lines(_end(entry), column + 2, heading=" " * column + "bullets:\n")
    else:
        colon = text.index(":", key.end_mark.index) + 1
        text = insert(colon, "", until=bullets.end_mark.index)  # drop the `[]`
        new_text = as_lines(colon, column + 2)

    expected = copy.deepcopy(YAML(typ="rt").load(old_text))
    extended = next(e for e in expected if isinstance(e, dict) and e.get("id") == entry_id)
    extended["bullets"] = [*(extended.get("bullets") or []), bullet]
    if not _holds(new_text, expected):
        return None
    return new_text.replace("\n", "\r\n") if "\r\n" in old_text else new_text


def _end(node) -> int:
    """Where a YAML node's own text ends. A block's end mark is past the comments and blank lines after it."""
    if not isinstance(node.value, list) or node.flow_style or not node.value:
        return node.end_mark.index
    last = node.value[-1]
    if isinstance(last, tuple):  # a field: an empty value has no text of its own
        key, last = last
        if last.value == "" and last.start_mark.index == last.end_mark.index:
            return key.end_mark.index
    return _end(last)
