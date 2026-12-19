"""Prep document: what a candidate revises, learns and practises for one job's technical stage.

It holds two kinds of text. What it says about the user is a line citing the profile, checked like any other. The rest is
advice about the interview and the field, which no profile entry can back: plain strings, shown on the page as unchecked."""

from jobfarming.coaching import CoachingCheck
from jobfarming.fit import gaps
from jobfarming.profile import Profile
from jobfarming.trace import Result

SECTIONS = ("guidelines", "prepare", "revise", "learn", "questions")


def check_prep(document: dict, fit_report: dict, profile: Profile) -> list[tuple[str, Result]]:
    """Every checked line and every problem in a prep document, as (place in the document, result), in the same form
    as `check_document`. `fit_report` is the job's, already checked. A document that passes is safe to render."""
    check = CoachingCheck(profile)
    check.unknown_fields(document, SECTIONS)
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
        if gap not in listed and isinstance(document.get("learn"), list):
            check.fail("learn", gap, f"leaves out a gap of the fit report: `{gap}`. Add it, with advice.")

    for where, item in check.items("questions", document.get("questions"), '{"question": ..., "good_answer": [...], "evidence": [...]}', ("question", "good_answer", "evidence")):
        check.plain(f"{where}.question", item.get("question"))
        for n, text in enumerate(check.several(f"{where}.good_answer", item.get("good_answer"), "plain texts")):
            check.plain(f"{where}.good_answer[{n}]", text)
        for n, node in enumerate(check.several(f"{where}.evidence", item.get("evidence", []), "lines", may_be_empty=True)):
            check.evidence(f"{where}.evidence[{n}]", node)
    return check.found
