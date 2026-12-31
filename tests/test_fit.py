import textwrap

import pytest

from jobfarming.documents.fit import check_fit
from jobfarming.profile import load_profile

EXPERIENCE = """\
- id: acme
  organization: Acme Corp
  start: 2021-03
  end: present
  titles: [Senior Engineer]
  bullets:
    - id: acme-billing
      text: Cut billing errors by 40% by rebuilding the invoicing service in Python
"""

PREFERENCES = """\
locations: [Remote, Karachi]
min_salary: {amount: 3000, currency: USD, period: month}
deal_breakers: [On-site only roles]
"""

DESCRIPTION = "Backend Engineer at Globex. 5+ years of Python. Kubernetes in production. Fully remote, $4,000/month.\n"


def profile(tmp_path):
    folder = tmp_path / "data" / "profile"
    folder.mkdir(parents=True, exist_ok=True)
    for name, text in {"experience": EXPERIENCE, "preferences": PREFERENCES}.items():
        (folder / f"{name}.yaml").write_text(textwrap.dedent(text), encoding="utf-8")
    return load_profile(tmp_path)


def report(**changes):
    return {
        "requirements": [
            {"requirement": "5+ years of Python", "evidence": {"text": "Rebuilt the invoicing service in Python", "cites": ["acme-billing"]}},
            {"requirement": "Kubernetes in production", "gap": True},
        ],
        "deal_breakers": [],
        "verdict": "Maybe",
        "reason": {"text": "Strong Python at Acme Corp, but a must-have is a gap.", "cites": ["acme"]},
        **changes,
    }


def failures(results):
    return [(where, r.reasons) for where, r in results if r.status == "fail"]


def test_evidence_is_trace_checked_and_a_failure_says_which_requirement(tmp_path):
    changed = report()
    changed["requirements"][0]["evidence"]["text"] = "Rebuilt the invoicing service in Python and Kafka"

    assert failures(check_fit(changed, profile(tmp_path), DESCRIPTION)) == [
        ("requirements[0].evidence", ["`Kafka` is not in the cited entries (acme-billing)."])
    ]


def test_each_requirement_has_either_evidence_or_a_gap(tmp_path):
    requirements = [
        {"requirement": "Python", "evidence": {"text": "Python", "cites": ["acme-billing"]}, "gap": True},
        {"requirement": "Kubernetes in production"},
        {"requirement": "", "gap": True},
        {"requirement": "Python", "evidence": "Wrote Python daily"},
    ]

    failed = failures(check_fit(report(requirements=requirements), profile(tmp_path), DESCRIPTION))

    assert [where for where, _ in failed] == ["requirements[0]", "requirements[1]", "requirements[2]", "requirements[3].evidence"]
    assert all(reasons and reasons[0] for _, reasons in failed)


def test_the_verdict_is_go_maybe_or_skip_and_a_deal_breaker_forces_skip(tmp_path):
    hit = [{"preference": "locations", "job_says": "Fully remote"}]

    assert [w for w, _ in failures(check_fit(report(verdict="Yes"), profile(tmp_path), DESCRIPTION))] == ["verdict"]
    assert failures(check_fit(report(deal_breakers=hit, verdict="Maybe"), profile(tmp_path), DESCRIPTION)) == [
        ("verdict", ["a job that hits a deal-breaker is a Skip, whatever else fits. Set the verdict to Skip."])
    ]
    assert failures(check_fit(report(deal_breakers=hit, verdict="Skip"), profile(tmp_path), DESCRIPTION)) == []


def test_a_deal_breaker_names_a_preference_the_user_set_and_quotes_the_job(tmp_path):
    hits = [
        {"preference": "min_salary", "job_says": "$4,000/month"},
        {"preference": "work_authorization", "job_says": "Fully remote"},
        {"preference": "locations", "job_says": "Must relocate to Berlin"},
        {"preference": "deal_breakers", "job_says": "fully   REMOTE"},
    ]

    failed = failures(check_fit(report(deal_breakers=hits, verdict="Skip"), profile(tmp_path), DESCRIPTION))

    assert [where for where, _ in failed] == ["deal_breakers[1]", "deal_breakers[2]"]
    assert "work_authorization" in failed[0][1][0]
    assert "isn't in the job description" in failed[1][1][0]


def test_the_reason_is_backed_by_the_profile_alone_never_by_the_job(tmp_path):
    def reason(text, cites):
        return failures(check_fit(report(reason={"text": text, "cites": cites}), profile(tmp_path), DESCRIPTION))

    assert reason("Your Python at Acme Corp fits, but some must-haves are gaps.", ["acme"]) == []
    assert reason("Some must-haves are gaps, and the location breaks your preferences.", []) == []
    assert [w for w, _ in reason("You ran Kubernetes in production at Globex for 5 years.", ["job", "acme"])] == ["reason"]
    assert [w for w, _ in reason("You have 5+ years of Kubernetes at Globex.", ["job"])] == ["reason"]
    assert [w for w, _ in reason("You have used Kubernetes at Acme Corp.", [])] == ["reason"]
    assert [w for w, _ in failures(check_fit(report(reason="Good fit."), profile(tmp_path), DESCRIPTION))] == ["reason"]


def test_evidence_can_not_cite_the_job_description(tmp_path):
    changed = report()
    changed["requirements"][1] = {"requirement": "Kubernetes in production", "evidence": {"text": "Kubernetes in production", "cites": ["job"]}}

    assert failures(check_fit(changed, profile(tmp_path), DESCRIPTION)) == [
        ("requirements[1].evidence", ["cites `job`, but only a cover letter or an application answer may cite `job`. Here every fact must come from the profile."])
    ]


def test_a_requirements_numbers_and_names_must_be_in_the_job(tmp_path):
    requirements = [
        {"requirement": "5+ years of Python", "gap": True},
        {"requirement": "Kubernetes in production (nice to have)", "gap": True},
        {"requirement": "10+ years of Python", "gap": True},
        {"requirement": "Experience at Google", "gap": True},
    ]

    failed = failures(check_fit(report(requirements=requirements), profile(tmp_path), DESCRIPTION))

    assert failed == [
        ("requirements[2]", ["`10` is not in the job description. Write the requirement in the job's own words."]),
        ("requirements[3]", [
            "`Experience` is not in the job description. Write the requirement in the job's own words.",
            "`Google` is not in the job description. Write the requirement in the job's own words.",
        ]),
    ]


def test_an_empty_deal_breaker_quote_fails(tmp_path):
    hits = [
        {"preference": "locations", "job_says": "  "},
        {"preference": "locations", "job_says": ""},
        {"preference": "locations", "job_says": "Fully remote"},
    ]

    failed = failures(check_fit(report(deal_breakers=hits, verdict="Skip"), profile(tmp_path), DESCRIPTION))

    assert [where for where, _ in failed] == ["deal_breakers[0]", "deal_breakers[1]"]


def test_requirements_and_deal_breakers_must_be_lists_and_requirements_not_empty(tmp_path):
    for changes, place in [
        ({"requirements": None}, "requirements"),
        ({"requirements": []}, "requirements"),
        ({"requirements": "Python"}, "requirements"),
        ({"deal_breakers": None}, "deal_breakers"),
        ({"deal_breakers": {"preference": "locations"}}, "deal_breakers"),
    ]:
        failed = failures(check_fit(report(**changes), profile(tmp_path), DESCRIPTION))

        assert [where for where, _ in failed] == [place], changes


def test_a_go_has_no_must_have_gaps(tmp_path):
    nice_gap = report(verdict="Go")
    nice_gap["requirements"][1]["requirement"] = "Kubernetes in production (nice to have)"

    must_gap = failures(check_fit(report(verdict="Go"), profile(tmp_path), DESCRIPTION))

    assert [where for where, _ in must_gap] == ["verdict"]
    assert "must-have" in must_gap[0][1][0]
    assert failures(check_fit(nice_gap, profile(tmp_path), DESCRIPTION)) == []


def test_a_gap_is_exactly_true_and_evidence_is_exactly_a_line(tmp_path):
    changed = report()
    changed["requirements"] += [
        {"requirement": "Kubernetes in production", "gap": "yes"},
        {"requirement": "Python", "evidence": {"text": "Python", "cites": "acme"}},
        {"requirement": "Python", "evidence": {"text": "Python", "cites": ["acme"], "note": "x"}},
    ]

    failed = failures(check_fit(changed, profile(tmp_path), DESCRIPTION))

    assert [where for where, _ in failed] == ["requirements[2]", "requirements[3].evidence", "requirements[4].evidence"]


def test_the_reason_may_cite_the_users_preferences_for_what_they_want(tmp_path):
    def reason_failures(text, cites):
        return [w for w, _ in failures(check_fit(report(reason={"text": text, "cites": cites}), profile(tmp_path), DESCRIPTION))]

    assert reason_failures("Strong Python at Acme Corp, and you want Karachi or remote work.", ["acme", "preferences"]) == []
    assert reason_failures("You want Karachi or remote work.", []) == ["reason"]
    assert reason_failures("You want Berlin or remote work.", ["preferences"]) == ["reason"]


def test_citing_preferences_with_no_preferences_file_says_to_fill_it_in(tmp_path):
    (folder := tmp_path / "data" / "profile").mkdir(parents=True)
    (folder / "experience.yaml").write_text(textwrap.dedent(EXPERIENCE), encoding="utf-8")

    failed = failures(check_fit(report(reason={"text": "You want remote work.", "cites": ["preferences"]}), load_profile(tmp_path), DESCRIPTION))

    assert failed == [("reason", ["cites `preferences`, but you have no preferences.yaml yet. Fill it in, or cite profile entries only."])]


def test_the_nice_to_have_mark_is_read_in_any_case(tmp_path):
    changed = report(verdict="Go")
    changed["requirements"][1]["requirement"] = "Kubernetes in production (Nice to Have)"

    assert failures(check_fit(changed, profile(tmp_path), DESCRIPTION)) == []


def test_a_deal_breaker_quote_may_differ_from_the_job_in_quote_marks_dashes_and_spaces(tmp_path):
    job = "Backend Engineer at Globex. On‑site in “Berlin” – 5 days a week.\n"
    hit = {"preference": "locations", "job_says": 'on-site in "Berlin" - 5 days'}

    assert failures(check_fit(report(deal_breakers=[hit], verdict="Skip", requirements=[{"requirement": "Backend", "gap": True}]), profile(tmp_path), job)) == []


def test_the_reason_may_name_the_verdict(tmp_path):
    reason = {"text": "Every must-have but one has evidence, so this is a Maybe rather than a Go.", "cites": []}

    assert failures(check_fit(report(reason=reason), profile(tmp_path), DESCRIPTION)) == []
    cited = {"text": "Strong Python at Acme Corp, but a must-have is a gap: a Maybe.", "cites": ["acme"]}
    assert failures(check_fit(report(reason=cited), profile(tmp_path), DESCRIPTION)) == []


def test_evidence_from_a_skill_needs_an_entry_in_its_proof(tmp_path):
    profile(tmp_path)
    (tmp_path / "data" / "profile" / "skills.yaml").write_text(
        "- {id: python, name: Python, proof: [acme-billing]}\n- {id: kubernetes, name: Kubernetes, proof: []}\n", encoding="utf-8")
    skilled = load_profile(tmp_path)
    changed = report()
    changed["requirements"][0]["evidence"] = {"text": "Python", "cites": ["python", "acme-billing"]}
    changed["requirements"][1] = {"requirement": "Kubernetes in production", "evidence": {"text": "Ran Kubernetes daily", "cites": ["kubernetes"]}}

    failed = failures(check_fit(changed, skilled, DESCRIPTION))

    assert failed == [("requirements[1].evidence", [
        "`Kubernetes` comes only from the skill `kubernetes`, and no cited entry is in its proof. Cite an entry that shows it, or leave it out."
    ])]


def test_a_requirement_is_checked_from_its_first_word(tmp_path):
    changed = report()
    changed["requirements"].append({"requirement": "Terraform", "gap": True})

    assert failures(check_fit(changed, profile(tmp_path), DESCRIPTION)) == [
        ("requirements[2]", ["`Terraform` is not in the job description. Write the requirement in the job's own words."])
    ]


def test_a_deal_breaker_has_exactly_a_preference_and_the_jobs_words(tmp_path):
    shape = 'a deal-breaker is {"preference": the preference it breaks, "job_says": the job\'s own words}.'
    for hit in [{"preference": "locations"}, {"preference": "locations", "job_says": "Fully remote", "note": "x"}]:
        changed = report(deal_breakers=[hit], verdict="Skip")

        assert failures(check_fit(changed, profile(tmp_path), DESCRIPTION)) == [("deal_breakers[0]", [shape])]


FILTERS = """\
locations: [Remote, Karachi]
max_years_required: 3
blocked_companies:
  - {name: Initech, reason: The process was a mess}
"""


FILTERED = DESCRIPTION + "Requirements:\n- 5+ years of experience in payments.\n"


def filtered_profile(tmp_path):
    (tmp_path / "data" / "profile").mkdir(parents=True, exist_ok=True)
    (tmp_path / "data" / "profile" / "preferences.yaml").write_text(FILTERS, encoding="utf-8")
    (tmp_path / "data" / "profile" / "experience.yaml").write_text(textwrap.dedent(EXPERIENCE), encoding="utf-8")
    return load_profile(tmp_path)


def test_a_job_that_fails_a_filter_must_list_it_as_a_deal_breaker_and_be_a_skip(tmp_path):
    job = {"company": "Initech", "role": "Backend Engineer"}

    failed = failures(check_fit(report(), filtered_profile(tmp_path), FILTERED, job))

    assert [where for where, _ in failed] == ["deal_breakers", "deal_breakers"]
    assert failed[0][1] == ['You blocked Initech: The process was a mess. Add {"preference": "blocked_companies", "job_says": "Initech"} '
                            "to deal_breakers and set the verdict to Skip."]
    assert failed[1][1] == ["The job asks for 5+ years of experience; your limit is 3. Add "
                            '{"preference": "max_years_required", "job_says": "5+ years of experience in payments."} to deal_breakers and set the verdict to Skip.']


def test_a_report_that_lists_the_failed_filters_passes_and_the_blocked_name_needs_no_quote_from_the_description(tmp_path):
    job = {"company": "Initech", "role": "Backend Engineer"}
    hits = [{"preference": "blocked_companies", "job_says": "initech"}, {"preference": "max_years_required", "job_says": "years of experience in payments"}]

    assert failures(check_fit(report(deal_breakers=hits, verdict="Skip"), filtered_profile(tmp_path), FILTERED, job)) == []


def test_the_years_quote_the_filter_gives_is_accepted_even_when_the_description_was_markup(tmp_path):
    description = DESCRIPTION + "<p>Requirements:</p><ul><li>5+ years of <b>backend</b> experience</li></ul>"
    job = {"company": "Globex", "role": "Backend Engineer"}
    hits = [{"preference": "max_years_required", "job_says": "5+ years of backend experience"}]

    assert failures(check_fit(report(deal_breakers=hits, verdict="Skip"), filtered_profile(tmp_path), description, job)) == []


def test_only_a_blocked_company_may_be_quoted_from_the_company_name(tmp_path):
    job = {"company": "Initech", "role": "Backend Engineer"}
    hits = [{"preference": "blocked_companies", "job_says": "Initech"}, {"preference": "locations", "job_says": "Initech"}]

    failed = failures(check_fit(report(deal_breakers=hits, verdict="Skip"), filtered_profile(tmp_path), DESCRIPTION, job))

    assert failed == [("deal_breakers[1]", ["`Initech` isn't in the job description. Quote the job's own words."])]


@pytest.mark.parametrize("field, value", [("writing_rules", "Lead with Kubernetes at Initech for 9 years"),
                                          ("never_use", "Kubernetes at Initech for 9 years")])
def test_a_writing_rule_or_a_word_never_to_use_is_never_a_deal_breaker_nor_backs_a_reason(tmp_path, field, value):
    folder = tmp_path / "data" / "profile"
    profile(tmp_path)
    (folder / "preferences.yaml").write_text(PREFERENCES + f"{field}: [{value}]\n", encoding="utf-8")
    loaded = load_profile(tmp_path)

    hit = [{"preference": field, "job_says": "Kubernetes in production"}]
    failed = failures(check_fit(report(deal_breakers=hit, verdict="Skip"), loaded, DESCRIPTION))
    assert [where for where, _ in failed] == ["deal_breakers[0]"]
    assert field not in failed[0][1][0].split("Use one of:")[-1]

    reason = {"text": "You have 9 years of Kubernetes at Initech.", "cites": ["preferences"]}
    assert [w for w, _ in failures(check_fit(report(reason=reason), loaded, DESCRIPTION))] == ["reason"]


WHERE_AND_TITLE = """\
locations: [Remote, Karachi]
blocked_locations: [US, San Francisco]
blocked_location_phrases: [US only]
blocked_title_words: [Senior]
"""


def test_a_blocked_location_phrase_or_title_word_is_only_a_warning_and_may_be_listed_in_the_filters_words(tmp_path):
    filtered_profile(tmp_path)
    (tmp_path / "data" / "profile" / "preferences.yaml").write_text(WHERE_AND_TITLE, encoding="utf-8")
    loaded = load_profile(tmp_path)
    description = "Location: Remote - US\nAdditional locations: San Francisco\n\n" + DESCRIPTION + "This role is US\nonly.\n"
    job = {"company": "Globex", "role": "Senior Backend Engineer"}

    assert failures(check_fit(report(), loaded, description, job)) == []  # the user chose the job: the fit report judges it

    hits = [{"preference": "blocked_locations", "job_says": "Remote - US; San Francisco"},
            {"preference": "blocked_location_phrases", "job_says": "US only"},
            {"preference": "blocked_title_words", "job_says": "Senior Backend Engineer"}]
    assert failures(check_fit(report(deal_breakers=hits, verdict="Skip"), loaded, description, job)) == []


@pytest.mark.parametrize("name", ["Classic", "Standard"])
def test_the_cv_template_is_never_a_deal_breaker_nor_backs_a_reason(tmp_path, name):
    folder = tmp_path / "data" / "profile"
    profile(tmp_path)
    (folder / "preferences.yaml").write_text(PREFERENCES + "cv_template: classic\n", encoding="utf-8")
    loaded = load_profile(tmp_path)

    hit = [{"preference": "cv_template", "job_says": "Kubernetes in production"}]
    [(where, _)] = failures(check_fit(report(deal_breakers=hit, verdict="Skip"), loaded, DESCRIPTION))
    assert where == "deal_breakers[0]"

    reason = {"text": f"You want work at {name}.", "cites": ["preferences"]}
    assert [w for w, _ in failures(check_fit(report(reason=reason), loaded, DESCRIPTION))] == ["reason"]


def test_a_deal_breaker_may_quote_the_location_the_job_was_saved_with(tmp_path):
    report = {"requirements": [{"requirement": "Kubernetes in production", "gap": True}],
              "deal_breakers": [{"preference": "locations", "job_says": "Toronto, Canada (on-site)"}],
              "verdict": "Skip", "reason": {"text": "The job is on-site, and you want remote work.", "cites": []}}
    job = {"company": "Globex", "role": "Backend Engineer", "location": "Toronto, Canada (on-site)"}

    def refused(job):
        return [result for _, result in check_fit(report, load_profile(tmp_path), DESCRIPTION, job) if result.status == "fail"]
    profile(tmp_path)

    assert not refused(job)
    assert refused(job | {"location": "Berlin"})


@pytest.mark.parametrize("claim", ["You meet every requirement at Acme Corp.", "Python at Acme Corp, and there are no gaps.",
                                   "Your work at Acme Corp covers all of the requirements."])
def test_a_reason_that_says_nothing_is_missing_fails_while_the_report_has_a_gap(tmp_path, claim):
    you, reason = profile(tmp_path), {"text": claim, "cites": ["acme"]}

    assert failures(check_fit(report(reason=reason), you, DESCRIPTION)) == [
        ("reason", ["it says nothing is missing, but the report marks a gap: `Kubernetes in production`. Name the gap, or say what is met."])]
    no_gaps = report(reason=reason, verdict="Go")
    no_gaps["requirements"].pop()
    assert failures(check_fit(no_gaps, you, DESCRIPTION)) == []


@pytest.mark.parametrize("fair", ["You meet every requirement except one at Acme Corp.", "You don't meet all the requirements from Acme Corp alone.",
                                  "Python at Acme Corp, with no gaps in the must-haves.", "You meet all but one requirement.",
                                  "You meet all the requirements with one gap.", "No gaps in Python at Acme Corp.",
                                  "Acme Corp covers all requirements aside from production clusters.", "Acme Corp covers all requirements save for one.",
                                  "You cannot meet all requirements from Acme Corp.", "Meets all requirements at Acme Corp; running clusters in production is a gap."])
def test_a_reason_that_allows_for_the_gap_passes(tmp_path, fair):
    assert failures(check_fit(report(reason={"text": fair, "cites": ["acme"]}), profile(tmp_path), DESCRIPTION)) == []
