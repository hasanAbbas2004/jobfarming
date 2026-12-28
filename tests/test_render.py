import re

import pytest

from jobfarming.documents.render import render_answers, render_cover_letter, render_cv, render_fit_report, render_prep
from jobfarming.profile import Contact, Link

CONTACT = Contact(
    name="Maya Lin",
    email="maya@example.com",
    phone="+1 555 0100",
    links=[Link(label="GitHub", url="https://github.com/mayalin")],
)

DOCUMENT = {
    "headline": {"text": "Senior Engineer", "cites": ["acme"]},
    "sections": [
        {
            "heading": "Experience",
            "items": [
                {
                    "title": {"text": "Tech Lead, Acme Corp", "cites": ["acme"]},
                    "dates": {"text": "Mar 2021 – Present", "cites": ["acme"]},
                    "meta": {"text": "Berlin, Germany", "cites": ["acme"]},
                    "bullets": [{"text": "Cut billing errors by 40%", "cites": ["acme-billing"]}],
                }
            ],
        },
        {"heading": "Summary", "items": [{"text": {"text": "Engineer who ships.", "cites": ["summary"]}}]},
    ],
}


def test_cv_html_has_the_contact_details_headings_and_every_line(tmp_path):
    html = render_cv(DOCUMENT, CONTACT)

    for expected in [
        "Maya Lin",
        "maya@example.com",
        "+1 555 0100",
        'href="https://github.com/mayalin"',
        "Senior Engineer",
        "<h2>Experience</h2>",
        "<h2>Summary</h2>",
        "Tech Lead, Acme Corp",
        "Mar 2021 – Present",
        "Berlin, Germany",
        "<li>Cut billing errors by 40%</li>",
        "Engineer who ships.",
    ]:
        assert expected in html
    assert html.index("<h2>Experience</h2>") < html.index("<h2>Summary</h2>")


def test_special_characters_are_escaped_and_unsafe_links_are_not_linked():
    contact = Contact(name="Maya <Lin>", links=[Link(label="Site", url="javascript:alert(1)")])
    document = {"sections": [{"heading": "R&D", "items": [{"bullets": [{"text": "Built <script>alert(1)</script> & more", "cites": ["x"]}]}]}]}

    html = render_cv(document, contact)

    assert "Maya &lt;Lin&gt;" in html
    assert "<h2>R&amp;D</h2>" in html
    assert "Built &lt;script&gt;alert(1)&lt;/script&gt; &amp; more" in html
    assert "<script>" not in html
    assert 'href="javascript:' not in html


def test_an_item_with_only_a_label_and_text_is_one_line():
    document = {"sections": [{"heading": "Skills", "items": [{"title": "Voice AI", "text": {"text": "Vapi, Twilio", "cites": ["vapi", "twilio"]}}]}]}

    html = render_cv(document, CONTACT)

    assert "<p><strong>Voice AI:</strong> Vapi, Twilio</p>" in html


def test_a_title_and_its_dates_stay_apart_when_the_page_is_read_as_plain_text():
    plain = re.sub(r"<[^>]+>", "", render_cv(DOCUMENT, CONTACT))

    assert "Tech Lead, Acme Corp Mar 2021 – Present" in plain


def test_a_link_written_without_https_is_still_clickable():
    contact = Contact(name="Maya Lin", links=[Link(label="LinkedIn", url="linkedin.com/in/maya"), Link(label="X", url="not a link")])

    html = render_cv({"sections": []}, contact)

    assert '<a href="https://linkedin.com/in/maya">linkedin.com/in/maya</a>' in html
    assert 'href="https://not' not in html


def test_a_fit_report_shows_the_verdict_each_requirement_and_the_deal_breakers():
    report = {
        "requirements": [
            {"requirement": "5+ years of Python", "evidence": {"text": "Rebuilt billing in Python", "cites": ["acme-billing"]}},
            {"requirement": "Kubernetes <in> production", "gap": True},
        ],
        "deal_breakers": [{"preference": "locations", "job_says": "On-site in Berlin"}],
        "verdict": "Skip",
        "reason": {"text": "Globex is on-site in Berlin & you want remote.", "cites": []},
    }

    html = render_fit_report(report, company="Globex", role="Backend Engineer")

    for expected in [
        "Globex",
        "Backend Engineer",
        "Skip",
        "Globex is on-site in Berlin &amp; you want remote.",
        "5+ years of Python",
        "Rebuilt billing in Python",
        "acme-billing",
        "Kubernetes &lt;in&gt; production",
        "Gap",
        "Location",
        "On-site in Berlin",
    ]:
        assert expected in html
    assert "<in>" not in html


def test_a_fit_report_escapes_everything_it_shows_and_marks_its_verdict_and_evidence():
    report = {
        "requirements": [{"requirement": "Python", "evidence": {"text": "Built <b>it</b>", "cites": ["<x>"]}}],
        "deal_breakers": [{"preference": "locations", "job_says": "On-site <script>"}],
        "verdict": "Skip",
        "reason": {"text": "On-site only.", "cites": []},
    }
    html = render_fit_report(report, company="A&B <Co>", role="Dev", reasons={"locations": "You said <i>remote</i>."})

    for expected in ["A&amp;B &lt;Co&gt;", "Built &lt;b&gt;it&lt;/b&gt;", "(&lt;x&gt;)", "On-site &lt;script&gt;", "verdict-skip", "Evidence",
                     "You said &lt;i&gt;remote&lt;/i&gt;."]:
        assert expected in html
    assert "<script>" not in html and "<Co>" not in html and "<i>" not in html

    no_hits = render_fit_report({**report, "deal_breakers": [], "verdict": "Go"}, company="Acme", role="Dev")
    assert "breaks none of your preferences" in no_hits
    assert "verdict-go" in no_hits


@pytest.mark.parametrize("preference, label", [
    ("blocked_locations", "Blocked location"), ("blocked_location_phrases", "Location phrase"),
    ("blocked_title_words", "Blocked title word"), ("max_posting_age_days", "Posting age"),
])
def test_a_fit_report_names_the_search_filters_plainly(preference, label):
    report = {"requirements": [], "deal_breakers": [{"preference": preference, "job_says": "x"}], "verdict": "Skip",
              "reason": {"text": "No.", "cites": []}}

    assert f"<strong>{label}</strong>" in render_fit_report(report, company="Acme", role="Dev")


def test_a_fit_report_counts_the_evidence_names_preferences_plainly_and_says_when_nothing_breaks_them():
    report = {
        "requirements": [
            {"requirement": "Python", "evidence": {"text": "Python", "cites": ["python"]}},
            {"requirement": "Kubernetes", "gap": True},
            {"requirement": "Go (nice to have)", "gap": True},
        ],
        "deal_breakers": [{"preference": "min_salary", "job_says": "$2,000/month"}],
        "verdict": "Skip",
        "reason": {"text": "The pay is too low.", "cites": []},
    }

    html = render_fit_report(report, company="Acme", role="Dev")
    clean = render_fit_report({**report, "deal_breakers": [], "verdict": "Maybe"}, company="Acme", role="Dev")

    assert "Evidence for 1 of 3 requirements" in html
    assert "Minimum pay" in html and "min_salary" not in html
    assert "The job breaks none of your preferences." in clean


def test_a_cover_letter_is_addressed_to_the_job_and_signed_with_the_users_name():
    letter = {"paragraphs": [
        {"text": "I'd like to join Globex as a Backend Engineer.", "cites": ["job"]},
        {"text": "I cut billing errors by 40% <fast>.", "cites": ["acme-billing"]},
    ]}

    html = render_cover_letter(letter, CONTACT, company="Globex", role="Backend Engineer")

    paragraphs = re.findall(r"<p>(.*?)</p>", html)
    assert paragraphs == [
        "Dear Globex hiring team,",
        "I&#x27;d like to join Globex as a Backend Engineer.",
        "I cut billing errors by 40% &lt;fast&gt;.",
        f"Sincerely,<br>{CONTACT.name}",
    ]
    assert "Backend Engineer at Globex" in html
    assert CONTACT.email in html


def test_a_fit_report_links_to_its_posting_but_only_to_a_web_address():
    report = {"requirements": [], "deal_breakers": [], "verdict": "Go", "reason": {"text": "Fine.", "cites": []}}

    linked = render_fit_report(report, company="Acme", role="Dev", url='https://jobs.lever.co/acme/1?a=1&b="2"')
    unsafe = render_fit_report(report, company="Acme", role="Dev", url="javascript:alert(1)")
    none = render_fit_report(report, company="Acme", role="Dev")

    assert '<a href="https://jobs.lever.co/acme/1?a=1&amp;b=&quot;2&quot;">' in linked
    assert "<a " not in unsafe and "javascript" not in unsafe and "<a " not in none
    assert '<a href="HTTP://jobs.example.com/1">' in render_fit_report(report, company="Acme", role="Dev", url="HTTP://jobs.example.com/1")
    assert '<a href="https://jobs.lever.co/acme/1">' in render_fit_report(report, company="Acme", role="Dev", url="jobs.lever.co/acme/1")


def test_application_answers_are_plain_text_each_under_its_question_word_for_word():
    document = {"answers": [
        {"question": "Why this company?", "answer": [
            {"text": "Globex builds payments & billing <tools>.", "cites": ["job-description"]},
            {"text": "I cut billing errors by 40%.", "cites": ["acme-billing"]},
        ]},
        {"question": "Describe a time you led a team.\n(Max 200 words)", "answer": [{"text": "I led six engineers.", "cites": ["acme-team"]}]},
    ]}

    assert render_answers(document) == (
        "Why this company?\n"
        "\n"
        "Globex builds payments & billing <tools>.\n"
        "\n"
        "I cut billing errors by 40%.\n"
        "\n"
        "----------------------------------------\n"
        "\n"
        "Describe a time you led a team.\n"
        "(Max 200 words)\n"
        "\n"
        "I led six engineers.\n")


PREP = {
    "guidelines": ["Say the number <first>."],
    "prepare": ["Read the customer stories."],
    "revise": [{"evidence": {"text": "Raised renewals by 40% & more", "cites": ["acme-renewals"]}, "expect": "How you chose accounts."}],
    "learn": [{"gap": "Outbound prospecting", "advice": "Practise an opening."}],
    "questions": [{"question": "How do you open a cold call?", "good_answer": ["A reason that is about them."]},
                  {"question": "How do you keep an account?", "good_answer": ["The real reason first."],
                   "evidence": [{"text": "I raised renewals.", "cites": ["acme-renewals"]}]}],
}


def test_a_prep_document_shows_every_section_in_order_and_marks_what_comes_from_the_profile():
    html = render_prep(PREP, company="A&B <Co>", role="Account Executive")

    in_order = [
        "Account Executive at A&amp;B &lt;Co&gt;", "general advice", "Guidelines", "Say the number &lt;first&gt;.", "Prepare beforehand",
        "Read the customer stories.", "Revise from your profile", "Raised renewals by 40% &amp; more", "(acme-renewals)", "How you chose accounts.",
        "Learn", "Outbound prospecting", "Practise an opening.", "Likely questions", "How do you open a cold call?", "A reason that is about them.",
        "How do you keep an account?", "The real reason first.", "I raised renewals.",
    ]
    body = html[html.index("<main>"):]
    places = [body.index(text) for text in in_order]
    assert places == sorted(places)
    assert "<Co>" not in html and "<first>" not in html
    assert body.count('<span class="mark met">From your profile</span>') == 2


def test_a_prep_document_says_what_the_check_covers_and_asks_the_user_to_read_the_lines_about_them():
    page = " ".join(render_prep(PREP, company="Acme", role="Dev").split())

    assert "only their numbers, dates and names were checked" in page
    assert "Read those lines yourself" in page


def test_a_prep_document_with_no_gaps_says_there_is_nothing_to_learn():
    assert "The fit report has no gaps." in render_prep({**PREP, "learn": []}, company="Acme", role="Dev")


def test_a_prep_document_escapes_every_text():
    text = "<b>x</b>"  # a gap's wording is copied from the job posting, which anyone may have written
    line = {"text": text, "cites": [text]}
    document = {"guidelines": [text], "prepare": [text], "revise": [{"evidence": line, "expect": text}],
                "learn": [{"gap": text, "advice": text}], "questions": [{"question": text, "good_answer": [text], "evidence": [line]}]}

    assert "<b>" not in render_prep(document, company=text, role=text)


def classic_role(title, dates, place, cite, bullet):
    def line(text):
        return {"text": text, "cites": [cite]}

    return {"title": line(title), "dates": line(dates), "meta": line(place), "bullets": [line(bullet)]}


def classic_text(*roles, employers):
    page = render_cv({"sections": [{"heading": "Experience", "items": list(roles)}]}, CONTACT, template="classic", employers=employers)
    return [" ".join(row.split()) for row in re.sub(r"<[^>]+>", "", page.split("<h2>Experience</h2>")[1]).splitlines() if row.strip()]


def test_the_classic_cv_gives_an_employer_and_its_place_a_row_and_lists_roles_there_in_a_row_under_it():
    rows = classic_text(
        classic_role("Tech Lead, Acme, Inc", "2021 – Present", "Berlin", "acme-lead", "Led."),
        classic_role("Engineer, Acme, Inc", "2019 – 2021", "Berlin", "acme-engineer", "Built."),
        classic_role("Intern, Globex", "2018", "Paris", "globex", "Learned."),
        employers={"acme-lead": "Acme, Inc", "acme-engineer": "Acme, Inc", "globex": "Globex"},
    )

    assert rows == [
        "Acme, Inc Berlin",
        "Tech Lead 2021 – Present", "Led.",
        "Engineer 2019 – 2021", "Built.",
        "Globex Paris",
        "Intern 2018", "Learned.",
    ]


def test_a_classic_item_whose_title_does_not_name_its_employer_is_printed_whole():
    project = {"title": {"text": "Trail, Acme edition", "cites": ["trail"]}, "dates": {"text": "2022", "cites": ["trail"]}}

    assert classic_text(classic_role("Tech Lead", "2021", "Berlin", "acme", "Led."), project, employers={"acme": "Acme"}) == [
        "Tech Lead 2021", "Berlin", "Led.", "Trail, Acme edition 2022"]


def test_the_classic_header_puts_the_location_on_its_own_line_above_the_ways_to_reach_the_user():
    contact = CONTACT.model_copy(update={"location": "Berlin, Germany"})

    header = re.sub(r"<[^>]+>", "", render_cv({"sections": []}, contact, template="classic").split("</h1>")[1])

    assert [row for row in header.splitlines() if row.strip()] == [
        "Berlin, Germany", "+1 555 0100 · maya@example.com · github.com/mayalin"]


def test_a_cover_letter_takes_the_same_template_as_the_cv():
    contact = CONTACT.model_copy(update={"location": "Berlin, Germany"})
    letter = {"paragraphs": [{"text": "I write Python.", "cites": ["python"]}]}

    page = render_cover_letter(letter, contact, company="Globex", role="Engineer", template="classic")

    def header_and_style(html):
        return html.split("</h1>")[1].split("</div>")[0].split(), html.split("<style>")[1].split("</style>")[0]

    assert header_and_style(page) == header_and_style(render_cv({"sections": []}, contact, template="classic"))


def test_a_second_role_at_an_employer_that_gives_no_place_stays_under_its_row():
    second = classic_role("Engineer, Acme", "2019 – 2021", "", "acme-2", "Built.")
    del second["meta"]

    rows = classic_text(classic_role("Lead, Acme", "2021", "Berlin", "acme-1", "Led."), second, employers={"acme-1": "Acme", "acme-2": "Acme"})

    assert rows == ["Acme Berlin", "Lead 2021", "Led.", "Engineer 2019 – 2021", "Built."]


@pytest.mark.parametrize("title", ["Engineer, Acme, Inc", "Engineer at Acme, Inc", "Engineer – Acme, Inc", "Engineer | ACME,  Inc"])
def test_the_classic_cv_finds_the_employer_however_the_title_joins_it(title):
    assert classic_text(classic_role(title, "2021", "Berlin", "acme", "Built."), employers={"acme": "Acme, Inc"}) == [
        "Acme, Inc Berlin", "Engineer 2021", "Built."]
