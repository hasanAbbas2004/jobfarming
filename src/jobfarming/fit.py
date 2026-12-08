import re
import unicodedata

from jobfarming.profile import Profile
from jobfarming.trace import Line, Result, check_lines, facts_in, unbacked

VERDICTS = ("Go", "Maybe", "Skip")
NICE_TO_HAVE = re.compile(r"\(\s*nice\s+to\s+have\s*\)", re.IGNORECASE)


def check_fit(report: dict, profile: Profile, description: str) -> list[tuple[str, Result]]:
    """Every problem in a fit report, as (place in the report, result), in the same form as `check_document`."""
    found: list[tuple[str, Result]] = []

    def fail(where: str, node, why: str):
        found.append((where, Result(Line(str(node)), "fail", [why])))

    requirements = report.get("requirements")
    if not isinstance(requirements, list) or not requirements:
        fail("requirements", requirements, "list the job's requirements, each with its evidence or marked as a gap.")
        requirements = []
    must_have_gaps = 0
    for n, item in enumerate(requirements):
        where = f"requirements[{n}]"
        if not isinstance(item, dict) or not isinstance(item.get("requirement"), str) or not item["requirement"].strip():
            fail(where, item, "a requirement is an object whose `requirement` is the job's wording of it, such as `5+ years of Python`.")
            continue
        wording = NICE_TO_HAVE.sub("", item["requirement"])
        invented = unbacked(wording, description)
        if invented:
            found.append((where, Result(Line(item["requirement"]), "fail", [
                f"`{fact}` is not in the job description. Write the requirement in the job's own words." for fact in invented
            ])))
        has_evidence, is_gap = "evidence" in item, item.get("gap") is True
        must_have_gaps += is_gap and not NICE_TO_HAVE.search(item["requirement"])
        if has_evidence == is_gap:
            fail(where, item, 'give a requirement either `evidence` (a line citing profile entries) or `"gap": true`, not both or neither.')
        elif has_evidence:
            line = _line(item["evidence"])
            if line is None:
                fail(f"{where}.evidence", item["evidence"], 'evidence is a line: {"text": ..., "cites": [profile entry IDs]}.')
            else:
                found.append((f"{where}.evidence", _checked(line, profile)))

    preferences = profile.preferences.model_dump() if profile.preferences else {}
    set_preferences = [name for name, value in preferences.items() if value not in (None, [], "")]
    deal_breakers = report.get("deal_breakers", [])
    if not isinstance(deal_breakers, list):
        fail("deal_breakers", deal_breakers, "deal-breakers are a list: `[]` when the job hits none.")
        deal_breakers = []
    for n, hit in enumerate(deal_breakers):
        where = f"deal_breakers[{n}]"
        if not isinstance(hit, dict) or set(hit) != {"preference", "job_says"} or not all(isinstance(v, str) for v in hit.values()):
            fail(where, hit, 'a deal-breaker is {"preference": the preference it breaks, "job_says": the job\'s own words}.')
        elif hit["preference"] not in set_preferences:
            fail(where, hit, f"`{hit['preference']}` is not a preference you set. Use one of: {', '.join(set_preferences) or 'none set yet'}.")
        elif not hit["job_says"].strip():
            fail(where, hit, "quote the words of the job that break the preference, such as `on-site in Berlin`.")
        elif _loose_key(hit["job_says"]) not in _loose_key(description):
            fail(where, hit, f"`{hit['job_says']}` isn't in the job description. Quote the job's own words.")

    verdict = report.get("verdict")
    if verdict not in VERDICTS:
        fail("verdict", verdict, f"the verdict is one of {', '.join(VERDICTS)}.")
    elif deal_breakers and verdict != "Skip":
        fail("verdict", verdict, "a job that hits a deal-breaker is a Skip, whatever else fits. Set the verdict to Skip.")
    elif must_have_gaps and verdict == "Go":
        fail("verdict", verdict, "a Go has no must-have gaps, and this job has some. Set the verdict to Maybe or Skip.")

    line = _line(report.get("reason"))
    if line is None:
        fail("reason", report.get("reason"), 'the reason is one sentence written as a line: {"text": ..., "cites": [profile entry IDs]}.')
    elif not line.cites:
        stated = list(facts_in(line.text).values())
        if stated:
            fail("reason", line.text, f"the reason states {', '.join(f'`{f}`' for f in stated)}: cite the profile entries (or `preferences`) it comes from, or leave it out.")
    elif "preferences" in line.cites and profile.preferences is None:
        fail("reason", line.text, "cites `preferences`, but you have no preferences.yaml yet. Fill it in, or cite profile entries only.")
    else:
        found.append(("reason", _checked(line, profile, extra_sources={"preferences": profile.preferences})))

    return found


def _checked(line: Line, profile: Profile, extra_sources: dict | None = None) -> Result:
    [result] = check_lines([line], profile, extra_sources)
    return result


def _line(node) -> Line | None:
    if not isinstance(node, dict) or set(node) != {"text", "cites"} or not isinstance(node["text"], str):
        return None
    if not isinstance(node["cites"], list) or not all(isinstance(c, str) for c in node["cites"]):
        return None
    return Line(node["text"], node["cites"])


def _loose_key(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).translate(TYPOGRAPHIC_TO_ASCII)
    return " ".join(text.lower().split())


TYPOGRAPHIC_TO_ASCII = str.maketrans({c: '"' for c in "“”„«»"} | {c: "'" for c in "‘’‚"} | {c: "-" for c in "‐‑‒–—−"})
