import json
import re

from jobfarming.documents.trace import Line, Result, as_line, check_lines, quoted_in, unbacked
from jobfarming.profile import STYLE_ONLY, Preferences, Profile
from jobfarming.search import FilterHit, company_key, passes_filters

VERDICTS = ("Go", "Maybe", "Skip")
NICE_TO_HAVE = re.compile(r"\(\s*nice\s+to\s+have\s*\)", re.IGNORECASE)

# A reason that says nothing is missing, and the words that make it allow for a gap after all.
NOTHING_MISSING = re.compile(r"\b(?:no|without(?: any)?|zero) gaps?\b(?! in\b)|\b(?:meet|match|cover|satisf|fulfil|back)\w* (?:every|all)(?: of)?(?: the| its| their)? "
                             r"(?:job's )?requirements?\b", re.IGNORECASE)
ALLOWS_FOR_GAPS = re.compile(r"\b(?:except|but|apart|aside|besides|save for|bar|other than|only|one|two|three|several|some|a few|however|though|although|while|not|cannot|never|nearly|almost|must-haves?|nice)\b|n['’]t\b",
                             re.IGNORECASE)


def gaps(report: dict) -> list[str]:
    """The requirements a fit report marks as gaps, each in its own words."""
    requirements = report.get("requirements")
    return [r["requirement"] for r in requirements if isinstance(r, dict) and r.get("gap") is True and isinstance(r.get("requirement"), str)
            ] if isinstance(requirements, list) else []


def check_requirements(report: dict, profile: Profile, description: str) -> list[tuple[str, Result]]:
    """Every problem in a fit report's requirements, their evidence and gaps: the part of it other outputs build on."""
    found: list[tuple[str, Result]] = []

    def fail(where: str, node, *why: str):
        found.append((where, Result(Line(str(node)), "fail", list(why))))

    requirements = report.get("requirements")
    if not isinstance(requirements, list) or not requirements:
        fail("requirements", requirements, "list the job's requirements, each with its evidence or marked as a gap.")
        requirements = []
    for n, item in enumerate(requirements):
        where = f"requirements[{n}]"
        if not isinstance(item, dict) or not isinstance(item.get("requirement"), str) or not item["requirement"].strip():
            fail(where, item, "a requirement is an object whose `requirement` is the job's wording of it, such as `5+ years of Python`.")
            continue
        wording = NICE_TO_HAVE.sub("", item["requirement"])
        invented = unbacked(wording, description, title=True)  # often just a name: `Kubernetes`
        if invented:
            fail(where, item["requirement"], *(f"`{fact}` is not in the job description. Write the requirement in the job's own words." for fact in invented))
        has_evidence, is_gap = "evidence" in item, item.get("gap") is True
        if has_evidence == is_gap:
            fail(where, item, 'give a requirement either `evidence` (a line citing profile entries) or `"gap": true`, not both or neither.')
        elif has_evidence:
            line = as_line(item["evidence"])
            if line is None:
                fail(f"{where}.evidence", item["evidence"], 'evidence is a line: {"text": ..., "cites": [profile entry IDs]}.')
            else:
                found.append((f"{where}.evidence", _checked(line, profile, work=True)))
    return found


def unlisted_deal_breakers(report: dict, hits: list[FilterHit]) -> list[FilterHit]:
    """The search filter hits that force Skip, but that the fit report doesn't list as deal-breakers."""
    breakers = report.get("deal_breakers")
    listed = {b.get("preference") for b in breakers if isinstance(b, dict)} if isinstance(breakers, list) else set()
    return [hit for hit in hits if hit.forces_skip and hit.preference not in listed]


def check_fit(report: dict, profile: Profile, description: str, job: dict | None = None) -> list[tuple[str, Result]]:
    """Every problem in a fit report, as (place in the report, result), in the same form as `check_document`. Given
    the job's `company` and `role`, a search filter the job fails that forces Skip must be listed as a deal-breaker."""
    found = check_requirements(report, profile, description)

    def fail(where: str, node, *why: str):
        found.append((where, Result(Line(str(node)), "fail", list(why))))

    preferences = profile.preferences.model_dump(exclude=set(STYLE_ONLY)) if profile.preferences else {}  # a style rule rules out no job
    set_preferences = [name for name, value in preferences.items() if value not in (None, [], "")]
    filtered = passes_filters({**job, "description": description}, profile.preferences)[1] if job is not None else []
    # The filter's own words count as the job's: a description saved as markup is quoted as the filter read it.
    location = job["location"] if job and isinstance(job.get("location"), str) else ""  # saved with a pasted text that didn't say it
    filter_says = {(hit.preference, hit.job_says) for hit in filtered}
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
        elif not quoted_in(hit["job_says"], f"{description}\n{location}") and (hit["preference"], hit["job_says"]) not in filter_says and not (
                hit["preference"] == "blocked_companies" and job and company_key(hit["job_says"]) == company_key(job["company"])):
            fail(where, hit, f"`{hit['job_says']}` isn't in the job description. Quote the job's own words.")
    for hit in unlisted_deal_breakers({"deal_breakers": deal_breakers}, filtered):
        fail("deal_breakers", json.dumps(deal_breakers, ensure_ascii=False),
             f"{hit.reason} Add {json.dumps(hit.deal_breaker, ensure_ascii=False)} to deal_breakers and set the verdict to Skip.")

    verdict = report.get("verdict")
    if verdict not in VERDICTS:
        fail("verdict", verdict, f"the verdict is one of {', '.join(VERDICTS)}.")
    elif deal_breakers and verdict != "Skip":
        fail("verdict", verdict, "a job that hits a deal-breaker is a Skip, whatever else fits. Set the verdict to Skip.")
    elif verdict == "Go" and any(not NICE_TO_HAVE.search(gap) for gap in gaps(report)):
        fail("verdict", verdict, "a Go has no must-have gaps, and this job has some. Set the verdict to Maybe or Skip.")

    line = as_line(report.get("reason"))
    if line and (missing := gaps(report)) and NOTHING_MISSING.search(line.text) and not (
            ALLOWS_FOR_GAPS.search(line.text) or _names_one(line.text, missing)):
        fail("reason", line.text, f"it says nothing is missing, but the report marks a gap: `{missing[0]}`. Name the gap, or say what is met.")
    if line is None:
        fail("reason", report.get("reason"), 'the reason is one sentence written as a line: {"text": ..., "cites": [profile entry IDs]}.')
    elif not line.cites:
        stated = unbacked(line.text, " ".join(VERDICTS))
        if stated:
            fail("reason", line.text, f"the reason states {', '.join(f'`{f}`' for f in stated)}: cite the profile entries (or `preferences`) it comes from, or leave it out.")
    elif "preferences" in line.cites and profile.preferences is None:
        fail("reason", line.text, "cites `preferences`, but you have no preferences.yaml yet. Fill it in, or cite profile entries only.")
    else:
        found.append(("reason", _checked(line, profile, extra_sources={"preferences": Preferences(**profile.preferences.model_dump(exclude=set(STYLE_ONLY)))}, common=" ".join(VERDICTS))))

    return found


def _names_one(text: str, missing: list[str]) -> bool:
    """Whether the text names one of these gaps, by any longer word of it: said with its gap, a claim to meet the rest is fair."""
    said = set(re.findall(r"\w{4,}", text.lower()))
    return any(said & set(re.findall(r"\w{4,}", gap.lower())) for gap in missing)


def _checked(line: Line, profile: Profile, extra_sources: dict | None = None, common: str = "", work: bool = False) -> Result:
    [result] = check_lines([line], profile, extra_sources, common, work)
    return result
