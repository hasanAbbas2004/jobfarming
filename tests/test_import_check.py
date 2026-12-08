import textwrap

from jobfarming.profile import load_profile
from jobfarming.trace import Unsupported, check_source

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
