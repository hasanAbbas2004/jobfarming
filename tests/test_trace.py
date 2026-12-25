import textwrap

import pytest

from jobfarming.documents.trace import Line, check_document, check_lines
from jobfarming.profile import load_profile

EXPERIENCE = """\
- id: acme
  organization: Acme Corp
  location: Berlin, Germany
  start: 2021-03
  end: present
  titles: [Senior Engineer, Tech Lead]
  bullets:
    - id: acme-billing
      text: Cut billing errors by 40% by rebuilding the invoicing service in Python and PostgreSQL
    - id: acme-team
      text: Led a team of six engineers across two time zones
"""


def profile(tmp_path, **files):
    folder = tmp_path / "data" / "profile"
    folder.mkdir(parents=True, exist_ok=True)
    for name, text in {"experience": EXPERIENCE, **files}.items():
        (folder / f"{name}.yaml").write_text(textwrap.dedent(text), encoding="utf-8")
    return load_profile(tmp_path)


def check(tmp_path, text, cites, **files):
    [result] = check_lines([Line(text, cites)], profile(tmp_path, **files))
    return result


def test_reworded_line_with_facts_from_its_cited_entry_passes(tmp_path):
    result = check(tmp_path, "Rebuilt the invoicing service in Python and PostgreSQL, cutting billing errors 40%", ["acme-billing"])

    assert result.status == "pass"
    assert result.reasons == []


def test_invented_number_fails_and_names_the_number(tmp_path):
    result = check(tmp_path, "Cut billing errors by 45% by rebuilding the invoicing service", ["acme-billing"])

    assert result.status == "fail"
    assert any("45%" in reason for reason in result.reasons)


def test_citing_an_unknown_id_fails_and_names_it(tmp_path):
    result = check(tmp_path, "Led a team of engineers", ["acme-teams"])

    assert result.status == "fail"
    assert any("acme-teams" in reason for reason in result.reasons)


def test_invented_tool_fails_and_names_it(tmp_path):
    result = check(tmp_path, "Rebuilt the invoicing service in Python and Kafka", ["acme-billing"])

    assert result.status == "fail"
    assert any("Kafka" in reason for reason in result.reasons)


def test_invented_date_fails_and_names_the_date(tmp_path):
    result = check(tmp_path, "Senior Engineer at Acme Corp since March 2020", ["acme"])

    assert result.status == "fail"
    assert result.reasons == ["`March 2020` is not in the cited entries (acme)."]


def test_a_date_from_the_profile_passes_whichever_way_it_is_written(tmp_path):
    lines = [Line("Tech Lead at Acme Corp since Mar. 2021", ["acme"]), Line("Tech Lead at Acme Corp since 2021", ["acme"])]

    results = check_lines(lines, profile(tmp_path))

    assert [r.status for r in results] == ["pass", "pass"]


def test_facts_spread_across_several_cited_entries_pass(tmp_path):
    result = check(tmp_path, "Led six engineers at Acme Corp and cut billing errors by 40%", ["acme", "acme-team", "acme-billing"])

    assert result.status == "pass"


def test_a_fact_from_an_entry_that_is_not_cited_fails(tmp_path):
    result = check(tmp_path, "Led six engineers and cut billing errors by 40%", ["acme-team"])

    assert result.reasons == ["`40%` is not in the cited entries (acme-team)."]


def test_text_that_is_not_a_claim_is_marked_unchecked(tmp_path):
    result = check_lines([Line("Key Projects 2024", claim=False)], profile(tmp_path))[0]

    assert (result.status, result.reasons) == ("unchecked", [])


def test_a_claim_that_cites_nothing_fails(tmp_path):
    result = check(tmp_path, "Built things", [])

    assert result.status == "fail"
    assert "cites no profile entries" in result.reasons[0]


def test_percent_written_as_a_word_matches_the_symbol(tmp_path):
    result = check(tmp_path, "Cut billing errors by 40 percent", ["acme-billing"])

    assert result.status == "pass"


def test_money_formats_match_but_a_plain_number_is_not_a_percent(tmp_path):
    projects = """\
    - id: shop
      name: Shop
      bullets:
        - id: shop-revenue
          text: Raised monthly revenue to $12,000 and conversion by 3.5%
    """
    lines = [
        Line("Grew monthly revenue to $12k", ["shop-revenue"]),
        Line("Lifted conversion by 3.5 percent", ["shop-revenue"]),
        Line("Grew monthly revenue to €12k", ["shop-revenue"]),
        Line("Served 12 clients", ["shop-revenue"]),
    ]

    results = check_lines(lines, profile(tmp_path, projects=projects))

    assert [r.status for r in results] == ["pass", "pass", "fail", "fail"]


def test_first_word_of_a_sentence_after_a_number_is_not_taken_for_a_name(tmp_path):
    result = check(tmp_path, "Cut billing errors by 40%. Then rebuilt the invoicing service", ["acme-billing"])

    assert result.status == "pass"


def test_numbers_written_as_words_match_digits_and_are_checked(tmp_path):
    lines = [Line("Led a team of 6 engineers in 2 time zones", ["acme-team"]), Line("Led a team of seven engineers", ["acme-team"])]

    results = check_lines(lines, profile(tmp_path))

    assert [r.status for r in results] == ["pass", "fail"]
    assert "seven" in results[1].reasons[0]


def test_every_line_in_a_document_is_checked_and_a_failure_says_where_it_is(tmp_path):
    document = {
        "headline": {"text": "Senior Engineer", "cites": ["acme"]},
        "sections": [
            {
                "heading": "Experience",
                "items": [
                    {
                        "title": {"text": "Tech Lead, Acme Corp", "cites": ["acme"]},
                        "bullets": [
                            {"text": "Led six engineers", "cites": ["acme-team"]},
                            {"text": "Led nine engineers", "cites": ["acme-team"]},
                        ],
                    }
                ],
            }
        ],
    }

    results = check_document(document, profile(tmp_path))

    assert len(results) == 4
    assert [(where, r.status) for where, r in results if r.status != "pass"] == [("sections[0].items[0].bullets[1]", "fail")]


def test_a_paragraph_item_is_checked_as_the_line_inside_it(tmp_path):
    document = {"sections": [{"heading": "Summary", "items": [{"text": {"text": "Tech Lead at Acme Corp", "cites": ["acme"]}}]}]}

    [(where, result)] = check_document(document, profile(tmp_path))

    assert (where, result.status) == ("sections[0].items[0].text", "pass")


def test_present_is_checked_even_right_after_a_date(tmp_path):
    past_role = """\
    - id: acme
      organization: Acme Corp
      start: 2021-03
      end: 2023-06
      titles: [Senior Engineer]
    """

    result = check(tmp_path, "Mar 2021 – Present", ["acme"], experience=past_role)

    assert result.reasons == ["`Present` is not in the cited entries (acme)."]


def test_anything_printed_that_is_not_a_cited_line_fails(tmp_path):
    document = {
        "sections": [
            {
                "heading": "Experience",
                "items": [
                    {"title": "CTO at Google", "bullets": ["Grew revenue 500%"]},
                    {"text": {"text": "Led 900 people", "cites": ["acme"], "claim": False}},
                    {"title": {"text": "Tech Lead", "cites": None}},
                    {"title": {"text": "Tech Lead", "cites": ["acme"], "bullets": [{"text": "Led 900 people", "cites": ["acme"]}]}},
                ],
            }
        ]
    }

    failed = [where for where, r in check_document(document, profile(tmp_path)) if r.status == "fail"]

    assert failed == [
        "sections[0].items[0].title",
        "sections[0].items[0].bullets[0]",
        "sections[0].items[1].text",
        "sections[0].items[2].title",
        "sections[0].items[3].title",
    ]


def test_a_name_right_after_a_colon_is_checked(tmp_path):
    result = check(tmp_path, "Languages: Haskell, Python", ["acme-billing"])

    assert result.reasons == ["`Haskell` is not in the cited entries (acme-billing)."]


def test_the_month_of_a_date_does_not_back_a_number(tmp_path):
    result = check(tmp_path, "Managed 3 engineers at Acme Corp", ["acme"])

    assert result.reasons == ["`3` is not in the cited entries (acme)."]


def test_multipliers_possessives_and_plurals_match_the_profile(tmp_path):
    projects = """\
    - id: shop
      name: Shop
      bullets:
        - id: shop-growth
          text: Grew Shopify revenue 3.5x by rebuilding the checkout API
    """
    lines = [
        Line("Grew revenue 3.5x", ["shop-growth"]),
        Line("Grew revenue 4.5x", ["shop-growth"]),
        Line("Rebuilt Shopify's checkout APIs", ["shop-growth"]),
    ]

    results = check_lines(lines, profile(tmp_path, projects=projects))

    assert [r.status for r in results] == ["pass", "fail", "pass"]
    assert results[1].reasons == ["`4.5x` is not in the cited entries (shop-growth)."]


def test_a_name_after_an_abbreviation_and_a_comma_is_checked(tmp_path):
    result = check(tmp_path, "Built tools at Acme Corp., Kafka included, e.g., Stripe", ["acme"])

    assert result.status == "fail"
    assert [r.split("`")[1] for r in result.reasons] == ["Kafka", "Stripe"]


def test_a_decimal_number_is_not_read_as_a_date(tmp_path):
    result = check(tmp_path, "Made builds 3.2021 times faster", ["acme"])

    assert result.status == "fail"
    assert any("3.2021" in reason for reason in result.reasons)


def test_a_heading_may_only_be_usual_cv_section_words(tmp_path):
    document = {
        "sections": [
            {"heading": "10 years at Acme", "items": []},
            {"heading": "Summary 2021", "items": []},
            {"heading": "Technical Skills", "items": []},
            {"heading": "Experience", "items": []},
        ]
    }

    failed = [(where, r.reasons) for where, r in check_document(document, profile(tmp_path)) if r.status == "fail"]

    why = "A heading can only name a usual CV section (like Experience or Technical Skills). Write anything else as a cited line."
    assert failed == [("sections[0].heading", [f"`10 years at Acme`: {why}"]), ("sections[1].heading", [f"`Summary 2021`: {why}"])]


def test_a_label_must_match_a_comment_line_in_the_profile(tmp_path):
    skills = "# AI & LLMs\n- {id: python, name: Python}  # Ranked #1 at Acme\n"
    item = lambda title: {"title": title, "text": {"text": "Python", "cites": ["python"]}}  # noqa: E731
    document = {"sections": [{"heading": "Skills", "items": [item("ai & llms"), item("Kubernetes"), item("Cloud"), item("1 at Acme")]}]}

    failed = [(where, r.status) for where, r in check_document(document, profile(tmp_path, skills=skills)) if r.status == "fail"]

    assert failed == [("sections[0].items[1].title", "fail"), ("sections[0].items[2].title", "fail"), ("sections[0].items[3].title", "fail")]


def test_a_skill_backs_a_line_about_a_role_only_if_the_line_cites_its_proof(tmp_path):
    skills = "- {id: jira, name: Jira, proof: []}\n- {id: python, name: Python, proof: [acme-billing]}\n"
    lines = [
        Line("Planned the billing rebuild in Jira", ["acme-billing", "jira"]),
        Line("Rebuilt billing in Python", ["acme-billing", "python"]),
        Line("Jira, Python", ["jira", "python"]),
    ]

    results = check_lines(lines, profile(tmp_path, skills=skills))

    assert [r.status for r in results] == ["fail", "pass", "pass"]
    assert results[0].reasons == [
        "`Jira` comes only from the skill `jira`, and no cited entry is in its proof. Cite an entry that shows it, or leave it out."
    ]


@pytest.mark.parametrize("separator", [",", ";", "|", "•", "·"])
def test_a_name_after_an_abbreviation_and_a_separator_is_checked(tmp_path, separator):
    result = check(tmp_path, f"Built tools at Acme Corp. {separator} Kafka", ["acme"])

    assert result.reasons == ["`Kafka` is not in the cited entries (acme)."]


def test_a_skills_proof_counts_for_a_role_and_the_roles_own_bullets(tmp_path):
    skills = "- {id: kafka, name: Kafka, proof: [acme]}\n- {id: postgres, name: PostgreSQL, proof: [acme-billing]}\n"
    lines = [Line("Cut errors with Kafka", ["acme-billing", "kafka"]), Line("Ran PostgreSQL at Acme Corp", ["acme", "postgres"])]

    assert [r.status for r in check_lines(lines, profile(tmp_path, skills=skills))] == ["pass", "pass"]


def test_a_range_names_its_first_month_without_the_dash(tmp_path):
    result = check(tmp_path, "Ran billing Jan–Feb 2019", ["acme-billing"])

    assert result.reasons == ["`Jan` is not in the cited entries (acme-billing).", "`Feb 2019` is not in the cited entries (acme-billing)."]


def test_a_skill_backs_a_role_line_that_cites_an_entry_in_its_proof(tmp_path):
    skills = "- {id: jira, name: Jira, proof: [acme-billing]}\n"

    [result] = check_lines([Line("Planned the billing rebuild in Jira", ["acme-billing", "jira"])], profile(tmp_path, skills=skills))

    assert (result.status, result.reasons) == ("pass", [])


def test_an_entrys_id_and_proof_are_not_facts_that_back_a_line(tmp_path):
    skills = """\
    - id: kubernetes-on-gcp
      name: Python
      proof: [acme-billing]
    """

    result = check(tmp_path, "Ran Kubernetes on GCP", ["kubernetes-on-gcp"], skills=skills)

    assert result.status == "fail"
    assert set(result.reasons) == {
        "`Kubernetes` is not in the cited entries (kubernetes-on-gcp).",
        "`GCP` is not in the cited entries (kubernetes-on-gcp).",
    }


def test_an_extra_source_backs_its_facts_and_doesnt_make_a_cited_skill_need_proof(tmp_path):
    skills = "- {id: jira, name: Jira, proof: []}\n"
    prefs = profile(tmp_path, skills=skills, preferences="locations: [Remote, Karachi]\n")
    extra_sources = {"preferences": prefs.preferences}

    [skill_and_wish, invented] = check_lines(
        [Line("Strong Jira, and you want Karachi.", ["jira", "preferences"]), Line("You want Lahore.", ["preferences"])], prefs, extra_sources
    )

    assert (skill_and_wish.status, skill_and_wish.reasons) == ("pass", [])
    assert invented.reasons == ["`Lahore` is not in the cited entries (preferences)."]


def test_a_document_may_cite_an_extra_source_given_as_text_and_it_backs_nothing_else(tmp_path):
    letter = {"paragraphs": [
        {"text": "I'd like to join Globex as a Backend Engineer.", "cites": ["job"]},
        {"text": "At Acme Corp I cut billing errors by 40%, and I'd bring that to Globex.", "cites": ["acme", "acme-billing", "job"]},
        {"text": "I have 10 years of Kubernetes.", "cites": ["job"]},
    ]}

    results = check_document(letter, profile(tmp_path), extra_sources={"job": "Globex\nBackend Engineer"})

    assert [r.status for _, r in results] == ["pass", "pass", "fail"]


def test_a_title_or_headline_is_checked_from_its_first_word(tmp_path):
    document = {
        "headline": {"text": "Principal Engineer", "cites": ["acme"]},
        "sections": [{"heading": "Experience", "items": [
            {"title": {"text": "Senior Engineer, Acme Corp", "cites": ["acme"]}},
            {"title": {"text": "Staff Engineer, Acme Corp", "cites": ["acme"]}},
        ]}],
    }

    results = dict(check_document(document, profile(tmp_path)))

    assert results["headline"].reasons == ["`Principal` is not in the cited entries (acme)."]
    assert results["sections[0].items[0].title"].status == "pass"
    assert results["sections[0].items[1].title"].reasons == ["`Staff` is not in the cited entries (acme)."]


def test_a_cover_letter_line_that_states_no_fact_needs_no_cites(tmp_path):
    letter = {"paragraphs": [
        {"text": "I'd welcome the chance to talk about how I could help.", "cites": []},
        {"text": "I'd welcome the chance to talk about Kubernetes.", "cites": []},
    ]}

    results = check_document(letter, profile(tmp_path), letter=True)

    assert [r.status for _, r in results] == ["unchecked", "fail"]
    assert check_document(letter, profile(tmp_path))[0][1].status == "fail"


def test_a_number_with_a_unit_is_one_fact(tmp_path):
    experience = """\
    - id: shop
      organization: Cartwheel
      start: 2022-04
      end: present
      titles: [Engineer]
      bullets:
        - id: shop-speed
          text: Cut page load from 4.1s to 1.6s and API latency to 200ms on a 2GB cache
    """
    files = {"experience": experience}

    assert check(tmp_path, "Cut page load from 4.1s to 1.6s and latency to 200ms on a 2GB cache", ["shop-speed"], **files).status == "pass"
    assert check(tmp_path, "Cut page load from 4.1 s to 1.6s", ["shop-speed"], **files).status == "pass"
    assert check(tmp_path, "Cut page load from 4.2s to 1.6s", ["shop-speed"], **files).reasons == [
        "`4.2s` is not in the cited entries (shop-speed)."
    ]


def test_a_claim_that_cites_nothing_names_the_facts_it_states(tmp_path):
    result = check(tmp_path, "Built tools with AI at Acme in 2021", [])

    assert result.reasons == [
        "cites no profile entries, so `AI`, `Acme` and `2021` cannot be checked. "
        "Cite the entries they come from, or leave them out."
    ]


def test_number_words_above_twenty_are_checked(tmp_path):
    experience = """\
    - id: ops
      organization: Quetzal
      start: 2022-03
      end: present
      titles: [Engineer]
      bullets:
        - id: ops-services
          text: On call for 40+ services
    """
    files = {"experience": experience}

    assert check(tmp_path, "On call for forty services", ["ops-services"], **files).status == "pass"
    for inflated in ["fifty", "hundreds of", "a dozen", "a thousand", "a million"]:
        result = check(tmp_path, f"On call for {inflated} services", ["ops-services"], **files)
        assert result.status == "fail", inflated


def test_a_unit_or_amount_written_out_in_full_matches_its_short_form(tmp_path):
    experience = """\
    - id: pay
      organization: Quetzal
      start: 2022-03
      end: present
      titles: [Engineer]
      bullets:
        - id: pay-wins
          text: Cut p99 latency from 1.4s to 250ms, saving $1.2M a year over 3h of nightly jobs
    """
    files = {"experience": experience}

    faithful = "Cut p99 latency from 1.4 seconds to 250 milliseconds, saving $1.2 million a year over 3 hours of nightly jobs"
    assert check(tmp_path, faithful, ["pay-wins"], **files).status == "pass"
    assert check(tmp_path, "Cut p99 latency from 1.4 seconds to 250ms, saving $1.5 million", ["pay-wins"], **files).reasons == [
        "`$1.5 million` is not in the cited entries (pay-wins)."
    ]


SKILL_LINE = {"text": "Python", "cites": ["python"]}


@pytest.mark.parametrize(("document", "place"), [
    ({"sections": [[SKILL_LINE]]}, "sections[0]"),
    ({"sections": {"heading": "Skills", "items": []}}, "sections"),
    ({"sections": [{"heading": "Skills", "items": SKILL_LINE}]}, "sections[0].items"),
    ({"sections": [{"items": [{"text": SKILL_LINE}]}]}, "sections[0].heading"),
    ({"sections": [{"heading": "Skills", "items": [{"bullets": SKILL_LINE}]}]}, "sections[0].items[0].bullets"),
    ({"sections": [{"heading": "Skills", "items": [{"bullets": [[SKILL_LINE]]}]}]}, "sections[0].items[0].bullets[0]"),
    ({"sections": [{"heading": "Skills", "items": [{"bulets": [SKILL_LINE]}]}]}, "sections[0].items[0].bulets"),
    ({"sections": [{"heading": "Skills", "items": [{"text": {"text": SKILL_LINE}}]}]}, "sections[0].items[0].text"),
    ({"headline": [SKILL_LINE], "sections": [{"heading": "Skills", "items": [{"text": SKILL_LINE}]}]}, "headline"),
    ({"paragraphs": SKILL_LINE}, "paragraphs"),
    ({"paragraphs": [[SKILL_LINE]]}, "paragraphs[0]"),
])
def test_a_document_laid_out_wrong_fails_where_the_layout_breaks(tmp_path, document, place):
    results = check_document(document, profile(tmp_path, skills="- {id: python, name: Python}\n"), letter="paragraphs" in document)

    assert [where for where, r in results if r.status == "fail"] == [place]


def test_a_skill_proven_by_one_role_does_not_back_a_line_about_another(tmp_path):
    files = {
        "experience": EXPERIENCE + "- {id: globex, organization: Globex, start: 2019-01, end: 2020-01, titles: [Engineer]}\n",
        "skills": "- {id: kafka, name: Kafka, proof: [acme]}\n",
    }

    assert check(tmp_path, "Ran Kafka at Acme", ["acme", "kafka"], **files).status == "pass"
    [reason] = check(tmp_path, "Ran Kafka at Globex", ["globex", "kafka"], **files).reasons
    assert reason.startswith("`Kafka` comes only from the skill `kafka`, and no cited entry is in its proof.")


def test_a_lowercase_name_with_a_digit_is_checked(tmp_path):
    assert check(tmp_path, "Automated workflows in n8n", ["acme-billing"]).reasons == [
        "`n8n` is not in the cited entries (acme-billing)."
    ]


def test_every_line_of_an_application_answer_is_checked_but_the_forms_question_is_not(tmp_path):
    document = {"answers": [
        {"question": "Have you used Snowflake, or led 50 people?", "answer": [
            {"text": "I led a team of six engineers.", "cites": ["acme-team"]},
            {"text": "I also rebuilt it in Snowflake.", "cites": ["acme-billing"]},
            {"text": "Yes, I have done that.", "cites": []},
        ]},
    ]}

    results = check_document(document, profile(tmp_path))

    assert [(where, r.status) for where, r in results] == [
        ("answers[0].answer[0]", "pass"), ("answers[0].answer[1]", "fail"), ("answers[0].answer[2]", "fail")]


@pytest.mark.parametrize("answers, place", [
    ({"question": "Why?"}, "answers"),
    (["Why?"], "answers[0]"),
    ([{"question": " ", "answer": [{"text": "Led a team.", "cites": ["acme-team"]}]}], "answers[0].question"),
    ([{"answer": [{"text": "Led a team.", "cites": ["acme-team"]}]}], "answers[0].question"),
    ([{"question": "Why?", "answer": []}], "answers[0].answer"),
    ([{"question": "Why?"}], "answers[0].answer"),
    ([{"question": "Why?", "answer": ["I led 50 people."]}], "answers[0].answer[0]"),
    ([{"question": "Why?", "answer": [{"text": "Led a team.", "cites": ["acme-team"]}], "note": "Led 50"}], "answers[0].note"),
])
def test_answers_laid_out_so_that_something_would_be_lost_or_unchecked_fail_at_that_place(tmp_path, answers, place):
    results = check_document({"answers": answers}, profile(tmp_path))

    assert place in [where for where, r in results if r.status == "fail"]


POSTING = "Globex runs the Atlas payments platform on Kubernetes for 300 banks."


@pytest.mark.parametrize("text, cites, reason", [
    ("The Atlas platform, serving 300 banks, is the kind of product I want to work on.", ["job-description"], None),
    ("Globex runs Atlas for 300 banks.", ["job", "job-description"], None),
    ("Globex runs Atlas for 900 banks.", ["job-description"], "`900` is not in the cited entries (job-description)."),
    ("I led a team of six engineers on Kubernetes.", ["acme-team", "job-description"],
     "cites `job-description` together with `acme-team`, so a fact from `job-description` could read as something you did. "
     "Split it into two lines."),
    ("I was a Staff Engineer at Acme Corp.", ["acme", "preferences"],
     "cites `preferences` together with `acme`, so a fact from `preferences` could read as something you did. "
     "Split it into two lines."),
    ("I led a team on Kubernetes.", ["acme-team"], "`Kubernetes` is not in the cited entries (acme-team)."),
])
def test_a_line_about_the_job_may_cite_its_description_but_never_together_with_the_profile(tmp_path, text, cites, reason):
    sources = {"job": "Globex\nBackend Engineer", "job-description": POSTING, "preferences": "Staff"}

    [result] = check_lines([Line(text, cites)], profile(tmp_path), sources, apart=("job-description", "preferences"))

    assert result.reasons == ([reason] if reason else [])


def test_a_document_that_may_not_cite_the_job_description_says_where_it_can_be_cited(tmp_path):
    [result] = check_lines([Line("Globex runs Atlas.", ["job-description"])], profile(tmp_path))

    assert result.reasons[0] == "cites `job-description`, but only an application answer may cite `job-description`."


def test_an_answer_line_can_not_mix_the_job_description_with_the_preferences(tmp_path):
    [result] = check_lines([Line("Globex runs Atlas in Lisbon.", ["job-description", "preferences"])], profile(tmp_path),
                           {"job-description": "Globex runs Atlas.", "preferences": "Lisbon"}, apart=("job-description", "preferences"))

    assert result.status == "fail" and "together with `preferences`" in result.reasons[0]


def test_a_valid_line_where_application_answers_would_not_print_it_fails(tmp_path):
    line = {"text": "Led a team.", "cites": ["acme-team"]}
    document = {"answers": [{"question": "Why?", "answer": [line], "note": line}], "summary": line}

    assert {where for where, r in check_document(document, profile(tmp_path)) if r.status == "fail"} == {"answers[0].note", "summary"}


NEVER_USE = "never_use: [Co-Founder, Initech]\n"
FOUNDER = EXPERIENCE.replace("[Senior Engineer, Tech Lead]", "[Co-Founder, Tech Lead]")


def test_a_line_using_a_word_from_never_use_fails_even_when_its_cited_entry_holds_it(tmp_path):
    document = {"sections": [{"heading": "Experience", "items": [
        {"title": {"text": "co-founder, Acme Corp", "cites": ["acme"]}},
        {"title": {"text": "Tech Lead, Acme Corp", "cites": ["acme"]}},
    ]}]}

    failed = [(where, r.reasons) for where, r in check_document(document, profile(tmp_path, experience=FOUNDER, preferences=NEVER_USE))
              if r.status == "fail"]

    assert failed == [("sections[0].items[0].title", [
        "uses `co-founder`, which your preferences say a document must never use (`never_use`). Reword it, or remove "
        "`Co-Founder` from `never_use` in preferences.yaml."])]


@pytest.mark.parametrize("text, used", [
    ("Initech's billing service", "Initech's"),
    ("Two CO FOUNDERS", "CO FOUNDERS"),
    ("Co–Founder", "Co–Founder"),
    ("a Cofounder", "Cofounder"),
    ("two cofounders", "cofounders"),
    ("I co-founded it", "co-founded"),
    ("Co founding it", "Co founding"),
    ("Ｃｏ-Ｆｏｕｎｄｅｒ", "Co-Founder"),
])
def test_a_never_use_word_is_found_in_any_case_spacing_dash_plural_or_possessive(tmp_path, text, used):
    document = {"paragraphs": [{"text": text, "cites": []}]}

    [(_, result)] = check_document(document, profile(tmp_path, preferences=NEVER_USE), letter=True)

    assert result.status == "fail" and result.reasons[-1].startswith(f"uses `{used}`")


def test_a_never_use_phrase_written_in_fullwidth_letters_still_rules_out_the_plain_word(tmp_path):
    document = {"paragraphs": [{"text": "I was a Co-Founder", "cites": []}]}

    [(_, result)] = check_document(document, profile(tmp_path, preferences='never_use: ["Ｃｏ－Ｆｏｕｎｄｅｒ"]\n'), letter=True)

    assert result.status == "fail" and result.reasons[-1].startswith("uses `Co-Founder`")


@pytest.mark.parametrize("text", ["Initechnology", "Founder", "Initeched", "cofoundry"])
def test_a_never_use_word_inside_another_word_or_only_part_of_a_phrase_passes(tmp_path, text):
    document = {"paragraphs": [{"text": "I'd welcome the chance to talk about " + text.lower(), "cites": []}]}

    [(_, result)] = check_document(document, profile(tmp_path, preferences=NEVER_USE), letter=True)

    assert result.status == "unchecked"


def test_a_heading_or_label_using_a_never_use_word_fails(tmp_path):
    skills = "# Initech tools\n- {id: python, name: Python}\n"
    document = {"sections": [{"heading": "Experience", "items": [{"title": "Initech tools", "text": {"text": "Python", "cites": ["python"]}}]}]}

    failed = [where for where, r in check_document(document, profile(tmp_path, skills=skills, preferences=NEVER_USE)) if r.status == "fail"]

    assert failed == ["sections[0].items[0].title"]


def test_an_application_answer_using_a_never_use_word_fails(tmp_path):
    document = {"answers": [{"question": "Why Initech?", "answer": [{"text": "Led a team at Initech", "cites": ["job"]}]}]}

    [(where, result)] = check_document(document, profile(tmp_path, preferences=NEVER_USE), {"job": "Initech\nEngineer"})

    assert where == "answers[0].answer[0]" and result.reasons == [
        "uses `Initech`, which your preferences say a document must never use (`never_use`). Reword it, or remove "
        "`Initech` from `never_use` in preferences.yaml."]


def test_a_profile_entry_holding_a_never_use_word_is_still_valid(tmp_path):
    assert profile(tmp_path, experience=FOUNDER, preferences=NEVER_USE).get("acme").titles[0] == "Co-Founder"
