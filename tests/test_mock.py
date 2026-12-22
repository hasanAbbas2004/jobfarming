"""The mock summary's check: a better answer is backed by the profile, and the rest is the user's own words and feedback."""

import pytest
from test_prep import failures, profile  # noqa: F401  the same sample profile
from test_profile import write_profile

from jobfarming.documents.coaching import check_mock
from jobfarming.documents.render import render_mock
from jobfarming.profile import load_profile

BETTER = {"text": "I raised renewals by 40% at Acme Corp.", "cites": ["acme", "acme-renewals"]}


def mock(**changes):
    return {
        "questions": [
            {"question": "How do you save an account that wants to leave?", "answer": "I call them, 90% of the time it works.",
             "went_well": ["Started with the customer."], "to_fix": ["Say what you found out on the call."], "better_answer": [BETTER]},
            {"question": "What is churn?", "answer": "Not sure.", "went_well": [], "to_fix": ["The share of customers lost in a period."]},
        ],
        "went_well": ["Short answers."],
        "to_fix": ["Give a number for each result."],
        **changes,
    }


def test_a_better_answer_is_checked_and_the_users_words_and_the_feedback_are_not(profile):  # noqa: F811
    assert failures(check_mock(mock(), profile)) == []

    invented = mock()
    invented["questions"][0]["better_answer"] = [
        {"text": "I raised renewals by 90% at Acme Corp.", "cites": ["acme", "acme-renewals"]},
        {"text": "I tracked it in Salesforce.", "cites": ["salesforce"]},
        {"text": "I called clinics.", "cites": []},
    ]
    assert [where for where, _ in failures(check_mock(invented, profile))] == [
        "questions[0].better_answer[0]", "questions[0].better_answer[1]", "questions[0].better_answer[2]"]


def test_a_session_still_going_passes_with_no_overall_notes(profile):  # noqa: F811
    session = mock()
    del session["went_well"], session["to_fix"]

    assert failures(check_mock(session, profile)) == []


@pytest.mark.parametrize("document, where", [
    ({}, "questions"),
    (mock(questions=[]), "questions"),
    (mock(questions=["What is churn?"]), "questions[0]"),
    (mock(questions=[{"question": "Q", "answer": " ", "went_well": [], "to_fix": []}]), "questions[0].answer"),
    (mock(questions=[{"question": "Q", "answer": "A", "went_well": []}]), "questions[0].to_fix"),
    (mock(questions=[{"question": "Q", "answer": "A", "went_well": [], "to_fix": [], "score": 4}]), "questions[0].score"),
    (mock(questions=[{"question": "Q", "answer": "A", "went_well": [], "to_fix": [], "better_answer": "Text"}]), "questions[0].better_answer"),
    (mock(to_fix=[BETTER]), "to_fix[0]"),
    (mock(to_fix=None), "to_fix"),
    (mock(went_well=[BETTER]), "went_well[0]"),
    (mock(questions=[{"question": " ", "answer": "A", "went_well": [], "to_fix": []}]), "questions[0].question"),
    (mock(questions=[{"question": "Q", "answer": "A", "went_well": [BETTER], "to_fix": []}]), "questions[0].went_well[0]"),
    (mock(verdict="Good"), "verdict"),
])
def test_a_summary_in_the_wrong_shape_names_the_place(profile, document, where):  # noqa: F811
    assert [w for w, _ in failures(check_mock(document, profile))] == [where]


def test_the_page_starts_with_what_to_fix_and_shows_each_question_with_its_feedback():
    html = render_mock(mock(), company="A&B <Co>", role="Account Executive", day="2026-12-19")

    body = html[html.index("<main>"):]
    in_order = ["2026-12-19", "Account Executive at A&amp;B &lt;Co&gt;", "numbers, dates and names", "What to fix", "Give a number for each result.",
                "What went well", "Short answers.", "Questions", "How do you save an account", "Your answer", "I call them, 90%",
                "Started with the customer.", "Say what you found out", "I raised renewals by 40%", "(acme, acme-renewals)",
                "What is churn?", "Not sure.", "The share of customers"]
    places = [body.index(text) for text in in_order]
    assert places == sorted(places)
    assert "<Co>" not in html


def test_the_page_escapes_everything_and_leaves_out_empty_parts():
    x = "<b>x</b>"
    question = {"question": x, "answer": x, "went_well": [x], "to_fix": [x], "better_answer": [{"text": x, "cites": [x]}]}
    assert "<b>" not in render_mock({"questions": [question], "went_well": [x], "to_fix": [x]}, company=x, role=x, day=x)

    bare = render_mock({"questions": [{"question": "Q", "answer": "A", "went_well": [], "to_fix": []}]}, company="Acme", role="Dev", day="2026-12-19")
    assert "What to fix" not in bare and "<ul class=\"advice\">\n\n" not in bare


def test_a_better_answer_cannot_be_a_bare_list_of_skills_with_no_proof(tmp_path):
    write_profile(tmp_path, skills="- {id: jira, name: Jira}\n- {id: clickup, name: ClickUp}\n")
    question = {"question": "Q", "answer": "A", "went_well": [], "to_fix": [], "better_answer": [{"text": "Jira, ClickUp", "cites": ["jira", "clickup"]}]}

    assert [w for w, _ in failures(check_mock({"questions": [question]}, load_profile(tmp_path)))] == ["questions[0].better_answer[0]"]


def test_each_part_of_the_feedback_stands_under_its_own_label():
    html = render_mock(mock(), company="Acme", role="Dev", day="2026-12-19")

    body = html[html.index("How do you save an account"):]
    in_order = ["Went well", "Started with the customer.", "To fix", "Say what you found out", "Better answer", "I raised renewals"]
    places = [body.index(text) for text in in_order]
    assert places == sorted(places)
    assert "nothing was checked against" in html
