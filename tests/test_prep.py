"""The prep document's check: lines about the user are backed by the profile, and "what to learn" is the fit report's gaps."""

import pytest

from jobfarming.documents.coaching import check_prep
from jobfarming.profile import load_profile

EXPERIENCE = """\
- id: acme
  organization: Acme Corp
  start: 2021-03
  end: present
  titles: [Account Executive]
  bullets:
    - id: acme-renewals
      text: Raised renewals by 40% by calling every account a quarter before its end date
"""
SKILLS = "- {id: salesforce, name: Salesforce, proof: []}\n"

FIT = {
    "requirements": [
        {"requirement": "Experience renewing accounts", "evidence": {"text": "Raised renewals by 40%", "cites": ["acme-renewals"]}},
        {"requirement": "Outbound prospecting", "gap": True},
        {"requirement": "MEDDIC (nice to have)", "gap": True},
    ],
    "deal_breakers": [],
    "verdict": "Maybe",
    "reason": {"text": "A must-have is a gap.", "cites": []},
}


@pytest.fixture
def profile(tmp_path):
    folder = tmp_path / "data" / "profile"
    folder.mkdir(parents=True)
    (folder / "experience.yaml").write_text(EXPERIENCE, encoding="utf-8")
    (folder / "skills.yaml").write_text(SKILLS, encoding="utf-8")
    return load_profile(tmp_path)


def prep(**changes):
    return {
        "guidelines": ["Say the number first, then how you got there."],
        "prepare": ["Read the three customer stories on the company's site."],
        "revise": [{"evidence": {"text": "Raised renewals by 40% at Acme Corp", "cites": ["acme", "acme-renewals"]},
                    "expect": "How you chose which accounts to call first."}],
        "learn": [{"gap": "Outbound prospecting", "advice": "Practise a cold call opening: who you are, why them, one question."},
                  {"gap": "MEDDIC (nice to have)", "advice": "Learn what each of the 6 letters stands for."}],
        "questions": [{"question": "How do you open a cold call?", "good_answer": ["A reason for calling that is about them."]},
                      {"question": "How do you save an account that wants to leave?", "good_answer": ["Find the real reason first."],
                       "evidence": [{"text": "I raised renewals by 40%.", "cites": ["acme-renewals"]}]}],
        **changes,
    }


def failures(results):
    return [(where, r.reasons) for where, r in results if r.status == "fail"]


def test_a_line_about_the_user_is_checked_against_the_profile_and_advice_is_not(profile):
    assert failures(check_prep(prep(), FIT, profile)) == []

    invented = prep()
    invented["revise"][0]["evidence"]["text"] = "Raised renewals by 60% at Acme Corp"
    invented["questions"][1]["evidence"].append({"text": "I ran our Salesforce pipeline at Acme Corp.", "cites": ["acme", "salesforce"]})

    assert failures(check_prep(invented, FIT, profile)) == [
        ("revise[0].evidence", ["`60%` is not in the cited entries (acme, acme-renewals)."]),
        ("questions[1].evidence[1]", ["`Salesforce` comes only from the skill `salesforce`, and no cited entry is in its proof. Cite an entry "
                                      "that shows it, or leave it out."]),
    ]


def test_what_to_learn_is_every_gap_of_the_fit_report_and_nothing_else(profile):
    learn = [{"gap": "Outbound prospecting", "advice": "Practise an opening."},
             {"gap": "Experience renewing accounts", "advice": "Read about renewals."},
             {"gap": "Outbound prospecting", "advice": "Practise again."}]

    assert failures(check_prep(prep(learn=learn), FIT, profile)) == [
        ("learn[1].gap", ["isn't a gap in the fit report. Copy a gap's `requirement` from fit.json word for word, or leave this out."]),
        ("learn[2].gap", ["is listed twice. Keep one."]),
        ("learn", ["leaves out a gap of the fit report: `MEDDIC (nice to have)`. Add it, with advice."]),
    ]

    no_gaps = {**FIT, "requirements": FIT["requirements"][:1]}
    assert failures(check_prep(prep(learn=[]), no_gaps, profile)) == []


@pytest.mark.parametrize("changes, where", [
    ({"guidelines": []}, "guidelines"),
    ({"prepare": "Read the site."}, "prepare"),
    ({"guidelines": ["Be brief.", " "]}, "guidelines[1]"),
    ({"guidelines": [{"text": "Be brief.", "cites": []}]}, "guidelines[0]"),
    ({"revise": []}, "revise"),
    ({"revise": ["Renewals"]}, "revise[0]"),
    ({"revise": [{"evidence": "Raised renewals by 40%", "expect": "How?"}]}, "revise[0].evidence"),
    ({"revise": [{"evidence": {"text": "Raised renewals by 40%", "cites": ["acme-renewals"]}}]}, "revise[0].expect"),
    ({"learn": None}, "learn"),
    ({"learn": [{"gap": ["Outbound prospecting"], "advice": "Practise."}]}, "learn[0].gap"),
    ({"learn": [{"gap": "Outbound prospecting"}]}, "learn[0].advice"),
    ({"questions": [{"question": "Why?", "good_answer": ["A reason.", " "]}]}, "questions[0].good_answer[1]"),
    ({"questions": []}, "questions"),
    ({"questions": [{"question": "", "good_answer": ["A reason."]}]}, "questions[0].question"),
    ({"questions": [{"question": "Why?", "good_answer": []}]}, "questions[0].good_answer"),
    ({"questions": [{"question": "Why?", "good_answer": ["A reason."], "evidence": "Renewals"}]}, "questions[0].evidence"),
    ({"questions": [{"question": "Why?", "good_answer": ["A reason."], "notes": "Hidden"}]}, "questions[0].notes"),
    ({"extra": ["Hidden"]}, "extra"),
])
def test_a_part_that_is_missing_empty_or_misshapen_is_named_with_its_fix(profile, changes, where):
    failed = failures(check_prep(prep(**changes), FIT, profile))

    assert where in [place for place, _ in failed]
    assert all(reasons and reasons[0] for _, reasons in failed)


def test_every_section_is_needed(profile):
    assert [place for place, _ in failures(check_prep({}, FIT, profile))] == ["guidelines", "prepare", "revise", "learn", "questions"]


def test_a_skill_without_proof_may_be_revised_by_name_but_never_claimed_as_used(profile):
    named = prep(revise=[{"evidence": {"text": "Salesforce", "cites": ["salesforce"]}, "expect": "What you used it for."}])
    assert failures(check_prep(named, FIT, profile)) == []

    claimed = prep(revise=[{"evidence": {"text": "I ran our Salesforce pipeline.", "cites": ["salesforce"]}, "expect": "How?"}])
    claimed["questions"][0]["evidence"] = [{"text": "I ran our Salesforce pipeline.", "cites": ["salesforce"]}]
    assert [place for place, _ in failures(check_prep(claimed, FIT, profile))] == ["revise[0].evidence", "questions[0].evidence[0]"]


def test_a_blank_line_about_the_user_fails(profile):
    blank = prep(revise=[{"evidence": {"text": " ", "cites": ["acme"]}, "expect": "How?"}])
    assert [place for place, _ in failures(check_prep(blank, FIT, profile))] == ["revise[0].evidence"]


@pytest.mark.parametrize("source", ["job", "preferences"])
def test_a_line_about_the_user_may_cite_only_the_profile(profile, source):
    document = prep(revise=[{"evidence": {"text": "Backend Engineer", "cites": [source]}, "expect": "How?"}])

    [(place, reasons)] = failures(check_prep(document, FIT, profile))

    assert place == "revise[0].evidence" and reasons[0].startswith(f"cites `{source}`")


def test_a_list_of_skills_without_proof_is_for_revising_only(tmp_path):
    folder = tmp_path / "data" / "profile"
    folder.mkdir(parents=True)
    (folder / "skills.yaml").write_text("- {id: jira, name: Jira, proof: []}\n- {id: clickup, name: ClickUp, proof: []}\n", encoding="utf-8")
    line = {"text": "Jira, ClickUp", "cites": ["jira", "clickup"]}
    document = prep(revise=[{"evidence": line, "expect": "How?"}],
                    questions=[{"question": "Why?", "good_answer": ["A reason."], "evidence": [line]}])

    assert [place for place, _ in failures(check_prep(document, FIT, load_profile(tmp_path)))] == ["questions[0].evidence[0]"]


def test_a_claim_next_to_a_skill_with_no_proof_is_checked_though_the_skill_alone_passes(profile):
    def revise(text):
        return prep(revise=[{"evidence": {"text": text, "cites": ["salesforce"]}, "expect": "x"}])

    assert failures(check_prep(revise("Salesforce"), FIT, profile)) == []
    assert failures(check_prep(revise("Moved the renewals desk, Salesforce"), FIT, profile)) != []
