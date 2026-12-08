"""Fit report check: the structured fit report Claude writes for a job (`fit.json`) states nothing it can't back.

A fit report holds each requirement of the job with the evidence for it (a line citing profile entries)
or marked as a gap, the deal-breakers the job hits, a verdict and a one-sentence reason."""

from jobfarming.profile import Profile
from jobfarming.trace import Line, Result, check_lines

VERDICTS = ("Go", "Maybe", "Skip")


def check_fit(report: dict, profile: Profile, description: str) -> list[tuple[str, Result]]:
    """Every problem in a fit report, as (place in the report, result), in the same form as `check_document`."""
    found: list[tuple[str, Line | Result]] = []

    def fail(where: str, node, why: str):
        found.append((where, Result(Line(str(node)), "fail", [why])))

    for n, item in enumerate(report.get("requirements", [])):
        where = f"requirements[{n}]"
        if not isinstance(item, dict) or not isinstance(item.get("requirement"), str) or not item["requirement"].strip():
            fail(where, item, "a requirement is an object whose `requirement` is the job's wording of it, such as `5+ years of Python`.")
            continue
        has_evidence, is_gap = "evidence" in item, item.get("gap") is True
        if has_evidence == is_gap:
            fail(where, item, 'give a requirement either `evidence` (a line citing profile entries) or `"gap": true`, not both or neither.')
        elif has_evidence:
            line = _line(item["evidence"])
            if line is None:
                fail(f"{where}.evidence", item["evidence"], 'evidence is a line: {"text": ..., "cites": [profile entry IDs]}.')
            else:
                found.append((f"{where}.evidence", line))

    preferences = profile.preferences.model_dump() if profile.preferences else {}
    set_preferences = [name for name, value in preferences.items() if value not in (None, [], "")]
    for n, hit in enumerate(report.get("deal_breakers", [])):
        where = f"deal_breakers[{n}]"
        if not isinstance(hit, dict) or set(hit) != {"preference", "job_says"} or not all(isinstance(v, str) for v in hit.values()):
            fail(where, hit, 'a deal-breaker is {"preference": the preference it breaks, "job_says": the job\'s own words}.')
        elif hit["preference"] not in set_preferences:
            fail(where, hit, f"`{hit['preference']}` is not a preference you set. Use one of: {', '.join(set_preferences) or 'none set yet'}.")
        elif _plain(hit["job_says"]) not in _plain(description):
            fail(where, hit, f"`{hit['job_says']}` isn't in the job description. Quote the job's own words.")

    verdict = report.get("verdict")
    if verdict not in VERDICTS:
        fail("verdict", verdict, f"the verdict is one of {', '.join(VERDICTS)}.")
    elif report.get("deal_breakers") and verdict != "Skip":
        fail("verdict", verdict, "a job that hits a deal-breaker is a Skip, whatever else fits. Set the verdict to Skip.")

    line = _line(report.get("reason"))
    if line is None:
        fail("reason", report.get("reason"), 'the reason is one sentence written as a line: {"text": ..., "cites": [...]}. Cite `job` for facts from the job description.')
    else:
        found.append(("reason", line))

    # Evidence is about the user, so only profile entries back it; the reason may also cite the job.
    def result(where: str, item: Line | Result) -> Result:
        if isinstance(item, Result):
            return item
        [checked] = check_lines([item], profile, {"job": description} if where == "reason" else None)
        return checked

    return [(where, result(where, item)) for where, item in found]


def _line(node) -> Line | None:
    """A line written as {"text": str, "cites": [str, ...]}, or None if it isn't one."""
    if not isinstance(node, dict) or set(node) != {"text", "cites"} or not isinstance(node["text"], str):
        return None
    if not isinstance(node["cites"], list) or not all(isinstance(c, str) for c in node["cites"]):
        return None
    return Line(node["text"], node["cites"])


def _plain(text: str) -> str:
    """Text compared loosely: lowercase, runs of whitespace as one space."""
    return " ".join(text.lower().split())
