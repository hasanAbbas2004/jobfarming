"""Trace checker: confirm every fact in a generated line appears in the profile entries it cites. No AI."""

import re
import unicodedata
from dataclasses import dataclass, field
from decimal import Decimal
from functools import lru_cache

from jobfarming.basics import whole_words
from jobfarming.profile import Profile


@dataclass(frozen=True)
class Line:
    """One line of generated output and the IDs of the profile entries it comes from."""

    text: str
    cites: list[str] = field(default_factory=list)
    claim: bool = True  # False for text that states no fact, such as a heading
    title: bool = False  # a title or headline: its first word is checked too ("Senior Engineer")


@dataclass(frozen=True)
class Result:
    line: Line
    status: str  # "pass", "fail" or "unchecked"
    reasons: list[str] = field(default_factory=list)


# A number standing on its own (not the 8 in n8n), with an optional currency, thousands commas,
# decimals, a k/m/bn multiplier, a times sign (3.5x), a percent written as `%` or as a word, or a
# unit of time or size (4.1s, 200 ms, 2GB), so "4.1s" is one fact and not "4" and a word "1s".
NUMBER = re.compile(
    r"(?<![\w.])([$€£])?(\d{1,3}(?:,\d{3})+|\d+)(?:\.(\d+))?"
    r"(?:(k|m|bn|\sthousand|\smillion|\sbillion)|(x|×)|\s?(%)|\s(percent|per cent)"
    r"|\s?(milliseconds?|seconds?|minutes?|hours?|ms|secs?|s|mins?|hrs?|h|[kmgt]b))?(?!\w)",
    re.IGNORECASE,
)
MULTIPLIERS = {"k": 1_000, "m": 1_000_000, "bn": 1_000_000_000, "thousand": 1_000, "million": 1_000_000, "billion": 1_000_000_000}
UNITS = {
    "sec": "s", "secs": "s", "second": "s", "seconds": "s", "millisecond": "ms", "milliseconds": "ms",
    "mins": "min", "minute": "min", "minutes": "min", "hr": "h", "hrs": "h", "hour": "h", "hours": "h",
}


def _numbers(text: str) -> dict[str, str]:
    """Numbers normalized so formats compare equal: 40% = 40 percent, $5k = $5,000. Kinds differ: 40 is not 40%."""
    found, taken = {}, []
    for m in NUMBER.finditer(text):
        taken.append(m.span())  # "million" in "$1.2 million" is already counted
        currency, whole, decimals, multiplier, times, pct_sign, pct_word, unit = m.groups()
        value = Decimal(whole.replace(",", "") + (f".{decimals}" if decimals else ""))
        value *= MULTIPLIERS.get((multiplier or "").strip().lower(), 1)
        kind = "percent" if pct_sign or pct_word else "times" if times else f"money{currency}" if currency else "number"
        if unit:
            kind = UNITS.get(unit.lower(), unit.lower())
        found[f"{kind}:{format(value.normalize(), 'f')}"] = m.group(0)
    for m in NUMBER_WORD.finditer(text):
        if any(start <= m.start() < end for start, end in taken):
            continue
        word = m.group(0).lower()
        found.setdefault(f"number:{NUMBER_WORDS.get(word) or NUMBER_WORDS[word[:-1]]}", m.group(0))
    return found


# "one" is left out: it is too often not a count ("one of the first", "one-page").
# Each word stands alone: "forty-two" reads as 40 and 2, so it never matches 42; write the digits.
NUMBER_WORDS = dict(zip(
    "two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split(),
    range(2, 20),
    strict=True,
)) | {
    "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90,
    "dozen": 12, "hundred": 100, "thousand": 1_000, "million": 1_000_000, "billion": 1_000_000_000,
}
NUMBER_WORD = re.compile(rf"\b(?:{'|'.join(NUMBER_WORDS)})s?\b", re.IGNORECASE)  # plurals too: "hundreds of"


WORD_SPLIT = re.compile(r"[\s/\-–—,|•·;]+")  # , | • · ; too: "Python,Go" and "Acme|Berlin" are separate words
EDGE_PUNCTUATION = "\"'`,.;:!?()[]{}<>*"
SENTENCE_END = (".", "!", "?")  # not ":": in "Skills: Haskell", Haskell is a name to check


def _words(text: str) -> list[str]:
    return [w for w in WORD_SPLIT.split(text) if w.strip(EDGE_PUNCTUATION)]


PRONOUN_I = re.compile(r"^I(['’](m|d|ve|ll))?$")


def _is_name(word: str, sentence_start: bool) -> bool:
    """A proper noun or tool name: has a capital (beyond a sentence's first letter) or mixes letters and digits."""
    core = word.strip(EDGE_PUNCTUATION)
    if not any(c.isalpha() for c in core) or PRONOUN_I.match(core):
        return False
    if any(c.isdigit() for c in core):
        return True
    capitals = core[1:] if sentence_start else core
    return any(c.isupper() for c in capitals)


# Stands in for a date or number taken out of a line. It is a word, so the word after it is
# still mid-sentence: in "Mar 2021 - Present", `Present` is not the first word and gets checked.
PLACEHOLDER = " § "

MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
MONTH_NAMES = (
    "January|February|March|April|May|June|July|August|September|October|November|December"
    "|Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sept|Sep|Oct|Nov|Dec"
)
MONTH = rf"(?:{MONTH_NAMES})\.?"
DATE = re.compile(
    rf"\b(?:"
    rf"(?P<name>{MONTH}),?\s+(?P<name_year>\d{{4}})"  # Mar 2021, March, 2021, Mar. 2021
    rf"|(?P<range>{MONTH})\s*[-–—]\s*(?=(?P<range_end>{MONTH}),?\s+(?P<range_year>\d{{4}}))"  # the Mar of Mar–Jun 2021
    rf"|(?P<iso_year>\d{{4}})[-/](?P<iso_month>0[1-9]|1[0-2])"  # 2021-03, 2021/03
    rf"|(?P<month>0?[1-9]|1[0-2])[/-](?P<year>\d{{4}})"  # 03/2021, 3/2021, 03-2021
    rf"|(?P<dot_month>0[1-9]|1[0-2])\.(?P<dot_year>\d{{4}})"  # 03.2021, but not 3.2021: that is a decimal number
    rf")(?:(?!\w)|(?<=[\s\-–—]))",  # a range's first month ends on the dash, right before the next month
    re.IGNORECASE,
)


def _dates(text: str) -> tuple[dict[str, str], str]:
    """Month-and-year dates (Mar 2021, 2021-03, 03/2021, ...), normalized to `date:YYYY-MM`, and the text without them."""
    found = {}
    for m in DATE.finditer(text):
        g = m.groupdict()
        if g["name"] or g["range"]:
            month = MONTHS.index((g["name"] or g["range"])[:3].lower()) + 1
            year = g["name_year"] or g["range_year"]
            if g["range"] and month > MONTHS.index(g["range_end"][:3].lower()) + 1:
                year = str(int(year) - 1)  # Nov–Feb 2021: November is 2020
        else:
            month = int(g["iso_month"] or g["month"] or g["dot_month"])
            year = g["iso_year"] or g["year"] or g["dot_year"]
        found[f"date:{year}-{month:02d}"] = m.group(0).strip(" -–—")
    return found, DATE.sub(PLACEHOLDER, text)


YEAR_ALONE = re.compile(r"(?:19|20)\d\ds?")
DAY = re.compile(  # the day of a full date: 4 March, 4th of March, March 4, 2024 and 2024-03-04
    rf"\b\d{{1,2}}(?:st|nd|rd|th)?\s+(?:of\s+)?(?={MONTH}\b)"
    rf"|\b(?P<before>{MONTH})\s+\d{{1,2}}(?:st|nd|rd|th)?,?(?=\s+\d{{4}}\b)"
    r"|(?<=\b\d{4}-\d\d)-\d\d\b",
    re.IGNORECASE,
)


def has_count(text: str) -> bool:
    """Whether the text holds a number that isn't part of a date: `40%`, `six` or `2,024`, but not `2024`, `1990s` or
    `4 March 2024`."""
    text = _dates(DAY.sub(lambda m: m["before"] or "", text))[1]
    return NUMBER_WORD.search(text) is not None or any(not YEAR_ALONE.fullmatch(m.group(0)) for m in NUMBER.finditer(text))


def _facts(text: str, title: bool = False) -> dict[str, str]:
    """The facts in a line: normalized form -> as written."""
    facts, text = _dates(text)
    facts |= _numbers(text)
    text = NUMBER.sub(PLACEHOLDER, text)  # so `12k` isn't read again as a name
    sentence_start = not title
    # Split keeping the separators: only whitespace after a full stop starts a sentence ("Corp., Kafka" goes on).
    pieces = re.split(f"({WORD_SPLIT.pattern})", text)
    for word, after in zip(pieces[::2], [*pieces[1::2], ""], strict=True):
        if not word:
            continue  # punctuation-only pieces still count: a lone "." left where a number was ends a sentence
        if _is_name(word, sentence_start):
            core = word.strip(EDGE_PUNCTUATION)
            facts.setdefault(_name_key(core), core)
        sentence_start = not title and word.endswith(SENTENCE_END) and not after.strip()  # "Corp. | Kafka" goes on
    return facts


def unbacked(text: str, source: str, title: bool = False) -> list[str]:
    """The facts in `text` (as written) that `source` doesn't hold, by the same rules as a cited line.
    With `title`, a capital on the first word counts as a name too, as in a title."""
    known = _known(source)
    return [shown for key, shown in _facts(text, title).items() if not _is_known(key, known)]


def quoted_in(quote: str, source: str) -> bool:
    """Whether `source` holds `quote`, ignoring case, spacing, and which quote marks and dashes are used."""
    return _loose_key(quote) in _loose_key(source)


TYPOGRAPHIC_TO_ASCII = str.maketrans({c: '"' for c in "“”„«»"} | {c: "'" for c in "‘’‚"} | {c: "-" for c in "‐‑‒–—−"})


def _loose_key(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).translate(TYPOGRAPHIC_TO_ASCII)
    return " ".join(text.lower().split())


def _known(text: str) -> set[str]:
    """Everything a line citing this text may use: its dates, numbers and words, in normalized form.

    A date's year counts on its own too, so "since 2021" is backed by `start: 2021-03`."""
    dates, rest = _dates(text)  # numbers are read from the rest, so the 03 in 2024-03 backs no count
    years = {f"number:{key[5:9]}" for key in dates}
    return set(dates) | years | set(_numbers(rest)) | {_name_key(w.strip(EDGE_PUNCTUATION)) for w in _words(text)}


def _name_key(word: str) -> str:
    """A word in the form it is compared in: lowercase, without a possessive ("Google's" -> "google")."""
    word = word.lower()
    return word[:-2] if word.endswith(("'s", "’s")) else word


def _is_known(key: str, known: set[str]) -> bool:
    """Whether a fact is backed. A plural is backed by its singular and the other way round (APIs, API)."""
    return key in known or (key.endswith("s") and key[:-1] in known) or f"{key}s" in known


ID_FIELDS = {"id", "proof"}


def _source_text(entry) -> str:
    """Every value written in an entry, its bullets included, except the IDs."""
    if isinstance(entry, str):
        return entry
    values = []

    def walk(value):
        if isinstance(value, dict):
            for key, v in value.items():
                if key not in ID_FIELDS:
                    walk(v)
        elif isinstance(value, list):
            for v in value:
                walk(v)
        elif value is not None:
            values.append(str(value))

    walk(entry.model_dump())
    return "\n".join(values)


# What a line may cite that is about the job and not the user, and why it fails in a document that may not cite it.
JOB_SOURCES = {
    "job": "cites `job`, but only a cover letter or an application answer may cite `job`. Here every fact must come from the profile.",
    "job-description": "cites `job-description`, but only an application answer may cite `job-description`.",
}


def _check(line: Line, profile: Profile, extra_sources: dict, common: str, work: bool, apart: tuple, skills: set[str]) -> Result:
    if not line.claim:
        return Result(line, "unchecked")
    if not line.cites:
        stated = [f"`{w}`" for w in sorted(_facts(line.text, line.title).values(), key=line.text.find)]
        if not stated:
            return Result(line, "fail", ["cites no profile entries. Every claim must cite the entries it comes from."])
        named = ", ".join(stated[:-1]) + f" and {stated[-1]}" if len(stated) > 1 else stated[0]
        return Result(line, "fail", [
            f"cites no profile entries, so {named} cannot be checked. Cite the entries they come from, or leave them out."
        ])
    def entry(i):
        return extra_sources[i] if i in extra_sources else profile.get(i)

    unknown = [i for i in line.cites if entry(i) is None]
    reasons = [JOB_SOURCES.get(i, f"cites `{i}`, but no profile entry has that ID.") for i in unknown]
    alone = next((i for i in line.cites if i in apart), None)
    others = [f"`{i}`" for i in line.cites if i not in (alone, "job")]
    if alone and others:
        reasons.append(f"cites `{alone}` together with {', '.join(others)}, so a fact from `{alone}` could read as something you did. "
                       "Split it into two lines.")
    cited = [i for i in line.cites if i not in unknown]
    # A line that cites more than skills is about something the user did: a skill backs it only
    # if the line also cites an entry in the skill's proof. A list of skills is backed by the skills.
    unproven = set()
    about_work = [i for i in cited if i not in skills and i not in extra_sources]
    if about_work or work:
        related = set().union(*(profile.family(i) for i in about_work))  # a role and its bullets prove alike
        unproven = {i for i in cited if i in skills and not set(profile.get(i).proof) & related}
    texts = [_source_text(entry(i)) for i in cited if i not in unproven]
    known = _known("\n".join([*texts, common]))
    from_unproven = {i: _known(_source_text(profile.get(i))) for i in sorted(unproven)}
    for key, shown in _facts(line.text, line.title).items():
        if _is_known(key, known):
            continue
        skill = next((i for i, k in from_unproven.items() if _is_known(key, k)), None)
        if skill:
            reasons.append(f"`{shown}` comes only from the skill `{skill}`, and no cited entry is in its proof. Cite an entry that shows it, or leave it out.")
        else:
            hint = " `job` backs only the company and role names." if "job" in cited and "job-description" not in cited else ""
            reasons.append(f"`{shown}` is not in the cited entries ({', '.join(cited)}).{hint}")
    return Result(line, "fail" if reasons else "pass", reasons)


def check_lines(lines: list[Line], profile: Profile, extra_sources: dict | None = None, common: str = "", work: bool = False,
                apart: tuple = ()) -> list[Result]:
    """Check each line against the profile entries it cites. `extra_sources` names other parts of the profile a
    line may cite here, such as {"preferences": profile.preferences} for a fit report's reason. `common` is
    text whose words any line may use without citing it, such as a fit report's verdict words. With `work`,
    every line is about work done, so a skill backs it only with an entry in its proof (fit report evidence).
    `apart` names the extra sources that say nothing about what the user did: a line citing one may cite nothing else but `job`."""
    skills = {e.id for e in profile.sections.get("skills", [])}
    return [_check(line, profile, extra_sources or {}, common, work, apart, skills) for line in lines]


def as_line(node) -> Line | None:
    """A `{"text", "cites"}` object as a line, or None if it isn't exactly that."""
    if not isinstance(node, dict) or set(node) != {"text", "cites"} or not isinstance(node["text"], str):
        return None
    if not isinstance(node["cites"], list) or not all(isinstance(c, str) for c in node["cites"]):
        return None
    return Line(node["text"], node["cites"])


TITLE_FIELDS = {"headline", "title", "meta", "dates"}
QUESTION_PLACE = re.compile(r"answers\[\d+\]\.question")


def check_document(document, profile: Profile, extra_sources: dict | None = None, letter: bool = False,
                   apart: tuple = ()) -> list[tuple[str, Result]]:
    """Check every line in a generated document, and that nothing else in it would be printed unchecked.

    A line is an object with exactly `text` (a string) and `cites` (a list of IDs). The only other text
    allowed is a `heading` and the `title` label of an item that holds just `title` and `text` (like a
    skill group). A heading or label cites nothing, so its names and numbers must be somewhere in the
    profile (or be a usual CV section word). Any other text, number or malformed line fails, so nothing
    reaches the page unchecked. A document laid out in a way the renderer can't print fails too, so a
    document that passes is safe to render.
    Returns each line's place in the document (like `sections[0].items[2].bullets[1]`) with its result."""
    found: list[tuple[str, Line | Result]] = []
    never_use = profile.preferences.never_use if profile.preferences else []
    labels = {_plain(c) for c in profile.comments}  # the comment lines a label may be

    def malformed(where: str, node, why: str):
        found.append((where, Result(Line(str(node)), "fail", [why])))

    def walk(node, where: str):
        if isinstance(node, dict) and "text" in node and not isinstance(node["text"], (dict, list)):
            cites = node.get("cites")
            if set(node) != {"text", "cites"} or not isinstance(node["text"], str):
                malformed(where, node, 'a line has exactly two fields, `text` (a string) and `cites` (a list of IDs).')
            elif not isinstance(cites, list) or not all(isinstance(c, str) for c in cites):
                malformed(where, node, "`cites` must be a list of entry IDs.")
            else:
                found.append((where, Line(node["text"], cites, title=where.rsplit(".", 1)[-1] in TITLE_FIELDS)))
        elif isinstance(node, dict):
            is_label_item = set(node) == {"title", "text"}
            for key, value in node.items():
                here = f"{where}.{key}" if where else key
                if isinstance(value, str) and QUESTION_PLACE.fullmatch(here):
                    continue  # the form's own words, shown above the answer: not something the user says
                if isinstance(value, str) and (key == "heading" or (key == "title" and is_label_item)):
                    result = _with_never_used(_check_label(value, labels, heading=key == "heading"), never_use)
                    if result.status == "fail":  # a heading is not a line: it is listed only when it fails
                        found.append((here, result))
                    continue
                walk(value, here)
        elif isinstance(node, list):
            for n, value in enumerate(node):
                walk(value, f"{where}[{n}]")
        else:
            malformed(where, node, 'plain text would be printed unchecked: write it as a line, {"text": ..., "cites": [...]}.')

    walk(document, "")
    already_failed = {where for where, item in found if isinstance(item, Result) and item.status == "fail"}
    for where, why in _layout_problems(document):
        if where not in already_failed:
            found.append((where, Result(Line("wrong layout", claim=False), "fail", [why])))
    if letter:  # a letter's courtesies ("I'd welcome the chance to talk") state nothing, so they need no cites
        found = [(where, Line(item.text, claim=False) if isinstance(item, Line) and not item.cites and not _facts(item.text) else item)
                 for where, item in found]
    lines = [item for _, item in found if isinstance(item, Line)]
    checked = iter(check_lines(lines, profile, extra_sources, apart=apart))
    return [(where, _with_never_used(next(checked), never_use) if isinstance(item, Line) else item) for where, item in found]


SPACE_OR_DASH = r"[\s\-‐‑‒–—]+"


@lru_cache(maxsize=256)
def _never_use_pattern(phrase: str) -> re.Pattern:
    """A word or phrase from `never_use`, matched whole and in any case, with any spacing or dash between its words,
    and in its plural or possessive too: `co-founder` matches "Co-Founders" and "co founder", but not "cofounder"."""
    return re.compile(whole_words(phrase, SPACE_OR_DASH, suffix="(?:['’]s|s)?"), re.IGNORECASE)


def _with_never_used(result: Result, never_use: list[str]) -> Result:
    """The result, failed with a reason for each word or phrase from `never_use` its text uses (a heading or a line
    that states nothing included: the word would still be printed)."""
    text = unicodedata.normalize("NFKC", result.line.text)
    reasons = [
        f"uses `{m.group(0)}`, which your preferences say a document must never use (`never_use`). Reword it, or remove "
        f"`{phrase}` from `never_use` in preferences.yaml."
        for phrase in never_use if (m := _never_use_pattern(phrase).search(text))
    ]
    return Result(result.line, "fail", [*result.reasons, *reasons]) if reasons else result


ITEM_FIELDS = ("title", "dates", "meta", "text", "bullets")


def _layout_problems(document: dict) -> list[tuple[str, str]]:
    """Every place where the document isn't laid out the way the renderer prints it, with the fix.

    A CV is an optional `headline` line and `sections`, each a `heading` and a list of `items`. A letter is
    `paragraphs`, a list of lines. Application answers are `answers`, each a `question` and its `answer`, a list of
    lines. A field by any other name would be dropped from the page without a word."""
    problems: list[tuple[str, str]] = []

    def is_line(node) -> bool:
        return isinstance(node, dict) and isinstance(node.get("text"), str)

    def lines(node, where: str):
        if not isinstance(node, list):
            problems.append((where, 'must be a list of lines: [{"text": ..., "cites": [...]}, ...].'))
            return
        problems.extend((f"{where}[{n}]", 'must be one line: {"text": ..., "cites": [...]}.') for n, line in enumerate(node) if not is_line(line))

    def unknown_fields(node: dict, allowed: tuple, where: str):
        problems.extend(
            (f"{where}.{key}" if where else key, f"would not be printed: the fields here are {', '.join(f'`{a}`' for a in allowed)}.")
            for key in node if key not in allowed
        )

    if "paragraphs" in document:
        unknown_fields(document, ("paragraphs",), "")
        lines(document["paragraphs"], "paragraphs")
        return problems
    if "answers" in document:
        unknown_fields(document, ("answers",), "")
        if not isinstance(document["answers"], list):
            return [*problems, ("answers", 'must be a list of answers: [{"question": ..., "answer": [...]}, ...].')]
        for n, item in enumerate(document["answers"]):
            here = f"answers[{n}]"
            if not isinstance(item, dict):
                problems.append((here, 'must be an answer: {"question": ..., "answer": [...]}.'))
                continue
            unknown_fields(item, ("question", "answer"), here)
            if not isinstance(item.get("question"), str) or not item["question"].strip():
                problems.append((f"{here}.question", "must be the question's text, in the form's exact words."))
            if item.get("answer") == []:
                problems.append((f"{here}.answer", "is empty. Write the answer's lines, or leave the question out."))
            lines(item.get("answer"), f"{here}.answer")
        return problems
    unknown_fields(document, ("headline", "sections"), "")
    if "headline" in document and not is_line(document["headline"]):
        problems.append(("headline", 'must be one line: {"text": ..., "cites": [...]}.'))
    sections = document.get("sections", [])
    if not isinstance(sections, list):
        problems.append(("sections", 'must be a list of sections: [{"heading": ..., "items": [...]}, ...].'))
        return problems
    for s, section in enumerate(sections):
        here = f"sections[{s}]"
        if not isinstance(section, dict):
            problems.append((here, 'must be a section: {"heading": ..., "items": [...]}.'))
            continue
        unknown_fields(section, ("heading", "items"), here)
        if not section.get("heading") or not (isinstance(section["heading"], str) or is_line(section["heading"])):
            problems.append((f"{here}.heading", "every section needs a heading, such as `Experience`."))
        items = section.get("items")
        if not isinstance(items, list):
            problems.append((f"{here}.items", "must be a list of items."))
            continue
        for i, item in enumerate(items):
            place = f"{here}.items[{i}]"
            if not isinstance(item, dict):
                problems.append((place, f"must be an item, an object with any of {', '.join(f'`{f}`' for f in ITEM_FIELDS)}."))
                continue
            if is_line(item):  # a bare line as an item prints as a paragraph
                continue
            unknown_fields(item, ITEM_FIELDS, place)
            for name in ("title", "dates", "meta", "text"):
                if name in item and not is_line(item[name]) and not (name == "title" and isinstance(item[name], str)):
                    problems.append((f"{place}.{name}", 'must be one line: {"text": ..., "cites": [...]}.'))
            if "bullets" in item:
                lines(item["bullets"], f"{place}.bullets")
    return problems


# Words a CV uses to name its own sections: a heading made of them states nothing about the user.
SECTION_WORDS = set(
    "about achievements awards career certifications competencies contact core education employment experience "
    "expertise history interests key languages other professional profile projects publications qualifications "
    "selected skills summary technical tools volunteering work".split()
)


def _check_label(text: str, labels: set[str], heading: bool) -> Result:
    """A heading or label cites nothing, so it may state nothing: it is either made only of usual CV section
    words (Technical Skills), or, for a label, exactly a comment line in the profile (a skill group, `# AI & LLMs`)."""
    words = [w.strip(EDGE_PUNCTUATION).lower() for w in _words(text) if w.strip(EDGE_PUNCTUATION) not in ("&", "and")]
    if words and all(w in SECTION_WORDS for w in words):
        return Result(Line(text, claim=False), "pass")
    if not heading and _plain(text) in labels:
        return Result(Line(text, claim=False), "pass")
    if heading:
        why = "A heading can only name a usual CV section (like Experience or Technical Skills). Write anything else as a cited line."
    else:
        why = "A label must match a comment line in your profile exactly (a skill group in skills.yaml, like `# AI & LLMs`), or be written as a cited line."
    return Result(Line(text, claim=False), "fail", [f"`{text}`: {why}"])


def _plain(text: str) -> str:
    return " ".join(text.lower().split())


@dataclass(frozen=True)
class Unsupported:
    """A fact in the profile that the original CV doesn't contain."""

    file: str
    entry: str | None
    fact: str


def check_source(profile: Profile, source_text: str) -> list[Unsupported]:
    """Every fact in the profile that isn't in the CV it was imported from.

    Preferences and stories are left out (the user writes them; the CV doesn't hold them), and so are IDs,
    references and link labels (never printed: the CV shows the address). A short field (a name, title or skill) is copied
    whole, so every word in it must be in the CV. An address (URL, email) must appear whole."""
    known = _known(source_text)
    found: list[Unsupported] = []

    def report(file: str, entry: str | None, prose: list[str], short: list[str] = (), addresses: list[str] = ()):
        facts = [fact for value in prose for fact in _facts(value).items()]
        for value in short:
            facts += _facts(value).items()
            words = (w.strip(EDGE_PUNCTUATION) for w in _words(value))
            facts += [(_name_key(w), w) for w in words if any(c.isalpha() for c in w) and w.lower() != "present"]
        reported = set()
        for key, shown in facts:
            if key not in reported and not _is_known(key, known):
                found.append(Unsupported(file, entry, shown))
                reported.add(key)
        flagged = (re.sub(r"^[a-z]+://", "", a, flags=re.IGNORECASE).rstrip("/") for a in addresses if not _address_in(_address(a), source_text))
        found.extend(Unsupported(file, entry, a) for a in flagged)  # as the profile writes it, so the user can find it

    for name, entries in profile.sections.items():
        if name in USER_WRITTEN:
            continue
        for entry in entries:
            report(f"{name}.yaml", entry.id, *_field_values(entry))
            for bullet in getattr(entry, "bullets", []):
                report(f"{name}.yaml", bullet.id, [bullet.text])
    if profile.contact:
        report("contact.yaml", None, *_field_values(profile.contact))
    return found


USER_WRITTEN = {"stories"}  # sections the import doesn't copy from the CV
PROSE_FIELDS = {"text"}
ADDRESS_FIELDS = {"url", "email"}
NOT_FACTS = ID_FIELDS | {"bullets", "label"}


def _address(value: str) -> str:
    """An address as a CV usually prints it: HTTPS://WWW.GitHub.com/x/ -> github.com/x."""
    value = re.sub(r"^[a-z]+://", "", value.strip().lower())
    return value.removeprefix("www.").rstrip("/")


def _address_in(address: str, text: str) -> bool:
    """Whether the whole address is in the text: github.com/maya is not in github.com/mayalin.

    The text may print it with a scheme, `www.` or a trailing slash: https://www.github.com/maya/."""
    pattern = rf"(?<![\w.@/-])(?:[a-z]+://)?(?:www\.)?{re.escape(address)}/?(?![\w/@-]|\.\w)"
    return re.search(pattern, text, re.IGNORECASE) is not None


def _field_values(model) -> tuple[list[str], list[str], list[str]]:
    """The fields that hold facts: prose (like a story's result), short values (names, titles) and addresses."""
    prose, short, addresses = [], [], []

    def add(field_name: str, value):
        if value is None:
            return
        if field_name in ADDRESS_FIELDS:
            addresses.append(str(value).strip())
        else:
            (prose if field_name in PROSE_FIELDS else short).append(str(value))

    for field_name, value in model.model_dump(exclude=NOT_FACTS).items():
        for item in value if isinstance(value, list) else [value]:
            if isinstance(item, dict):  # a link: {label, url}
                for key, inner in item.items():
                    if key not in NOT_FACTS:
                        add(key, inner)
            else:
                add(field_name, item)
    return prose, short, addresses
