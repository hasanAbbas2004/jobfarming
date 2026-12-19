"""Prep document: what a candidate revises, learns and practises for one job's technical stage.

It holds two kinds of text. What it says about the user is a line citing the profile, checked like any other. The rest is
advice about the interview and the field, which no profile entry can back: plain strings, shown on the page as unchecked."""

from jobfarming.profile import Profile
from jobfarming.trace import Line, Result, as_line, check_lines

SECTIONS = ("guidelines", "prepare", "revise", "learn", "questions")


def check_prep(document: dict, fit_report: dict, profile: Profile) -> list[tuple[str, Result]]:
    """Every checked line and every problem in a prep document, as (place in the document, result), in the same form
    as `check_document`. `fit_report` is the job's, already checked. A document that passes is safe to render."""
    found: list[tuple[str, Result]] = []

    def fail(where: str, node, why: str):
        found.append((where, Result(Line(str(node)), "fail", [why])))

    def advice(where: str, node):
        if not isinstance(node, str) or not node.strip():
            fail(where, node, "must be plain text: advice, or what the interviewer may ask. Anything about you goes in an `evidence` line.")

    def several(where: str, node, what: str, may_be_empty: bool = False) -> list:
        if isinstance(node, list) and (node or may_be_empty):
            return node
        fail(where, node, f"must be a list of {what}{'' if may_be_empty else ', with at least one'}.")
        return []

    def items(section: str, shape: str, fields: tuple, may_be_empty: bool = False):
        for n, item in enumerate(several(section, document.get(section), f"{shape} objects", may_be_empty)):
            where = f"{section}[{n}]"
            if not isinstance(item, dict):
                fail(where, item, f"must be {shape}.")
                continue
            unknown_fields(item, fields, f"{where}.")
            yield where, item

    def unknown_fields(node: dict, allowed: tuple, prefix: str = ""):
        for key in node:
            if key not in allowed:
                fail(f"{prefix}{key}", node[key], f"would not be shown: the fields here are {', '.join(f'`{a}`' for a in allowed)}.")

    def evidence(where: str, node):
        line = as_line(node)
        if line is None:
            fail(where, node, 'must be a line: {"text": ..., "cites": [profile entry IDs]}.')
        else:
            found.append((where, check_lines([line], profile)[0]))

    unknown_fields(document, SECTIONS)
    for section in ("guidelines", "prepare"):
        for n, text in enumerate(several(section, document.get(section), "plain texts")):
            advice(f"{section}[{n}]", text)

    for where, item in items("revise", '{"evidence": {"text", "cites"}, "expect": ...}', ("evidence", "expect")):
        evidence(f"{where}.evidence", item.get("evidence"))
        advice(f"{where}.expect", item.get("expect"))

    gaps = [r["requirement"] for r in fit_report["requirements"] if r.get("gap") is True]
    listed = []
    for where, item in items("learn", '{"gap": ..., "advice": ...}', ("gap", "advice"), may_be_empty=True):
        gap = item.get("gap")
        if gap not in gaps:
            fail(f"{where}.gap", gap, "isn't a gap in the fit report. Copy a gap's `requirement` from fit.json word for word, or leave this out.")
        elif gap in listed:
            fail(f"{where}.gap", gap, "is listed twice. Keep one.")
        listed.append(gap)
        advice(f"{where}.advice", item.get("advice"))
    for gap in dict.fromkeys(gaps):
        if gap not in listed and isinstance(document.get("learn"), list):
            fail("learn", gap, f"leaves out a gap of the fit report: `{gap}`. Add it, with advice.")

    for where, item in items("questions", '{"question": ..., "good_answer": [...], "evidence": [...]}', ("question", "good_answer", "evidence")):
        advice(f"{where}.question", item.get("question"))
        for n, text in enumerate(several(f"{where}.good_answer", item.get("good_answer"), "plain texts")):
            advice(f"{where}.good_answer[{n}]", text)
        for n, node in enumerate(several(f"{where}.evidence", item.get("evidence", []), "lines", may_be_empty=True)):
            evidence(f"{where}.evidence[{n}]", node)
    return found
