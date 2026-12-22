import textwrap

import pytest

from jobfarming.documents.trace import Unsupported, check_source
from jobfarming.profile import load_profile

CV = """\
MAYA LIN
maya@example.com | +1 555 0100
EXPERIENCE
Senior Engineer — Acme Corp | Berlin, Germany        Mar 2021 – Present
- Cut billing errors by 40% by rebuilding the invoicing service in Python
- Led a team of six engineers
"""

CONTACT = """\
name: Maya Lin
email: maya@example.com
phone: "+1 555 0100"
"""

EXPERIENCE = """\
- id: acme
  organization: Acme Corp
  location: Berlin, Germany
  start: 2021-03
  end: present
  titles: [Senior Engineer]
  bullets:
    - id: acme-billing
      text: Cut billing errors by 40% by rebuilding the invoicing service in Python
    - id: acme-team
      text: Led a team of six engineers
"""


def profile(tmp_path, **changes):
    folder = tmp_path / "data" / "profile"
    folder.mkdir(parents=True, exist_ok=True)
    for name, text in {"contact": CONTACT, "experience": EXPERIENCE, **changes}.items():
        (folder / f"{name}.yaml").write_text(textwrap.dedent(text), encoding="utf-8")
    return load_profile(tmp_path)


def test_a_profile_copied_from_the_cv_has_nothing_unsupported(tmp_path):
    assert check_source(profile(tmp_path), CV) == []


def test_a_number_not_in_the_cv_is_reported_against_its_bullet(tmp_path):
    changed = EXPERIENCE.replace("by 40%", "by 45%")

    assert check_source(profile(tmp_path, experience=changed), CV) == [Unsupported("experience.yaml", "acme-billing", "45%")]


def test_a_wrong_name_or_date_in_a_role_is_reported(tmp_path):
    changed = EXPERIENCE.replace("organization: Acme Corp", "organization: Apex Corp").replace("start: 2021-03", "start: 2021-01")

    assert check_source(profile(tmp_path, experience=changed), CV) == [
        Unsupported("experience.yaml", "acme", "Apex"),
        Unsupported("experience.yaml", "acme", "2021-01"),
    ]


def test_contact_details_are_checked_but_preferences_are_not(tmp_path):
    contact = CONTACT.replace("+1 555 0100", "+1 555 0199")
    preferences = "target_roles: [Staff Engineer]\nlocations: [Remote]\n"

    assert check_source(profile(tmp_path, contact=contact, preferences=preferences), CV) == [
        Unsupported("contact.yaml", None, "0199")
    ]


def test_a_link_label_is_not_a_fact_but_its_address_is(tmp_path):
    contact = CONTACT + "links:\n  - {label: GitHub, url: https://github.com/mayalin}\n"

    assert check_source(profile(tmp_path, contact=contact), CV) == [Unsupported("contact.yaml", None, "github.com/mayalin")]


def test_dates_written_with_a_slash_or_dot_in_the_cv_match(tmp_path):
    cv = CV.replace("Mar 2021", "03/2021")

    assert check_source(profile(tmp_path), cv) == []


def test_names_stuck_to_punctuation_in_the_cv_are_found(tmp_path):
    cv = CV.replace("Acme Corp | Berlin, Germany", "Acme Corp|Berlin,Germany")

    assert check_source(profile(tmp_path), cv) == []


def test_an_address_must_match_whole_but_case_and_www_do_not_matter(tmp_path):
    cv = CV + "github.com/mayalin\n"
    contact = CONTACT.replace("maya@example.com", "ya@example.com") + (
        "links:\n  - {label: GitHub, url: HTTPS://WWW.GitHub.com/mayalin}\n  - {label: Old, url: https://github.com/maya}\n"
    )

    assert check_source(profile(tmp_path, contact=contact), cv) == [
        Unsupported("contact.yaml", None, "ya@example.com"),
        Unsupported("contact.yaml", None, "github.com/maya"),
    ]


def test_every_word_of_a_short_field_is_checked_even_in_lowercase(tmp_path):
    skills = "- {id: terraform, name: terraform}\n- {id: python, name: python}\n"

    assert check_source(profile(tmp_path, skills=skills), CV) == [Unsupported("skills.yaml", "terraform", "terraform")]


def test_an_address_printed_with_a_scheme_www_or_trailing_slash_matches(tmp_path):
    cv = CV + "https://github.com/mayalin | www.linkedin.com/in/maya/ | GitLab.com/MayaLin\n"
    contact = CONTACT + (
        "links:\n"
        "  - {label: GitHub, url: github.com/mayalin/}\n"
        "  - {label: LinkedIn, url: https://linkedin.com/in/maya}\n"
        "  - {label: GitLab, url: https://gitlab.com/mayalin}\n"
    )

    assert check_source(profile(tmp_path, contact=contact), cv) == []


@pytest.mark.parametrize("written", ["March, 2021", "3/2021", "Mar. 2021", "03-2021", "2021/03", "03.2021", "Mar–Jun 2021", "Mar - Jun 2021"])
def test_a_start_date_matches_however_the_cv_writes_it(tmp_path, written):
    cv = CV.replace("Mar 2021 – Present", written)
    experience = EXPERIENCE.replace("end: present", "end: 2021-06") if "Jun" in written else EXPERIENCE

    assert check_source(profile(tmp_path, experience=experience), cv) == []


def test_stories_are_not_checked_because_the_user_writes_them(tmp_path):
    stories = """\
    - id: billing-story
      kind: story
      role: acme
      title: The Stripe migration
      situation: Invoices failed for 300 customers
      action: Moved billing to Stripe in 2022
      result: Zero failed invoices since
    """

    assert check_source(profile(tmp_path, stories=stories), CV) == []


def test_summary_prose_is_checked_for_facts_not_for_every_word(tmp_path):
    summary = "- {id: about, text: Backend engineer who cut billing errors by 45%}\n"

    assert check_source(profile(tmp_path, summary=summary), CV) == [Unsupported("summary.yaml", "about", "45%")]


def test_a_skills_proof_references_are_not_facts(tmp_path):
    experience = EXPERIENCE.replace("id: acme-billing", "id: invoice-rewrite")
    skills = "- {id: python, name: Python, proof: [invoice-rewrite]}\n"

    assert check_source(profile(tmp_path, experience=experience, skills=skills), CV) == []


def test_an_end_of_present_needs_no_present_in_the_cv(tmp_path):
    assert check_source(profile(tmp_path), CV.replace("Present", "Current")) == []


def test_names_split_by_bullets_or_semicolons_in_the_cv_are_found(tmp_path):
    cv = CV.replace("Acme Corp | Berlin, Germany", "Acme Corp•Berlin;Germany·")

    assert check_source(profile(tmp_path), cv) == []


def test_a_missing_word_is_reported_once_per_entry(tmp_path):
    experience = EXPERIENCE.replace("titles: [Senior Engineer]", "titles: [Lead Engineer, Lead Developer]")

    assert check_source(profile(tmp_path, experience=experience), CV) == [
        Unsupported("experience.yaml", "acme", "Lead"),
        Unsupported("experience.yaml", "acme", "Developer"),
    ]


def test_a_month_range_across_new_year_puts_the_first_month_in_the_year_before(tmp_path):
    cv = CV.replace("Mar 2021 – Present", "Nov–Feb 2021")
    experience = EXPERIENCE.replace("start: 2021-03", "start: 2020-11").replace("end: present", "end: 2021-02")
    wrong = EXPERIENCE.replace("start: 2021-03", "start: 2021-11")

    assert check_source(profile(tmp_path, experience=experience), cv) == []
    assert check_source(profile(tmp_path, experience=wrong), cv) == [Unsupported("experience.yaml", "acme", "2021-11")]


def test_an_address_inside_a_longer_domain_is_not_a_match(tmp_path):
    cv = CV.replace("maya@example.com", "maya@example.com.au")

    assert check_source(profile(tmp_path), cv) == [Unsupported("contact.yaml", None, "maya@example.com")]


def test_an_email_written_as_a_mailto_link_in_the_cv_matches(tmp_path):
    assert check_source(profile(tmp_path), CV.replace("maya@example.com", "mailto:maya@example.com")) == []


def test_a_flagged_address_is_shown_as_the_profile_writes_it(tmp_path):
    contact = CONTACT + "links:\n  - {label: GitHub, url: https://www.GitHub.com/MayaLin/}\n"

    assert check_source(profile(tmp_path, contact=contact), CV) == [Unsupported("contact.yaml", None, "www.GitHub.com/MayaLin")]
