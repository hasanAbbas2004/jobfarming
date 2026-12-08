import textwrap

import pytest

from jobfarming.profile import ProfileInvalid, add_entry, load_profile, validate

EXPERIENCE = """\
- id: saynt
  organization: Saynt AI
  location: Karachi, Pakistan (remote)
  start: 2024-03
  end: present
  titles: [Co-Founder, Product Manager, AI Engineer]
  bullets:
    - id: saynt-signup
      text: Cut onboarding time 40% by redesigning signup
"""

SKILLS = """\
- id: python
  name: Python
  proof: [saynt-signup]
"""

STORIES = """\
- id: signup-redesign
  kind: story
  role: saynt
  title: Redesigning signup
  situation: New users dropped off during a long signup.
  action: Cut the form to three fields and moved the rest after first use.
  result: Onboarding time fell 40%.
"""


def write_profile(root, **files):
    folder = root / "data" / "profile"
    folder.mkdir(parents=True, exist_ok=True)
    for name, text in files.items():
        (folder / f"{name}.yaml").write_text(textwrap.dedent(text), encoding="utf-8")
    return folder


def valid_profile(root):
    return write_profile(root, experience=EXPERIENCE, skills=SKILLS, stories=STORIES)


def test_valid_profile_loads_and_any_entry_is_found_by_id(tmp_path):
    valid_profile(tmp_path)

    profile = load_profile(tmp_path)

    assert profile.get("saynt").organization == "Saynt AI"
    assert profile.get("saynt-signup").text == "Cut onboarding time 40% by redesigning signup"
    assert profile.get("signup-redesign").role == "saynt"


def test_valid_profile_has_no_problems(tmp_path):
    valid_profile(tmp_path)

    assert validate(tmp_path) == []


def test_yaml_syntax_error_names_the_file(tmp_path):
    valid_profile(tmp_path)
    write_profile(tmp_path, skills="- id: python\n  name: [Python\n")

    problems = validate(tmp_path)

    assert [p.file for p in problems] == ["skills.yaml"]
    assert "YAML" in problems[0].message


def test_missing_required_field_names_file_entry_and_field(tmp_path):
    valid_profile(tmp_path)
    write_profile(tmp_path, experience=EXPERIENCE.replace("  organization: Saynt AI\n", ""))

    problems = validate(tmp_path)

    assert [(p.file, p.entry) for p in problems] == [("experience.yaml", "saynt")]
    assert "organization" in problems[0].message


def test_duplicate_id_is_reported_with_both_places(tmp_path):
    valid_profile(tmp_path)
    write_profile(tmp_path, skills=SKILLS + "- id: saynt-signup\n  name: Product design\n")

    problems = validate(tmp_path)

    assert [(p.file, p.entry) for p in problems] == [("skills.yaml", "saynt-signup")]
    assert "experience.yaml" in problems[0].message


def test_proof_and_role_pointing_to_unknown_ids_are_reported(tmp_path):
    valid_profile(tmp_path)
    write_profile(
        tmp_path,
        skills=SKILLS.replace("[saynt-signup]", "[saynt-signup, no-such-bullet]"),
        stories=STORIES.replace("role: saynt", "role: no-such-role"),
    )

    problems = validate(tmp_path)

    assert sorted((p.file, p.entry) for p in problems) == [
        ("skills.yaml", "python"),
        ("stories.yaml", "signup-redesign"),
    ]
    assert any("no-such-bullet" in p.message for p in problems)
    assert any("no-such-role" in p.message for p in problems)


def test_bad_dates_are_reported_in_plain_words(tmp_path):
    valid_profile(tmp_path)
    write_profile(tmp_path, experience=EXPERIENCE.replace("start: 2024-03", "start: March 2024").replace("end: present", "end: 2025"))

    problems = validate(tmp_path)

    assert len(problems) == 2
    for p in problems:
        assert (p.file, p.entry) == ("experience.yaml", "saynt")
        assert "YYYY-MM" in p.message


def test_added_entry_is_saved_and_existing_entries_and_comments_survive(tmp_path):
    valid_profile(tmp_path)
    folder = write_profile(tmp_path, skills="# Skills I want recruiters to see\n" + SKILLS)

    add_entry(tmp_path, "skills", {"id": "sql", "name": "SQL", "proof": ["saynt-signup"]})

    profile = load_profile(tmp_path)
    assert profile.get("sql").name == "SQL"
    assert profile.get("python").name == "Python"
    assert "# Skills I want recruiters to see" in (folder / "skills.yaml").read_text(encoding="utf-8")


def test_entry_can_be_added_to_a_section_with_no_file_yet(tmp_path):
    valid_profile(tmp_path)

    add_entry(tmp_path, "languages", {"id": "english", "name": "English", "level": "Fluent"})

    assert load_profile(tmp_path).get("english").level == "Fluent"


def test_entry_that_would_break_the_profile_is_refused_and_nothing_changes(tmp_path):
    folder = valid_profile(tmp_path)
    before = (folder / "skills.yaml").read_text(encoding="utf-8")

    with pytest.raises(ProfileInvalid) as err:
        add_entry(tmp_path, "skills", {"id": "python", "name": "Python again"})

    assert [(p.file, p.entry) for p in err.value.problems] == [("skills.yaml", "python")]
    assert (folder / "skills.yaml").read_text(encoding="utf-8") == before


def test_file_not_saved_as_utf8_is_reported_with_a_fix(tmp_path):
    folder = valid_profile(tmp_path)
    (folder / "languages.yaml").write_bytes("- id: french\n  name: Fran\xe7ais\n  level: Fluent\n".encode("latin-1"))

    problems = validate(tmp_path)

    assert [p.file for p in problems] == ["languages.yaml"]
    assert "UTF-8" in problems[0].message


def test_unreadable_file_does_not_cause_false_errors_elsewhere(tmp_path):
    valid_profile(tmp_path)
    write_profile(tmp_path, experience=EXPERIENCE + "  titles: [unclosed\n")

    problems = validate(tmp_path)

    assert [p.file for p in problems] == ["experience.yaml"]


def test_adding_to_a_file_with_only_comments_keeps_them(tmp_path):
    folder = valid_profile(tmp_path)
    (folder / "languages.yaml").write_text("# Languages, best first\n", encoding="utf-8")

    add_entry(tmp_path, "languages", {"id": "english", "name": "English", "level": "Fluent"})

    assert (folder / "languages.yaml").read_text(encoding="utf-8").startswith("# Languages, best first\n")
    assert load_profile(tmp_path).get("english").level == "Fluent"


def test_adding_an_entry_leaves_existing_text_exactly_as_written(tmp_path):
    long_bullet = "Led the migration of 14 services to a shared event bus, cutting incident volume by a third"
    folder = write_profile(tmp_path, experience=EXPERIENCE.replace("Cut onboarding time 40% by redesigning signup", long_bullet))
    before = (folder / "experience.yaml").read_text(encoding="utf-8")

    add_entry(
        tmp_path,
        "experience",
        {"id": "acme", "organization": "Acme", "start": "2020-01", "end": "2023-12", "titles": ["Analyst"]},
    )

    after = (folder / "experience.yaml").read_text(encoding="utf-8")
    assert after.startswith(before)
    assert load_profile(tmp_path).get("acme").organization == "Acme"


def test_adding_to_a_broken_file_is_refused_and_names_it(tmp_path):
    folder = valid_profile(tmp_path)
    broken = "- id: python\n  name: [Python\n"
    (folder / "skills.yaml").write_text(broken, encoding="utf-8")

    with pytest.raises(ProfileInvalid) as err:
        add_entry(tmp_path, "skills", {"id": "sql", "name": "SQL"})

    assert [p.file for p in err.value.problems] == ["skills.yaml"]
    assert (folder / "skills.yaml").read_text(encoding="utf-8") == broken


def test_another_copy_of_an_existing_duplicate_is_still_refused(tmp_path):
    folder = valid_profile(tmp_path)
    duplicate = "- id: python\n  name: Python again\n"
    write_profile(tmp_path, skills=SKILLS + duplicate)

    with pytest.raises(ProfileInvalid):
        add_entry(tmp_path, "skills", {"id": "python", "name": "Python a third time"})

    assert (folder / "skills.yaml").read_text(encoding="utf-8").count("id: python") == 2


def test_contact_written_as_a_list_gets_a_message_about_the_shape(tmp_path):
    valid_profile(tmp_path)
    write_profile(tmp_path, contact="- name: Maya Lin\n")

    problems = validate(tmp_path)

    assert [p.file for p in problems] == ["contact.yaml"]
    assert "not a list" in problems[0].message
