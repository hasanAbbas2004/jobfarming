"""Profile store: load, validate and add to the user's profile in data/profile/."""

import copy
import io
import os
import re
import textwrap
from collections import Counter
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, ValidationError
from ruamel.yaml import YAML
from ruamel.yaml.comments import CommentedMap
from ruamel.yaml.error import YAMLError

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


@dataclass(frozen=True)
class Problem:
    """One thing wrong with the profile: which file, which entry (if known) and what."""

    file: str
    entry: str | None
    message: str


class ProfileInvalid(Exception):
    def __init__(self, problems: list[Problem]):
        self.problems = problems
        super().__init__(f"The profile has {len(problems)} problem(s).")


def _read(path: Path, problems: list[Problem]):
    try:
        return YAML(typ="rt").load(path.read_text(encoding="utf-8"))
    except UnicodeDecodeError:
        problems.append(Problem(path.name, None, "This file isn't saved as UTF-8. Open it in your editor and save it with UTF-8 encoding."))
        return None
    except OSError as e:
        problems.append(Problem(path.name, None, f"This file can't be read ({e.strerror})."))
        return None
    except YAMLError as e:
        mark = getattr(e, "problem_mark", None)
        where = f" at line {mark.line + 1}" if mark else ""
        if "\\t" in str(getattr(e, "problem", "")) or "\t" in str(getattr(e, "problem", "")):
            problems.append(Problem(path.name, None, f"This file has a tab{where}. YAML indents with spaces only: replace the tab with spaces."))
            return None
        problems.append(
            Problem(
                path.name,
                None,
                f"This file is not valid YAML{where}: {getattr(e, 'problem', e)}. Check the indentation of that line and the "
                "one before it (entries line up under each other; each `- id:` starts at the same column), and that "
                "every opened bracket or quote is closed.",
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


def _plain(err) -> str:
    """Pydantic's error, reworded for someone editing YAML by hand."""
    last = err["loc"][-1] if err["loc"] else ""
    if last in ("start", "end", "date") and err["type"] in ("string_pattern_mismatch", "string_type"):
        present = ", or `present`" if last == "end" else ""
        return f"write the date as YYYY-MM (like 2024-03), or just YYYY if you don't know the month{present}."
    if last == "id" and err["type"] == "string_pattern_mismatch":
        return "IDs use lowercase letters, numbers and single hyphens only (like `saynt-signup`)."
    if "blocked_companies" in err["loc"] and err["type"] in ("model_type", "missing", "string_too_short"):
        return "write each blocked company with its reason, like `- {name: Initech, reason: why you won't apply}`."
    if err["loc"] and err["loc"][0] == "max_years_required":
        return "write a whole number of years from 0 to 50, like `max_years_required: 3`."
    if err["type"] == "list_type":
        return f"write a list, like `{err['loc'][0]}: [first, second]`."
    if err["type"] == "missing":
        return "this field is required."
    if err["type"] == "extra_forbidden":
        return "this field isn't part of the profile format. Check the spelling."
    return f"{err['msg']}."


def _check(model: type[_Model], item, file: str, problems: list[Problem], fallback: str | None):
    try:
        return model.model_validate(item)
    except ValidationError as e:
        for err in e.errors():
            field = ".".join(str(part) for part in err["loc"]) or "entry"
            label = _entry_label(item, err["loc"]) or fallback
            problems.append(Problem(file, label, f"`{field}`: {_plain(err)}"))
        return None


def _parse(root: Path, today: date | None = None) -> tuple[dict[str, list[Entry]], dict[str, _Model], list[Problem]]:
    folder = profile_folder(root)
    sections: dict[str, list[Entry]] = {}
    singles: dict[str, _Model] = {}
    problems: list[Problem] = []
    invalid_ids: set[str] = set()  # IDs of entries that failed validation: still "exist" for references
    unreadable: set[str] = set()  # sections whose IDs are unknown, so references into them can't be judged
    for name, model in SECTIONS.items():
        path = folder / f"{name}.yaml"
        if path.exists():
            count = len(problems)
            data = _read(path, problems)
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
        if path.exists():
            data = _read(path, problems)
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
    old_bytes = path.read_bytes() if path.exists() else None
    old_text = old_bytes.decode("utf-8") if old_bytes is not None else None
    path.parent.mkdir(parents=True, exist_ok=True)
    _write_if_valid(root, path, _with_entry_appended(old_text, data), old_bytes, before, today)
    return section


def _write_if_valid(root: Path, path: Path, new_text: str, old_bytes: bytes | None, before: list[Problem], today: date) -> None:
    """Write a profile file, and put the old one back if that adds a problem to those there were `before`."""
    _write(path, new_text.encode("utf-8"))

    # Count problems rather than test membership: a second identical problem is still a new one.
    added = list((Counter(validate(root, today)) - Counter(before)).elements())
    if added:
        if old_bytes is None:
            path.unlink()
        else:
            _write(path, old_bytes)
        raise ProfileInvalid(added)


def add_bullet(root: Path, entry_id: str, bullet: dict) -> str:
    """Add a bullet (`id`, `text`) after the last one of a role, project or education entry, changing nothing else in
    its file. Returns the entry's section. Raises ValueError if no such entry holds bullets, and ProfileInvalid, with the file left untouched, if
    the bullet adds any problem."""
    today = date.today()
    sections, _, before = _parse(root, today)
    holders = [name for name, model in SECTIONS.items() if "bullets" in model.model_fields]
    section = next((name for name in holders for e in sections.get(name, []) if e.id == entry_id), None)
    if section is None:
        files = {f"{name}.yaml" for name in holders}
        why = [p for p in before if p.file in files and p.entry in (None, entry_id)]
        if why:  # it may be there, but its file or the entry itself can't be read
            raise ProfileInvalid(why)
        ids = [e.id for name in holders for e in sections.get(name, [])]
        raise ValueError(f"No role, project or education entry has the ID `{entry_id}`. Use one of: {', '.join(ids) or 'none yet'}.")
    path = profile_folder(root) / f"{section}.yaml"
    old_bytes = path.read_bytes()
    new_text = _with_bullet_added(old_bytes.decode("utf-8"), entry_id, bullet)
    if new_text is None:
        raise ProfileInvalid([Problem(path.name, entry_id, "A bullet can't be added to this entry without changing how it is written. "
                                      "Add it by hand, as docs/profile-format.md shows.")])
    _write_if_valid(root, path, new_text, old_bytes, before, today)
    return section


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


def _with_entry_appended(old_text: str | None, data: dict) -> str:
    """The file's text with one entry added at the end. Existing text, comments included, is kept as written."""
    if not old_text:
        return entry_yaml(data)
    entries = YAML(typ="rt").load(old_text)
    if entries == []:  # an explicit empty list, `[]`: appending a block after it would break
        return entry_yaml(data)
    # Match the file: if every entry is written on one line as `- {...}`, so is the new one.
    one_line = bool(entries) and all(isinstance(e, CommentedMap) and e.fa.flow_style() for e in entries)
    separator = "" if old_text.endswith("\n") else "\n"
    return old_text + separator + entry_yaml(data, one_line)


def _with_bullet_added(old_text: str, entry_id: str, bullet: dict) -> str | None:
    """The file's text with a bullet added to one entry, every other character kept as written; None if the entry is
    written in a way this can't extend (the result is always read back and compared)."""
    text = old_text.replace("\r\n", "\n")

    def value(node, key: str):
        return next((v for k, v in node.value if k.value == key), None)

    entry = next(node for node in YAML(typ="rt").compose(text).value if getattr(value(node, "id"), "value", None) == entry_id)
    column = entry.start_mark.column
    key = next((k for k, _ in entry.value if k.value == "bullets"), None)
    bullets = value(entry, "bullets")
    has_some = bool(bullets is not None and bullets.value and isinstance(bullets.value, list))
    one_line = entry_yaml(bullet, one_line=True).removeprefix("- ").rstrip("\n")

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
    extended = next(e for e in expected if e.get("id") == entry_id)
    extended["bullets"] = [*(extended.get("bullets") or []), bullet]
    try:
        if YAML(typ="rt").load(new_text) != expected:
            return None
    except YAMLError:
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


def _write(path: Path, content: bytes) -> None:
    """Write via a temporary file, so a crash never leaves a half-written profile file."""
    tmp = path.with_suffix(".yaml.tmp")
    try:
        tmp.write_bytes(content)
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)  # only still there if the rename failed
