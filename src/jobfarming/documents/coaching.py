"""Coaching documents: the prep document (what a candidate revises, learns and practises for one job's technical stage) and
the mock summary (what was asked in one practice session, and how to answer better).

Both hold two kinds of text: lines about the user, each citing the profile and checked, and advice, which no profile entry
can back and the page marks as unchecked. In a mock summary the user's answers are kept in their own words and the feedback
is advice, so neither is checked; a better answer is something the user may say about themselves, so each of its lines is."""

from jobfarming.documents.fit import gaps
from jobfarming.documents.trace import Line, Result, as_line, check_lines
from jobfarming.profile import Profile


class CoachingCheck:
    """Collects, in `found`, every checked line and every problem in such a document, as (place in the document, result),
    in the same form as `trace.check_document`."""

    def __init__(self, profile: Profile):
        self.profile = profile
        self.found: list[tuple[str, Result]] = []
        self._skills = {s.id: s.name.lower() for s in profile.sections.get("skills", [])}

    def fail(self, where: str, node, why: str):
        self.found.append((where, Result(Line(str(node)), "fail", [why])))

    def plain(self, where: str, node, why: str = "must be plain text: advice, or what the interviewer may ask. Anything about you goes in an "
              "`evidence` line."):
        if not isinstance(node, str) or not node.strip():
            self.fail(where, node, why)

    def several(self, where: str, node, what: str, may_be_empty: bool = False) -> list:
        if isinstance(node, list) and (node or may_be_empty):
            return node
        self.fail(where, node, f"must be a list of {what}{'' if may_be_empty else ', with at least one'}.")
        return []

    def items(self, section: str, node, shape: str, fields: tuple, may_be_empty: bool = False):
        for n, item in enumerate(self.several(section, node, f"{shape} objects", may_be_empty)):
            where = f"{section}[{n}]"
            if not isinstance(item, dict):
                self.fail(where, item, f"must be {shape}.")
                continue
            self.unknown_fields(item, fields, f"{where}.")
            yield where, item

    def unknown_fields(self, node: dict, allowed: tuple, prefix: str = ""):
        for key in node:
            if key not in allowed:
                self.fail(f"{prefix}{key}", node[key], f"would not be shown: the fields here are {', '.join(f'`{a}`' for a in allowed)}.")

    def _names_skills_only(self, line: Line) -> bool:
        """`Jira, ClickUp`: skills the user lists, with no claim of having used them."""
        return {t.strip().lower() for t in line.text.split(",")} <= {self._skills[c] for c in line.cites if c in self._skills}

    def evidence(self, where: str, node, may_list_skills: bool = False):
        line = as_line(node)
        if line is None or not line.text.strip():
            self.fail(where, node, 'must be a line with text: {"text": ..., "cites": [profile entry IDs]}.')
        else:  # it is about work done, so a skill backs it only with an entry in its proof
            work = not (may_list_skills and self._names_skills_only(line))
            self.found.append((where, check_lines([line], self.profile, work=work)[0]))

PREP_SECTIONS = ("guidelines", "prepare", "revise", "learn", "questions")


def check_prep(document: dict, fit_report: dict, profile: Profile, every_gap: bool = True) -> list[tuple[str, Result]]:
    """Every checked line and every problem in a prep document, as (place in the document, result), in the same form
    as `check_document`. `fit_report` is the job's, already checked. A document that passes is safe to render. The
    technical stage lists `every_gap` of the fit report; another stage may leave them out, but lists only real ones."""
    check = CoachingCheck(profile)
    check.unknown_fields(document, PREP_SECTIONS)
    for section in ("guidelines", "prepare"):
        for n, text in enumerate(check.several(section, document.get(section), "plain texts")):
            check.plain(f"{section}[{n}]", text)

    for where, item in check.items("revise", document.get("revise"), '{"evidence": {"text", "cites"}, "expect": ...}', ("evidence", "expect")):
        check.evidence(f"{where}.evidence", item.get("evidence"), may_list_skills=True)
        check.plain(f"{where}.expect", item.get("expect"))

    to_learn = gaps(fit_report)
    listed = []
    for where, item in check.items("learn", document.get("learn"), '{"gap": ..., "advice": ...}', ("gap", "advice"), may_be_empty=True):
        gap = item.get("gap")
        if gap not in to_learn:
            check.fail(f"{where}.gap", gap, "isn't a gap in the fit report. Copy a gap's `requirement` from fit.json word for word, or leave this out.")
        elif gap in listed:
            check.fail(f"{where}.gap", gap, "is listed twice. Keep one.")
        listed.append(gap)
        check.plain(f"{where}.advice", item.get("advice"))
    for gap in dict.fromkeys(to_learn):
        if every_gap and gap not in listed and isinstance(document.get("learn"), list):
            check.fail("learn", gap, f"leaves out a gap of the fit report: `{gap}`. Add it, with advice.")

    for where, item in check.items("questions", document.get("questions"), '{"question": ..., "good_answer": [...], "evidence": [...]}', ("question", "good_answer", "evidence")):
        check.plain(f"{where}.question", item.get("question"))
        for n, text in enumerate(check.several(f"{where}.good_answer", item.get("good_answer"), "plain texts")):
            check.plain(f"{where}.good_answer[{n}]", text)
        for n, node in enumerate(check.several(f"{where}.evidence", item.get("evidence", []), "lines", may_be_empty=True)):
            check.evidence(f"{where}.evidence[{n}]", node)
    return check.found

MOCK_FIELDS = ("question", "answer", "went_well", "to_fix", "better_answer")


def check_mock(document: dict, profile: Profile) -> list[tuple[str, Result]]:
    """Every checked line and every problem in a mock summary, as (place in the document, result). A session still
    going has no overall `went_well` and `to_fix` yet. A document that passes is safe to render."""
    check = CoachingCheck(profile)

    def notes(where: str, node):
        for n, text in enumerate(check.several(where, node, "plain texts", may_be_empty=True)):
            check.plain(f"{where}[{n}]", text, "must be plain text: feedback. Anything the user could say about themselves goes in `better_answer`.")

    check.unknown_fields(document, ("questions", "went_well", "to_fix"))
    shape = '{"question": ..., "answer": ..., "went_well": [...], "to_fix": [...], "better_answer": [...]}'
    for where, item in check.items("questions", document.get("questions"), shape, MOCK_FIELDS):
        check.plain(f"{where}.question", item.get("question"), "must be the question as it was asked.")
        check.plain(f"{where}.answer", item.get("answer"), "must be the user's answer in their own words, or `Skipped`.")
        notes(f"{where}.went_well", item.get("went_well"))
        notes(f"{where}.to_fix", item.get("to_fix"))
        for n, line in enumerate(check.several(f"{where}.better_answer", item.get("better_answer", []), "lines", may_be_empty=True)):
            check.evidence(f"{where}.better_answer[{n}]", line)
    for section in ("went_well", "to_fix"):
        notes(section, document.get(section, []))
    return check.found
