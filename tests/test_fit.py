import textwrap

from jobfarming.fit import check_fit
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
        "reason": {"text": "Strong Python at Acme Corp, but Kubernetes is a gap.", "cites": ["acme", "job"]},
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
        {"requirement": "Go"},
        {"requirement": "", "gap": True},
        {"requirement": "SQL", "evidence": "Wrote SQL daily"},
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


def test_the_reason_is_a_traced_line_that_may_cite_the_job_description(tmp_path):
    def reason(text, cites):
        return report(reason={"text": text, "cites": cites})

    sentence = "Your Python at Acme Corp fits, but Globex wants Kubernetes, which you haven't used."

    assert failures(check_fit(reason(sentence, ["job", "acme"]), profile(tmp_path), DESCRIPTION)) == []
    assert [r for _, r in failures(check_fit(reason(sentence, ["acme"]), profile(tmp_path), DESCRIPTION))] == [
        ["`Globex` is not in the cited entries (acme).", "`Kubernetes` is not in the cited entries (acme)."]
    ]
    assert [w for w, _ in failures(check_fit(report(reason="Good fit."), profile(tmp_path), DESCRIPTION))] == ["reason"]


def test_evidence_can_not_cite_the_job_description(tmp_path):
    changed = report()
    changed["requirements"][1] = {"requirement": "Kubernetes in production", "evidence": {"text": "Kubernetes in production", "cites": ["job"]}}

    assert failures(check_fit(changed, profile(tmp_path), DESCRIPTION)) == [
        ("requirements[1].evidence", ["cites `job`, but no profile entry has that ID."])
    ]
