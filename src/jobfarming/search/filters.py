"""Search filters from the user's preferences, checked before Claude judges a job's fit.

`years_required` reads the years of experience a job description asks for, by rules only, no model (credits in
THIRD_PARTY_NOTICES.md). A job counts as
over the user's limit only when it states a clear, required, overall figure and even its lowest reading is over it.
A preferred-only or skill-only figure, a ceiling, someone else's experience, years offered instead of a degree, a
figure with "or an equivalent combination" and one under a heading the parser doesn't know never count: a wrong Skip
costs the user a real job, a wrong pass costs a glance at the fit report."""

import math
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date
from functools import lru_cache
from urllib.parse import urlsplit

from jobfarming.basics import iso_day, whole_words
from jobfarming.search.job_systems import html_to_text

WORD_NUMBERS = {
    "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9,
    "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15, "sixteen": 16,
    "seventeen": 17, "eighteen": 18, "nineteen": 19, "twenty": 20,
}
_NUM = r"(?:\d{1,2}(?:\.\d)?|" + "|".join(WORD_NUMBERS) + ")"
_RESTATED = r"(?:\s*\(\s*\d{1,2}\s*\+?\s*\))?"  # "five (5)": a spelled number restated in digits
_PLUS = r"(?:\s*\+|[\s-]*plus\b)?"
_OR_MORE = r"(?:\s+or\s+(?:more|greater|longer))?"
_MENTION = re.compile(
    rf"\b(between\s+)?({_NUM}){_RESTATED}{_PLUS}{_OR_MORE}"
    rf"(?:\s*(?:-|–|—|to|and)\s*({_NUM}){_RESTATED}{_PLUS})?"
    r"[\s-]*(years?|yrs?|months?)\b",
    re.I,
)
# "a year of experience", "one full year": only with experience named right after ("$100K a year" is pay).
_SINGLE_YEAR = re.compile(r"\b(?:a|an|one)\s+(?:full\s+)?year\b", re.I)
_SINGLE_YEAR_TRAIL = re.compile(r"(?:'s|')?(?:\s+(?:of\s+)?(?:[\w/&-]+\s+){0,3}?(?:experience|exp)\b|\s+(?:in|as|working|managing|leading)\b)", re.I)

# What may follow "years" for the mention to be about experience. A dash counts only when spaced.
_EXPERIENCE_TRAIL = re.compile(
    r"(?:\s+[-—–]|(?:'s|')?\s*(?:\+\s*)?(?:of\b|in\b|as\b|at\b|on\b|within\b|across\b|working|leading|managing|building|doing"
    r"|designing|developing|running|owning|delivering|supporting|selling|practicing|practising|teaching|serving|consulting"
    r"|operating|(?:[\w/&-]+\s+){1,3}(?:experience|exp)\b|experience|exp\b|professional|relevant|related|direct|hands|industry"
    r"|work\b|progressive|combined|total|post|full[- ]time|practical|prior|previous|demonstrated|proven|minimum|min\b|or more"
    r"|or greater|or longer|plus\b|\(|\)|,|;|:|\.|$|and\b|with\b|using\b|required|preferred))",
    re.I,
)
_NON_EXPERIENCE_OF = re.compile(
    r"(?:'s|')?\s*of\s+(?:age|college|university|school|schooling|education|study|studies|service|history|data|operations?"
    r"|growth|existence|tenure|employment with us)\b", re.I)
# Words right before the number that make it a time window, not a requirement.
_WINDOW_LEAD = re.compile(r"\b(?:within|after|every|per|ago|the (?:first|next|last|past)|(?:first|next|last|past)|in the|for the"
                          r"|over the|up to the|aged?|age of)\s*$", re.I)
# A ceiling, never a floor: "up to 10 years", "6 years or less", "5 years maximum".
_CEILING_LEAD = re.compile(r"\b(?:up to|less than|fewer than|no more than|not more than|under|at most|maximum of|max(?:imum)?\.?)\s*$", re.I)
_CEILING_TRAIL = re.compile(r"(?:'s|')?\s*(?:\+\s*)?(?:of\s+)?(?:[\w/&-]+\s+){0,4}?(?:experience\s+)?(?:or (?:less|fewer|under)|maximum|max\b|at most|at the most)", re.I)
# Sentences about something other than the candidate's experience.
_NOT_A_REQUIREMENT = re.compile(
    r"\b(?:year[- ]over[- ]year|years? old|years? of age|ago\b|founded|anniversary|in business|vest(?:s|ed|ing)?\b"
    r"|contract (?:term|length|duration)|fixed[- ]term|warranty|retention bonus|sabbatical|parental leave|commitment of"
    r"|\d+[- ]year (?:degree|program|programme|course|plan|contract|term|appointment)"
    r"|(?:four|two|three)[- ]year (?:degree|college|university|program))", re.I)
# Someone else's experience: engineers you'll work with, the people you'll manage, a team's average.
_THIRD_PARTY_LEAD = re.compile(
    r"\b(?:engineers|experts|colleagues|peers|leaders|mentors|teammates|team members|veterans|specialists|founders|partners"
    r"|advisors|people)\s+(?:with|who have|who bring|having)\s+(?:over\s+|more than\s+|a combined\s+|decades and\s+)?$", re.I)
# "Globex has 12 years", "The hiring manager has 15 years": someone named before "has" (a bare "Has 5+ years" item is
# the candidate).
_SOMEONE_HAS = re.compile(r"^\s*\S.*\b(?:has|have|had|brings?|boasts?)\s+(?:over\s+|more than\s+|nearly\s+|almost\s+|close to\s+)?$", re.I)
_THIRD_PARTY_SENTENCE = re.compile(r"\b(?:alongside|learn from|mentored by|surrounded by|led by)\b", re.I)
_THIRD_PARTY_AVERAGE = re.compile(r"\baverag(?:e|es|ing)\s+(?:of\s+)?(?:over\s+|more than\s+)?$", re.I)
_THIRD_PARTY_OBJECT = re.compile(
    r"\b(?:manag\w*|lead|leading|supervis\w*|support\w*|serv(?:e|es|ing)|coach\w*|mentor(?:s|ing)?|hir(?:e|es|ing)|recruit\w*"
    r"|sourc(?:e|es|ing)|interview\w*|team of|group of)\b[^.;]{0,50}\b[a-z]+s\s+with\s+(?:over\s+|more than\s+)?$", re.I)
# The company speaking ("our team has 50 years"), case-sensitive so "a US multinational" isn't "us".
_COMPANY_VOICE = re.compile(r"\b(?:[Ww]e|[Ww]e've|[Ww]e're|[Oo]ur|us)\b")
_CANDIDATE_HAS = re.compile(r"\byou(?:'ve| have| bring| possess|'ll (?:need|have|bring)| will (?:need|have|bring)| should have| must have)\b", re.I)
_CANDIDATE_VOICE = re.compile(r"\b(?:you|your|candidate|applicant|required|requirements?|minimum|must|should|ideal(?:ly)?|qualif\w*"
                              r"|looking for|seeking|need)\b", re.I)

_PREFERRED_CUE = re.compile(
    r"\b(?:prefer(?:red|ably|ence)?|nice[- ]to[- ]have|bonus|a (?:big |huge |strong )?plus|is a plus|are a plus|ideally|desired"
    r"|desirable|advantageous|would be (?:great|nice|helpful|ideal)|is helpful|not required|extra credit|stand out)\b", re.I)
_TRAILING_PREFERRED = re.compile(r"\b(?:preferred|desired|desirable|a (?:big |huge |strong )?plus|nice[- ]to[- ]have|helpful|advantageous)\W*$", re.I)
# ", ideally in SaaS" after a figure says what kind of experience is preferred: the figure itself is still required.
_PREFERRED_KIND = re.compile(r",\s*(?:ideally|preferably|bonus)\s+(?=\w)", re.I)
_REQUIRED_CUE = re.compile(r"\b(?:require[ds]?|requirements?|minimum|must|at least|basic qualifications?|mandatory|essential|need(?:ed|s)?)\b", re.I)

_DEGREE_WORD = re.compile(r"\b(?:degree|bachelor'?s?|master'?s?|mba|ph\.?\s?d|doctorate|b\.?s\.?|b\.?a\.?|m\.?s\.?|m\.?a\.?|bsc|msc"
                          r"|undergraduate|graduate|advanced degree|diploma)\b", re.I)
_DEGREE_SUBSTITUTE_AFTER = re.compile(r"[^.;]{0,50}\b(?:in lieu of|instead of|in place of|as a substitute|equivalent to a degree|without a degree)", re.I)
_DEGREE_SUBSTITUTE_OWN = re.compile(r"(?:'s|')?\s*(?:of\s+)?(?:\w+\s+){0,2}?equivalent\b", re.I)
_DEGREE_OR_BEFORE = re.compile(r"\b(?:degree|bachelor'?s?|diploma|b\.?s\.?|b\.?a\.?|bsc)\b[^.;]{0,40}\bor\s+(?:an?\s+)?(?:equivalent\s+)?"
                               r"(?:combination\s+of\s+)?(?:at least\s+|a minimum of\s+|minimum of\s+)?$", re.I)
_SUB_LEAD = re.compile(r"\b(?:including|incl\.?|of which|of those|of this|within that|with at least|out of which)\s*(?:at least\s+|a minimum of\s+)?$", re.I)
# "with a Bachelor's" names the degree the figure goes with, not a skill.
_DEGREE_TRAIL = re.compile(r"(?:'s|')?\s*(?:\+\s*)?(?:of\s+(?:\w+\s+){0,2}?)?(?:experience\s+)?(?:with|and|plus|\+)\s+(?:an?\s+|the\s+)?"
                           r"(?:relevant\s+|related\s+)?(?:degree|bachelor|master|mba|ph\.?\s?d|doctorate|b\.?s\b|b\.?a\b|m\.?s\b|m\.?a\b"
                           r"|bsc|msc|advanced|graduate|undergraduate)", re.I)
_SKILL_TRAIL = re.compile(r"(?:'s|')?\s*(?:\+\s*)?(?:of\s+)?(?:(?:hands[- ]on|direct|professional|practical|relevant|production|commercial)\s+)?"
                          r"(?:experience\s+)?(?:with|using|programming|coding|writing|scripting)\b", re.I)
# "5+ years of Python", "4+ years of C++ development", "3+ years of experience in SQL": a named skill, written as a
# proper noun or with a symbol, with no other words before the sentence goes on. `_GENERIC_SKILL` are fields, not skills.
_NAMED_SKILL = re.compile(r"(?:'s|')?\s*(?:\+\s*)?(?:of\s+(?:experience\s+in\s+)?|of\s+\w+\s+experience\s+in\s+)"
                          r"(?:(?:hands[- ]on|direct|professional|practical|production|commercial)\s+)?"
                          r"(\.?[A-Za-z][\w.]*[+#]*)(?:\s+(?:experience|development|programming|coding))?(?=\s*(?:[,;:.()]|$)|\s+(?:and|or)\b)", re.I)
_GENERIC_SKILL = {
    "experience", "professional", "relevant", "industry", "work", "software", "engineering", "product", "design", "sales",
    "marketing", "management", "leadership", "related", "technical", "progressive", "prior", "total", "combined", "post",
    "backend", "frontend", "data", "research", "consulting", "operations", "finance", "program", "project", "customer",
    "business", "people", "team", "it", "security", "infrastructure", "analytics", "strategy", "startup", "enterprise",
    # Fields, disciplines and roles written short or as a proper noun: "3+ years of PM experience" is the candidate's.
    "pm", "tpm", "apm", "gpm", "pmm", "ux", "ui", "qa", "sre", "devops", "mlops", "devrel", "saas", "b2b", "b2c", "fintech",
    "edtech", "healthtech", "ecommerce", "hr", "ml", "ai", "gtm", "revops", "bizops", "ops",
}
# "or an equivalent combination of education and experience": another way to qualify.
_EQUIVALENT_COMBINATION = re.compile(r"\bequivalent combination\b|\bor (?:an? )?equivalent (?:amount|level|mix) of\b"
                                     r"|\bcombination of (?:education|training) and (?:work )?experience\b", re.I)
_NO_EXPERIENCE = re.compile(r"\bno (?:prior |previous )?(?:work |professional |industry )?experience (?:is )?(?:required|necessary|needed)\b", re.I)

_PREFERRED_HEADING = re.compile(r"\b(?:prefer|nice[- ]to[- ]have|good[- ]to[- ]have|great[- ]to[- ]have|bonus|desir|plus|ideal|extra credit"
                                r"|stand out|even better|would be (?:great|nice)|great if|added advantage|differentiat|love to see|also have)", re.I)
_REQUIRED_HEADING = re.compile(r"\b(?:require|minimum|basic|must|qualif|what you(?:'ll)? (?:need|bring)|you (?:have|bring)|looking for"
                               r"|about you|who you are|experience|skills)", re.I)
_LIST_MARKER = re.compile(r"^\s*(?:[-*•·]|\d+[.)])(?:\s+|$)")
_SENTENCE_BREAK = re.compile(r"(?<=[a-z0-9)]{2}[.!?])\s+(?=[A-Z(\"])|;\s+|\s+[•·]\s+")


@dataclass
class Mention:
    """One "N years" figure about the candidate's experience."""
    floor: float
    ceiling: float | None
    kind: str  # required, preferred, or unclear (under a heading the parser doesn't know)
    scope: str  # overall, skill ("3 years with SQL"), degree-substitute ("a degree or 4 years"), or sub ("including 2 managing")
    quote: str  # the sentence it came from
    degree_alt: bool = False  # one of several degree-conditional figures ("7 with a BS or 5 with an MS")
    alternative: bool = False  # the job offers another way to qualify ("or an equivalent combination")


@dataclass(frozen=True)
class YearsRequired:
    status: str  # stated (a required overall figure), preferred-only, skill-only, or none
    min: float | None  # the lowest required overall floor
    max: float | None  # its upper bound, when it is a range
    confident: bool  # the lowest figure is a hard requirement: no other way to qualify, no unclear section
    display: str  # short form, such as `5+`, `3-5`, `pref 4+`
    quote: str | None = None  # the sentence the lowest required figure came from, to quote as the job's words
    mentions: list[Mention] = field(default_factory=list)


def over_limit(found: YearsRequired, limit: float) -> bool:
    """Whether a job asks for more years than the user's limit: only for a clear required figure whose lowest reading
    is over it."""
    return found.status == "stated" and found.min is not None and found.confident and found.min > limit


def years_required(description: str) -> YearsRequired:
    """The years of experience a job description asks for."""
    mentions: list[Mention] = []
    section, no_experience, previous = "required", False, []  # text before any heading reads as required
    for line, item in _lines(description):
        if _NO_EXPERIENCE.search(line):
            no_experience = True
        heading = _heading_kind(line, item)
        if heading:
            section = "unclear" if heading == "other" else heading
            continue
        for sentence in (s.strip() for s in _SENTENCE_BREAK.split(line)):
            if not sentence:
                continue
            found = _mentions_in(sentence, section)
            if _EQUIVALENT_COMBINATION.search(sentence):
                for m in found or previous:  # its own figures, or the ones just before it
                    m.alternative = True
            mentions += found
            if found:
                previous = found

    gating = [m for m in mentions if m.kind in ("required", "unclear") and m.scope == "overall"]
    if not gating and no_experience:
        return YearsRequired("stated", 0, None, True, "0+", None, mentions)
    if not gating:
        for status, kind, scope, label in (("preferred-only", "preferred", "overall", "pref"), ("skill-only", "required", "skill", "skill")):
            matching = [m for m in mentions if m.kind == kind and m.scope == scope]
            if matching:
                return YearsRequired(status, None, None, False, f"{label} {_range(min(matching, key=lambda m: m.floor))}", None, mentions)
        return YearsRequired("none", None, None, False, "none stated", None, mentions)

    lowest = min(gating, key=lambda m: m.floor)
    floors = sorted({m.floor for m in gating})
    display = _range(lowest)
    if len(floors) > 1:
        display = "/".join(_number(f) for f in floors) + ("+ by degree" if all(m.degree_alt for m in gating) else "+")
    alternative = any(m.alternative for m in gating)
    unclear = any(m.kind == "unclear" and m.floor == lowest.floor for m in gating)
    if alternative:
        display += " or equivalent"
    return YearsRequired("stated", lowest.floor, lowest.ceiling, not alternative and not unclear, display, lowest.quote, mentions)


_MARKUP = re.compile(r"</?(?:p|br|li|ul|ol|div|span|h[1-6]|strong|em|b|i|u|a|table|tr|td|th|section|article|header|footer)"
                     r"(?:\s[^<>]*)?/?>|<!--", re.I)


def _lines(text: str) -> list[tuple[str, bool]]:
    """Each non-empty line, without its list marker, and whether it was a list item. A marker alone on its line (an
    item whose text starts the next line) makes the next line the item."""
    if _MARKUP.search(text or ""):  # not any `<word>`: `Map<String>` or `<jobs@acme.example>` is plain text
        text = html_to_text(text)
    lines, marker = [], False
    for raw in re.split(r"\r?\n", re.sub(r"[^\S\r\n]+", " ", (text or "").replace("’", "'").replace("‘", "'"))):
        item = bool(_LIST_MARKER.match(raw))
        rest = _LIST_MARKER.sub("", raw, count=1).strip()
        if not rest:
            marker = marker or item
            continue
        lines.append((rest, item or marker))
        marker = False
    return lines


def _heading_kind(line: str, item: bool) -> str | None:
    """preferred, required or other for a line that is a section heading; None for a line of text."""
    bare = re.sub(r"\s*\([^)]*\)\s*", " ", line).strip()  # "Preferred Qualifications (any 2 of the following)"
    if len(bare) > 120:  # too long for either kind below: most lines of a description, so checked first
        return None
    digit = re.search(r"\d", bare) or _MENTION.search(bare) or _SINGLE_YEAR.search(bare)  # "Five years of sales experience"
    # A lead-in that introduces a preferred list, however long ("It would be great if you also have the following").
    if len(bare) <= 120 and not digit and _PREFERRED_HEADING.search(bare) and re.search(r"(?::|\bfollowing\b[\w\s]*)$", bare, re.I):
        return "preferred"
    if len(bare) > 60 or digit:
        return None
    if not bare.endswith(":") and (len(bare.split()) > 6 or re.search(r"[.!?]$", bare)):
        return None
    if _PREFERRED_HEADING.search(bare):
        known = "preferred"
    elif _REQUIRED_HEADING.search(bare) and not re.match(r"additional\b", bare, re.I):  # may be either: unclear
        known = "required"
    else:
        known = None
    if re.search(r"\d", line) and not known:  # "Ability to travel (50%+)" is an item, not a heading
        return None
    # "Excellent communication skills" or "Experience in fintech" under Preferred are items holding a heading word.
    if known == "required" and ((item and not bare.endswith(":")) or re.match(r"experience (?:in|with|of)\b", bare, re.I)):
        return None
    return known or "other"


def _mention_kind(sentence: str, at: int, fallback: str) -> str:
    """Required or preferred, from the cue nearest the figure: the last before it, else the first after, else the
    section's."""
    if _TRAILING_PREFERRED.search(sentence):  # "Minimum of 2 years ... preferred"
        return "preferred"
    of_kind = {m.start() + len(m[0]) - len(m[0].lstrip(", ")) for m in _PREFERRED_KIND.finditer(sentence, at)}
    cues = [(m.start(), "preferred") for m in _PREFERRED_CUE.finditer(sentence) if m.start() not in of_kind]
    cues += [(m.start(), "required") for m in _REQUIRED_CUE.finditer(sentence)]
    if not cues:
        if fallback == "unclear":  # under an unknown heading, only a sentence to the candidate is a requirement
            return "required" if _CANDIDATE_HAS.search(sentence) else "unclear"
        return fallback
    before = [c for c in cues if c[0] < at]
    return max(before)[1] if before else min(cues)[1]


_UNIT = re.compile(r"y(?:ea)?rs?|months?", re.I)  # in every figure a mention can be: most sentences have none


def _mentions_in(sentence: str, section: str) -> list[Mention]:
    if not _UNIT.search(sentence) or _NOT_A_REQUIREMENT.search(sentence):
        return []
    if _COMPANY_VOICE.search(sentence) and not _CANDIDATE_VOICE.search(sentence):
        return []
    if _THIRD_PARTY_SENTENCE.search(sentence):
        return []
    found: list[tuple[Mention, int, int]] = []

    def consider(at: int, end: int, floor: float, ceiling: float | None, unit: str) -> None:
        lead, trail = sentence[max(0, at - 40):at], sentence[end:]
        if any(p.search(lead) for p in (_WINDOW_LEAD, _THIRD_PARTY_LEAD, _THIRD_PARTY_AVERAGE, _THIRD_PARTY_OBJECT, _CEILING_LEAD)):
            return
        if _SOMEONE_HAS.match(sentence[:at]) and not _CANDIDATE_VOICE.search(sentence):
            return
        if _CEILING_TRAIL.match(trail) or _NON_EXPERIENCE_OF.match(trail):
            return
        months = unit.lower().startswith("mo")
        if months and not re.match(r"(?:'s|')?\s*(?:of\s+)?(?:\w+\s+){0,3}?experience\b", trail, re.I):
            return
        if not _EXPERIENCE_TRAIL.match(trail):
            return
        if re.match(r"(?:'s|')?\s*(?:[,;:.)]|$)", trail) and not re.search(r"\bexp(?:erience)?\b", sentence, re.I):
            return  # a bare "N years." needs experience named nearby ("Experience: 5+ years")
        scale = 1 / 12 if months else 1
        lo = math.floor(floor * scale * 10 + 0.5) / 10
        hi = None if ceiling is None else math.floor(ceiling * scale * 10 + 0.5) / 10
        if lo > 20:  # company history, not a hiring bar
            return
        if (_DEGREE_OR_BEFORE.search(lead) and not found) or _DEGREE_SUBSTITUTE_AFTER.match(trail) or _DEGREE_SUBSTITUTE_OWN.match(trail):
            scope = "degree-substitute"  # only when no earlier figure in the sentence owns that degree
        elif (_SKILL_TRAIL.match(trail) and not _DEGREE_TRAIL.match(trail)) or _named_skill(trail):
            scope = "skill"
        elif _SUB_LEAD.search(lead) and any(m.scope == "overall" for m, _, _ in found):
            scope = "sub"
        else:
            scope = "overall"
        mention = Mention(_int(lo), _int(hi) if hi is not None and hi > lo else None, _mention_kind(sentence, at, section), scope, sentence)
        found.append((mention, at, end))

    for m in _MENTION.finditer(sentence):
        whole, between, a, b, unit = m.group(0), m.group(1), m.group(2), m.group(3), m.group(4)
        at = m.start()
        if b:
            joiner = re.match(r"(-|–|—|to|and)", whole[re.search(r"(?:-|–|—|to|and)\s*", whole, re.I).start():], re.I)
            if joiner and joiner.group(1).lower() == "and" and not between:  # "3 and 5 years" is two figures
                consider(at + len(whole) - len(unit), at + len(whole), _to_number(b), None, unit)
                continue
        consider(at, at + len(whole), _to_number(a), _to_number(b) if b else None, unit)
    for m in _SINGLE_YEAR.finditer(sentence):
        at = m.start()
        if any(start <= at < stop for _, start, stop in found):
            continue
        if _SINGLE_YEAR_TRAIL.match(sentence[m.end():]):
            consider(at, m.end(), 1, None, "year")

    overall = [(f, at, end) for f, at, end in found if f.scope == "overall"]
    if len(overall) >= 2:  # degree-conditional alternatives: two or more overall figures, each beside a degree
        with_degree = [f for f, at, end in overall if _DEGREE_WORD.search(sentence[max(0, at - 45):end + 45])]
        if len(with_degree) >= 2 and re.search(r"\bor\b|/", sentence, re.I):
            for f in with_degree:
                f.degree_alt = True
    return [f for f, _, _ in found]


def _named_skill(trail: str) -> bool:
    named = _NAMED_SKILL.match(trail)
    if not named:
        return False
    word = named.group(1)
    return word.lower() not in _GENERIC_SKILL and (word[0].isupper() or word[0] == "." or bool(re.search(r"[+#]", word)))


def _to_number(raw: str) -> float:
    return WORD_NUMBERS.get(raw.lower(), None) if raw.lower() in WORD_NUMBERS else float(raw)


def _int(n: float):
    return int(n) if float(n).is_integer() else n


def _number(n: float) -> str:
    return str(_int(n))


def _range(m: Mention) -> str:
    return f"{_number(m.floor)}-{_number(m.ceiling)}" if m.ceiling is not None else f"{_number(m.floor)}+"


@dataclass(frozen=True)
class FilterHit:
    """A job that fails one of the user's search filters."""
    preference: str  # the preference it fails, as named in preferences.yaml
    job_says: str  # the job's own words: the company, the title, or the sentence asking for the years
    reason: str  # one sentence for the user
    forces_skip: bool  # a blocked company or too many years is a deal-breaker; a title without keywords only a warning

    @property
    def deal_breaker(self) -> dict:
        """The hit as a fit report lists it in `deal_breakers`."""
        return {"preference": self.preference, "job_says": self.job_says}


# The reason a FilterHit gives for each preference, one sentence for the user. `{days}` is always a whole number.
REASONS = {
    "blocked_companies": "You blocked {company}: {why}.",
    "max_years_required": "The job asks for {years} years of experience; your limit is {limit}.",
    "title_keywords": "The title has none of your title keywords.",  # not the list: it is in preferences
    "blocked_locations": "The posting's location, {said}, names {place}, one of your blocked locations.",
    "remote_regions": "The posting's location, {said}, names none of your remote regions.",  # not the list: it is in preferences
    "location_text": "The description says “{said}”, naming none of your remote regions.",  # also only_remote_regions
    "blocked_location_phrases": "The description says “{phrase}”, one of your blocked location phrases.",
    "max_posting_age_days": "The posting is {days} days old; your limit is {limit}.",
    "blocked_title_words": "The title has {term}, one of your blocked title words.",
}


# The reasons for a place only the title names ("Engineer (EMEA)"): it isn't the posting's location.
TITLE_REASONS = {"remote_regions": "The title names {said}, none of your remote regions.",
                 "blocked_locations": "The title names {place}, one of your blocked locations."}


def filter_result(hits: list[FilterHit]) -> tuple[str, str | None]:
    """A posting as the pipeline lists it, `passed` or `skipped` (a scan skips every hit), and why it was skipped."""
    return "skipped" if hits else "passed", " ".join(h.reason for h in hits) or None


def _hit(preference: str, job_says: str, forces_skip: bool, **said) -> FilterHit:
    return FilterHit(preference, job_says, REASONS[preference].format(**said), forces_skip)


def _as_pattern(template: str) -> str:
    pieces = re.split(r"\{(\w+)\}", template)  # literal text and placeholder names, in turn
    return "".join(re.escape(piece) if i % 2 == 0 else r"\d+" if piece == "days" else ".*?" for i, piece in enumerate(pieces))


# Reasons earlier scans gave: still the scan's own.
_EARLIER_REASONS = [("remote_regions", "The posting's location, {said}, names none of your remote regions ({regions})."),
                    ("title_keywords", "The title has none of your title keywords: {keywords}."),
                    ("unlisted_age", "Found {days} days ago, and no board or feed a scan reads lists it now; your limit is {limit}."),
                    # Not earlier, but a scan's own too: an age skip restated with a new limit, as old as when found.
                    ("max_posting_age_days", "The posting was {days} days old when found; your limit is {limit}.")]
SAVED_ROLE = "You've already saved this role as a job."  # a scan's reason for a posting of a role saved as a job
# A scan's own reasons that are no preference's: a "title" that is a whole sentence of a posting, and a posting found long
# ago that no board or feed a scan reads lists now, so its age can't be read again.
TITLE_CHARACTERS = 120
SCAN_REASONS = {"long_title": f"The title is over {TITLE_CHARACTERS} characters: not a job title.",
                "unlisted_age": "Found more than {limit} days ago, and no board or feed a scan reads lists it now."}
# A reason as a FilterHit gives it, at the start of a pipeline entry's reason, so a scan can tell its own from one the user wrote.
OWN_REASON = re.compile("|".join(f"(?:{_as_pattern(template)})" for template in [*REASONS.values(), *(t for _, t in _EARLIER_REASONS),
                                                                                    *SCAN_REASONS.values(), *TITLE_REASONS.values()])
                        + f"|{re.escape(SAVED_ROLE)}", re.DOTALL)
_EACH_REASON = [(key, re.compile(_as_pattern(template) + r"(?= |$)", re.DOTALL))
                for key, template in [*REASONS.items(), *TITLE_REASONS.items(), *_EARLIER_REASONS, *SCAN_REASONS.items(), ("saved_role", SAVED_ROLE)]]


def reasons_in(reason: str) -> list[tuple[str, str]] | None:
    """Each sentence of a scan's reason, with the preference it is for (or `saved_role`); None when other words are in it."""
    found, at = [], 0
    while at < len(reason):
        matches = [(m.end(), key) for key, pattern in _EACH_REASON if (m := pattern.match(reason, at))]
        if not matches:
            return None
        end, key = min(matches)
        found.append((key, reason[at:end]))
        at = end + 1
    return found
_EVERY_REGION = re.compile(r"(names none of your remote regions) \((?:[^()]|\([^()]*\))*\)\.(?= The |$)")


QUOTE_CHARACTERS = 80  # of a posting's location quoted in a reason: some list a hundred countries
_QUOTED = {"remote_regions": re.compile(r"(The posting's location, )(.*)(, names none of your remote regions)(?: \(.*\))?\.", re.DOTALL),
           "blocked_locations": re.compile(r"(The posting's location, )(.*)(, names .*?, one of your blocked locations\.)", re.DOTALL),
           "location_text": re.compile(r"(The description says “)(.*)(”, naming none of your remote regions\.)", re.DOTALL)}


def quoted(text: str) -> str:
    """Words of a posting as a reason quotes them: cut to QUOTE_CHARACTERS."""
    return text if len(text) <= QUOTE_CHARACTERS else text[:QUOTE_CHARACTERS - 1].rstrip() + "…"


def short_reason(reason: str) -> str:
    """A reason of the scan's own as it is written now: earlier scans listed every remote region and title keyword in it,
    and quoted a posting's whole location, on thousands of entries."""
    if not OWN_REASON.match(reason):
        return reason
    pieces = reasons_in(reason)
    if pieces is None:
        return _EVERY_REGION.sub(r"\1.", reason)
    short = []
    for key, text in pieces:
        if key == "title_keywords":
            text = REASONS["title_keywords"]
        elif key in _QUOTED and (m := _QUOTED[key].fullmatch(text)):
            text = m[1] + quoted(m[2]) + (m[3] if m[3].endswith(".") else m[3] + ".")
        short.append(text)
    return " ".join(short)


def passes_filters(job: dict, preferences, today: date | None = None) -> tuple[bool, list[FilterHit]]:
    """Check a job (`company`, `role`, `description`, and from a board its `location` and the day it was `posted`) against
    the search filters in preferences. Returns whether it passes, which it does unless a hit forces Skip, and every hit.
    Only a blocked company or too many years forces Skip: the other filters can misread a posting, so a fit report only
    warns of them (a scan skips every hit). Where a job can be done from still needs judgment: Claude weighs it too."""
    if preferences is None:
        return True, []
    hits = []
    company = company_key(job["company"])
    for blocked in preferences.blocked_companies:
        if company and company_key(blocked.name) == company:
            hits.append(_hit("blocked_companies", job["company"], True, company=job["company"], why=blocked.reason.rstrip(".")))
            break
    if preferences.max_years_required is not None:
        found = years_required(job["description"])
        if over_limit(found, preferences.max_years_required):
            hits.append(_hit("max_years_required", found.quote, True, years=found.display, limit=preferences.max_years_required))
    keywords = [k.strip() for k in preferences.title_keywords if k.strip()]
    if keywords and not any(re.search(rf"(?<!\w){re.escape(k)}", job["role"], re.I) for k in keywords):  # "AI" isn't in "Retail"
        hits.append(_hit("title_keywords", job["role"], False, keywords=", ".join(keywords)))
    lines, title = _location_lines(job), _title_places(job.get("role"))
    where = (_outside_regions(lines, title, preferences) or _based_outside_regions(job, lines, preferences)
             or _blocked_location(lines, title, preferences, job))
    hits += [hit for hit in (where, _blocked_phrase(job, lines, preferences)) if hit]
    posted = iso_day(job.get("posted"))
    age = ((today or date.today()) - posted).days if posted else None
    if age is not None and preferences.max_posting_age_days is not None and age > preferences.max_posting_age_days:
        hits.append(_hit("max_posting_age_days", job["posted"], False, days=age, limit=preferences.max_posting_age_days))
    for word in preferences.blocked_title_words:
        whole, term = title_word(word)
        if re.search(_term(term, whole_word=whole), job["role"], re.I):
            hits.append(_hit("blocked_title_words", job["role"], False, term=term))
            break
    return not any(h.forces_skip for h in hits), hits


def hits_when_asked(job: dict, preferences, country: str | None, today: date | None = None) -> list[FilterHit]:
    """passes_filters' hits for a job the user asked `find` for in this country: one there isn't held to `only_remote_regions`, while
    a blocked location, which that filter's hit would hide, still counts."""
    if preferences and country and names_place(country, job.get("location") or ""):
        preferences = preferences.model_copy(update={"only_remote_regions": False})
    return passes_filters(job, preferences, today)[1]


_META_LINE = re.compile(r"[A-Z][A-Za-z ]{0,30}: \S.*")  # `Location: Remote - US`, as a fetched description starts
_PLACES = re.compile(r"\s*(?:[;|/\u2022]|\bor\b)\s*", re.I)  # "Remote - US; London", "US / Canada", "US or EMEA"


def only_meta_lines(description: str) -> bool:
    """Whether a description holds no text of the posting's, only lines such as `Location: Berlin`: some boards give no more."""
    return all(_META_LINE.fullmatch(line.strip()) for line in (description or "").splitlines() if line.strip())


def place_of(job: dict) -> str | None:
    """Where a saved job (its state and `description`) can be done from, on one line; None when it doesn't say."""
    return "; ".join(_location_lines(job)) or None


def _location_lines(job: dict) -> list[str]:
    """Where a posting can be done from, in its own words: the `Location` and `Additional locations` lines a fetched
    description starts with, or else the board's location."""
    block = job["description"].lstrip().split("\n\n", 1)[0].splitlines()
    meta = dict(line.split(": ", 1) for line in block) if block and all(_META_LINE.fullmatch(line) for line in block) else {}
    location = job["location"] if isinstance(job.get("location"), str) else ""  # a job's state can be edited by hand
    if not meta and len(block) <= 5 and (_from_a_feed(job) or not location.strip()):
        # "Program Manager (APAC)", "Bridger Photonics, Inc.", "Location: Australia", as a feed's posting is saved
        meta = dict(line.split(": ", 1) for line in block if re.fullmatch(r"(?:Location|Additional locations): \S.*", line))
    lines = [meta[name] for name in ("Location", "Additional locations") if name in meta] or [location]
    return [" ".join(line.split()) for line in lines if line.strip()]


# A region in a title ("Senior AI Engineer - EU", "Product Manager, LATAM", "Engineer (EMEA)", "(Remote Eligible in
# Bulgaria)") is where it can be done from too. Only a region code, written in capitals, at the end after a separator or
# in brackets, and a place after "in" in brackets: "US Payroll Specialist", "Head of UK Sales" and "AI Engineer -
# Platform" name none.
_CODE = r"\b(?:EU|EMEA|LATAM|APAC|APJ|AMER|AMERICAS|NAM|US|USA|UK|ANZ|MENA|DACH|CEE|CET)\b"
_CODES = rf"(?:Remote\s*[-–,:]?\s*)?({_CODE}(?:\s*[/&,]\s*{_CODE})*)"
_TITLE_REGION = re.compile(rf"(?:\s*[-–—|,]\s*){_CODES}\s*$|\(\s*{_CODES}(?:\s+only)?\s*\)")
_TITLE_PLACE = re.compile(r"\([^()]*?\b(?:in|from)\s+([A-Z][\w.]*(?: [A-Z][\w.]*){0,2})(?:\s+only)?\s*\)")


def _title_places(role) -> list[str]:
    """The places a title names (see _TITLE_REGION), each once."""
    if not isinstance(role, str):
        return []
    codes = [code for m in _TITLE_REGION.finditer(role) for group in m.groups() if group for code in re.findall(_CODE, group)]
    return list(dict.fromkeys([*codes, *_TITLE_PLACE.findall(role)]))


# A region that means "anywhere" names no place when a place follows it: "anywhere in the US" is the US.
_ANYWHERE = {"anywhere", "worldwide", "global", "globally", "everywhere", "international", "remote", "world", "work from anywhere"}
_NAME_AFTER = re.compile(r"[ ]([A-Z][\w&]*)")
_PLACE_AFTER = re.compile(r"\s*\(?\s*(?:in|within|from|across)\s+(?:the\s+)?([A-Z][\w.]*)")


# Names of one area: a region in the filter is named by any of its group ("US" for United States). The same area only: a
# wider one doesn't hold a narrower one (EMEA isn't Europe). A short code counts only in capitals: "us" is a word.
_SAME_AREA = [("US", "USA", "U.S.", "U.S.A.", "United States", "United States of America"),
              ("UK", "U.K.", "GB", "United Kingdom", "Great Britain"),
              ("EU", "Europe", "European Union"),
              ("APAC", "Asia Pacific", "Asia-Pacific"),
              ("LATAM", "Latin America"),
              ("EMEA", "Europe, Middle East and Africa"),
              ("AMER", "AMERICAS", "Americas"),
              ("ANZ", "Australia and New Zealand"),
              ("MENA", "Middle East and North Africa"),
              ("DACH", "DACH region")]


@lru_cache(maxsize=1024)  # called for each term on each place of each posting
def _patterns(term: str) -> tuple[re.Pattern, ...]:
    """The patterns that name the term: its own words in any case, and the other names of its area (see _SAME_AREA)."""
    key = " ".join(term.casefold().split())
    group = next((g for g in _SAME_AREA if key in {" ".join(n.casefold().split()) for n in g}), ())
    others = [n for n in group if " ".join(n.casefold().split()) != key]
    return (re.compile(_term(term), re.I), *(re.compile(_term(n), 0 if n.replace(".", "").isupper() else re.I) for n in others))


def _named(terms: list[str], text: str) -> str | None:
    """The first of the terms the text names, as written in the filter: in its own words first, then by another name of its area."""
    for own in (True, False):
        for t in terms:
            patterns = _patterns(t) if t.strip() else []
            if any(_counts(t, text, m) for p in (patterns[:1] if own else patterns[1:]) for m in p.finditer(text)):
                return t
    return None


def names_place(place: str, text: str) -> bool:
    """Whether the text names the place, by this name or another of its area ("UK" names the United Kingdom)."""
    return _named([place], text) is not None


def places_in(text: str) -> int:
    """How many places a location names: two in "Berlin; Paris", none in "Any Location / Remote"."""
    return sum(_names_a_place(piece) for piece in _PLACES.split(text))


def _counts(term: str, text: str, match: re.Match) -> bool:
    if " ".join(term.casefold().split()) not in _ANYWHERE:
        return True
    if match[0].casefold() in ("global", "international") and (name := _NAME_AFTER.match(text, match.end())) and re.search(r"[^\W\d_]", _NOT_A_PLACE.sub(" ", name[1])):
        return False  # "STT Global Data Centres India", "Global Infocity": part of a name
    after = _PLACE_AFTER.match(text, match.end())
    return not after or not re.search(r"[^\W\d_]", _NOT_A_PLACE.sub(" ", after[1]))  # "in the World" is still anywhere


def _blocked_location(lines: list[str], title: list[str], preferences, job: dict | None = None) -> FilterHit | None:
    """A posting ruled out by where it can be done from (`lines`, see _location_lines; with none, where its description says
    it is based): each of its places names a blocked location, and none of them one of the user's remote regions; or its
    title (`title`, see _title_places) names one. A region of yours in the title doesn't vouch for a blocked location
    ("Program Manager (APAC)" in Australia). A posting with no location, or "Remote" alone, is never ruled out."""
    if not preferences.blocked_locations:
        return None
    if not lines and job:
        lines = list(dict.fromkeys(place for _, place in _based_statements(job.get("description") or "") if _names_a_place(place, _known_areas(preferences))))
    places = [place for line in lines for place in _PLACES.split(line) if place.strip()]
    if any(_named(preferences.remote_regions, p) for p in places):
        return None
    named = [_named(preferences.blocked_locations, p) for p in places]
    if places and all(named):
        said = "; ".join(lines)
        return _hit("blocked_locations", said, False, said=quoted(said), place=named[0].strip())
    # The title's on its own: it adds a place, blocked when every place it names is and none is one of your regions.
    named = [_named(preferences.blocked_locations, p) for p in title]
    if title and all(named) and not any(_named(preferences.remote_regions, p) for p in title):
        said = "; ".join(title)
        return FilterHit("blocked_locations", said, TITLE_REASONS["blocked_locations"].format(place=named[0].strip()), False)
    return None


# Words that say how or where in general a job is done, not a place: "Remote", "Hybrid", "Home Based", "Multiple locations",
# "Anywhere in the World", "Remote (any timezone)", and the small words between them.
_NOT_A_PLACE = re.compile(r"\b(?:remote(?:ly)?|hybrid|home|based|homebased|work(?:ing)?|from|wfh|telecommute|virtual|distributed"
                          r"|flexible|fully|full|time|first|friendly|optional|office|in-office|on-?site|anywhere|worldwide"
                          r"|global(?:ly)?|any|multiple|various|locations?|world|earth|time\s?zones?|timezones?|zones?|countr(?:y|ies)"
                          r"|international(?:ly)?|everywhere|in|the|of|a|an|and|all|on|to|for|with|within|only)\b", re.I)


def _outside_regions(lines: list[str], title: list[str], preferences) -> FilterHit | None:
    """With `only_remote_regions`, a posting ruled out by where it can be done from: it, or its title, names a place, and
    none of its places names one of the user's remote regions. "Remote" alone, or no location, names no place. The reason
    quotes the posting's location, or the title's places when it has none."""
    regions = [r for r in preferences.remote_regions if r.strip()]
    if not preferences.only_remote_regions or not regions:
        return None
    places = [place for line in lines for place in _PLACES.split(line) if place.strip()]
    located = any(re.search(r"[^\W\d_]", _NOT_A_PLACE.sub(" ", p)) for p in places)
    # A location that names no place ("Remote", a feed's "Anywhere in the World") leaves it to a place the title names.
    if any(_named(regions, p) for p in (places + title if located or not title else title)):
        return None
    if not located:
        if not title:
            return None
        said = "; ".join(title)
        return FilterHit("remote_regions", said, TITLE_REASONS["remote_regions"].format(said=quoted(said)), False)
    said = "; ".join(lines)
    return _hit("remote_regions", said, False, said=quoted(said))


# Where a description says the job is based: a line `Locations: London, Paris` or `Remote, Germany`, the `Remote, X` places
# a `Headquarters:` or `Offices:` line lists (the rest of it is where the company is), or words such as "must be based in X"
# and "open to candidates in X", with the places on the next lines when they end in a colon. A company's blurb ("offices in
# 20 countries", "customers in Europe") isn't one, and neither are words that name no place ("in the same time zone").
_LABEL_LINE = re.compile(r"(?:(?:job |work )?locations?)\s*:\s*(\S.*)", re.I)
_COMPANY_LINE = re.compile(r"(?:headquarters|hq|offices?)\s*:\s*(\S.*)", re.I)
_REMOTE_LINE = re.compile(r"remote\s*,\s*(\S.{0,60})", re.I)
_REMOTE_PIECE = re.compile(r"\bremote\s*,\s*([^;|/]+)", re.I)
_BASED_PHRASE = re.compile(r"\b(?:must|should|needs? to|required to)\s+be\s+(?:based|located|living|residing|resident)\s+in\s+([^.;!?\n]{2,100})"
                           r"|\bopen to (?:candidates|applicants|people|talent)(?: who are)?(?: (?:based|located|living))?\s+in\s+([^.;!?\n]{2,100})"
                           r"|\b(?:can|may|will)\s+be\s+(?:based|located)\s+(?:anywhere\s+)?(?:with)?in\s+([^.;!?\n]{2,100})"
                           r"|\b(?:position|role|job)\s+is\s+(?:based|located)\s+in\s+([^.;!?\n]{2,100})", re.I)
_CLAUSE_AFTER = re.compile(r"\s*,\s*(?:and|but|which|while)\b.*$|\s+(?:to|who|and will|if|with|in order|for)\b.*$|[\s,]+$", re.I)
_PLACE_PIECES = re.compile(r"\s*(?:[;|/,\u2022]|\bor\b|\band\b)\s*", re.I)


def _lists_places(text: str) -> bool:
    """Whether the words after a `Location:` label list places: every piece names one, or none at all ("Remote")."""
    pieces = [p for p in _PLACE_PIECES.split(text) if p.strip()]
    places = [_names_a_place(p) for p in pieces]
    return any(places) and all(named or not re.search(r"[^\W\d_]", _NOT_A_PLACE.sub(" ", p)) for p, named in zip(pieces, places, strict=True))


def _based_statements(description: str) -> list[tuple[str, str]]:
    """Each statement of where the job is based in a description: (its words, the places part)."""
    found = []
    text = html_to_text(description) if _MARKUP.search(description or "") else description or ""
    lines = [" ".join(raw.split()) for raw in text.splitlines()]
    for i, line in enumerate(lines):
        if not line or line.startswith("Location (as "):  # a feed's own location, read as the posting's location
            continue
        m = _LABEL_LINE.fullmatch(line) or _REMOTE_LINE.fullmatch(line)
        # Words after the label that aren't a list of places, such as a sentence ("Location: This position can be based
        # anywhere in the US.", "Location: Our team collaborates with offices in Berlin"), are read below for what they say.
        if m and (_lists_places(m[1]) or m.re is _REMOTE_LINE):
            found.append((line, m[1]))
            continue
        if m := _COMPANY_LINE.fullmatch(line):
            found += [(piece[0].strip(), piece[1].strip()) for piece in _REMOTE_PIECE.finditer(m[1])]
            continue
        for m in _BASED_PHRASE.finditer(line):
            place = _CLAUSE_AFTER.sub("", next(g for g in m.groups() if g))
            words = m[0][:m[0].rfind(place) + len(place)]
            if place.endswith(":"):  # "open to candidates in any of the following countries:", then a list
                items = []
                for item in lines[i + 1:i + 30]:
                    bare = _LIST_MARKER.sub("", item, count=1).strip()
                    if not bare or not (_LIST_MARKER.match(item) or len(bare.split()) <= 4):
                        break
                    items.append(bare)
                place = ", ".join(items)
                words = f"{words} {place}"
            found.append((words, place))
    return found


_LINKING = {"de", "da", "do", "dos", "das", "del", "la", "le", "of", "the", "y", "e"}  # "Rio de Janeiro"
def _known_areas(preferences) -> frozenset[str]:
    """The areas a lowercase place may name: those of _SAME_AREA, and the user's remote regions and blocked locations."""
    names = [n for group in _SAME_AREA for n in group] + list(preferences.remote_regions) + list(preferences.blocked_locations)
    return frozenset(" ".join(n.casefold().split()) for n in names  # a code ("US") counts only in capitals: "us" is a word
                     if isinstance(n, str) and n.strip() and not n.replace(".", "").isupper())


def _names_a_place(text: str, known: frozenset[str] = frozenset()) -> bool:
    """Whether the words name a place, once words like "remote" are left out: a piece of one to five capitalized words,
    with linking words between ("Rio de Janeiro"); or, written in lowercase, an area jobfarming or the user's lists
    know (`known`, see _known_areas): "germany" when Germany is in them, never "compatible timezones"."""
    pieces = []
    for piece in _PLACE_PIECES.split(re.sub(r"#\w[\w-]*", " ", text)):
        words = [w.strip("()[]\"'.:-–—") for w in _NOT_A_PLACE.sub(" ", piece).split()]
        pieces.append([w for w in words if w])
    for words in pieces:
        if (1 <= len(words) <= 5 and words[0][0].isupper() and words[-1][0].isupper()
                and all(w[0].isupper() or w in _LINKING for w in words)):
            return True
    return any(words and " ".join(words).casefold() in known for words in pieces)


def _from_a_feed(job: dict) -> bool:
    """Whether a job was found on a job feed, whose location is often too broad: its description says so, or its link is a feed's."""
    from jobfarming.search.feeds import FEEDS  # feeds builds on the job systems, as this module does

    if (job.get("description") or "").lstrip().startswith("Location (as "):
        return True
    try:
        host = urlsplit(job["url"]).hostname or "" if isinstance(job.get("url"), str) else ""
    except ValueError:  # "http://[bad", as a hand-edited state.yaml may hold: not a feed's link
        return False
    return any(host.lower().removeprefix("www.") == feed.host for feed in FEEDS.values())


def _based_outside_regions(job: dict, lines: list[str], preferences) -> FilterHit | None:
    """With `only_remote_regions`, a posting whose description says where it is based (see _based_statements), naming places
    and none of the user's regions. Not over a location the employer gave that names one of them; a job feed's location is
    often too broad, so the description is read then too."""
    regions = [r for r in preferences.remote_regions if r.strip()]
    description = job.get("description") or ""
    if not preferences.only_remote_regions or not regions:
        return None
    # A region in the posting's location vouches for it only when it names a place ("Remote - EMEA"): "Anywhere in the World"
    # is a feed's label as often as the employer's, so the description is read then, and for a job found on a feed.
    known = _known_areas(preferences)
    if any(_named(regions, line) and _names_a_place(line, known) for line in lines) and not _from_a_feed(job):
        return None
    statements = _based_statements(description)
    if any(_named(regions, words) and _names_a_place(place, known) for words, place in statements):
        return None
    placed = [words for words, place in statements if _names_a_place(place, known)]
    if not placed:
        return None
    said = "; ".join(dict.fromkeys(placed))
    return FilterHit("remote_regions", said, REASONS["location_text"].format(said=quoted(said)), False)


# A sentence ends at a semicolon, and at a stop before a space or the end: not inside "U.K." or "U.S.", nor after an abbreviation.
_STOP = re.compile(r";|[.!?](?=\s|$)")
_ABBREVIATION = re.compile(r"(?:\b(?:[A-Za-z]\.)+[A-Za-z]|\b[A-Z]|\b(?:etc|vs|approx|incl|Inc|Ltd|Co|Mr|Ms|Dr|St|No))$")


def _sentence_at(text: str, start: int, end: int) -> str:
    """The sentence of the text that holds text[start:end]."""
    ends = [m.end() for m in _STOP.finditer(text) if m[0] != "." or not _ABBREVIATION.search(" " + text[max(0, m.start() - 20):m.start()])]
    before = max((i for i in ends if i <= start), default=0)
    after = min((i for i in ends if i > end), default=len(text))
    return text[before:after]


def _blocked_phrase(job: dict, lines: list[str], preferences) -> FilterHit | None:
    """The words of a description that rule out where it can be done from ("US only"), unless their own sentence or the
    posting's location (`lines`) also names one of the user's remote regions: then it is left for the fit report to judge.
    A region named elsewhere in the description ("a global team") doesn't count: such words are common."""
    if not preferences.blocked_location_phrases:
        return None
    text = " ".join(re.sub(r"<[^<>]*>", " ", job["description"]).split())  # a description saved as markup reads the same
    patterns = (whole_words(phrase, r"[\s-]+") for phrase in preferences.blocked_location_phrases)
    found = next((m for pattern in patterns if pattern and (m := re.search(pattern, text, re.I))), None)
    if found is None or _named(preferences.remote_regions, " ".join([_sentence_at(text, found.start(), found.end()), *lines])):
        return None
    return _hit("blocked_location_phrases", found.group(), False, phrase=found.group())


def title_word(word: str) -> tuple[bool, str]:
    """A blocked title word, and whether only the whole word counts (`word: Lead`)."""
    whole = re.match(r"\s*word:", word, re.I)
    return bool(whole), " ".join(word[whole.end() if whole else 0:].split())


def _term(term: str, whole_word: bool = True) -> str:
    """A pattern for words written in a filter: any case and spacing, never inside another word (`Lead` isn't in "Mislead";
    `word:` aside, it is in "Leader")."""
    return whole_words(term, whole=whole_word)


LEGAL_SUFFIXES = {
    "inc", "incorporated", "llc", "llp", "ltd", "limited", "corp", "corporation", "co", "company", "gmbh", "plc", "ag", "sa",
    "bv", "nv", "pty", "pte", "srl", "technologies", "technology", "group", "holdings",
}


def company_key(name: str) -> str:
    """A company name written one way: case, accents, punctuation, `&`, spacing and a legal suffix don't count
    ("Palantir Technologies, Inc." is "palantir")."""
    text = unicodedata.normalize("NFKD", name.replace("&", " and ")).lower()
    text = "".join(c for c in text if not unicodedata.combining(c))
    words = re.sub(r"['’]", "", re.sub(r"[^\w\s'’]|_", " ", text)).split()
    while len(words) > 1 and words[-1] in LEGAL_SUFFIXES:
        words.pop()
    return "".join(words)
