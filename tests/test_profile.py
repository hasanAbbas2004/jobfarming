import textwrap
from datetime import date

import pytest

from jobfarming.profile import ProfileInvalid, add_bullet, add_entry, add_never_use, add_writing_rule, load_profile, validate

EXPERIENCE = """\
- id: wonka
  organization: Wonka Labs
  location: Karachi, Pakistan (remote)
  start: 2024-03
  end: present
  titles: [Co-Founder, Product Manager, AI Engineer]
  bullets:
    - id: wonka-signup
      text: Cut onboarding time 40% by redesigning signup
"""

SKILLS = """\
- id: python
  name: Python
  proof: [wonka-signup]
"""

STORIES = """\
- id: signup-redesign
  kind: story
  role: wonka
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

    assert profile.get("wonka").organization == "Wonka Labs"
    assert profile.get("wonka-signup").text == "Cut onboarding time 40% by redesigning signup"
    assert profile.get("signup-redesign").role == "wonka"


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
    write_profile(tmp_path, experience=EXPERIENCE.replace("  organization: Wonka Labs\n", ""))

    problems = validate(tmp_path)

    assert [(p.file, p.entry) for p in problems] == [("experience.yaml", "wonka")]
    assert "organization" in problems[0].message


def test_duplicate_id_is_reported_with_both_places(tmp_path):
    valid_profile(tmp_path)
    write_profile(tmp_path, skills=SKILLS + "- id: wonka-signup\n  name: Product design\n")

    problems = validate(tmp_path)

    assert [(p.file, p.entry) for p in problems] == [("skills.yaml", "wonka-signup")]
    assert "experience.yaml" in problems[0].message


def test_proof_and_role_pointing_to_unknown_ids_are_reported(tmp_path):
    valid_profile(tmp_path)
    write_profile(
        tmp_path,
        skills=SKILLS.replace("[wonka-signup]", "[wonka-signup, no-such-bullet]"),
        stories=STORIES.replace("role: wonka", "role: no-such-role"),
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
    write_profile(tmp_path, experience=EXPERIENCE.replace("start: 2024-03", "start: March 2024").replace("end: present", "end: 2025/06"))

    problems = validate(tmp_path)

    assert len(problems) == 2
    for p in problems:
        assert (p.file, p.entry) == ("experience.yaml", "wonka")
        assert "YYYY-MM" in p.message


def test_added_entry_is_saved_and_existing_entries_and_comments_survive(tmp_path):
    valid_profile(tmp_path)
    folder = write_profile(tmp_path, skills="# Skills I want recruiters to see\n" + SKILLS)

    add_entry(tmp_path, "skills", {"id": "sql", "name": "SQL", "proof": ["wonka-signup"]})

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


def test_end_date_before_start_date_is_reported(tmp_path):
    valid_profile(tmp_path)
    write_profile(tmp_path, experience=EXPERIENCE.replace("end: present", "end: 2023-11"))

    problems = validate(tmp_path)

    assert [(p.file, p.entry) for p in problems] == [("experience.yaml", "wonka")]
    assert "2023-11" in problems[0].message and "2024-03" in problems[0].message


def test_start_date_in_the_future_is_reported(tmp_path):
    valid_profile(tmp_path)
    write_profile(tmp_path, experience=EXPERIENCE.replace("start: 2024-03", "start: 2027-01"))

    problems = validate(tmp_path, today=date(2026, 12, 8))

    assert [(p.file, p.entry) for p in problems] == [("experience.yaml", "wonka")]
    assert "future" in problems[0].message


def test_dates_can_be_just_a_year_when_the_month_is_unknown(tmp_path):
    valid_profile(tmp_path)
    write_profile(
        tmp_path,
        education="""\
        - id: riverside
          institution: Riverside University
          degree: BSc Computer Science
          start: 2022
          end: 2026
        """,
    )

    assert validate(tmp_path) == []


def test_a_year_is_not_before_a_month_in_that_same_year(tmp_path):
    valid_profile(tmp_path)
    write_profile(tmp_path, experience=EXPERIENCE.replace("start: 2024-03", "start: 2026-05").replace("end: present", "end: 2026"))

    assert validate(tmp_path, today=date(2026, 12, 8)) == []


def test_role_can_have_a_url(tmp_path):
    valid_profile(tmp_path)
    write_profile(
        tmp_path,
        experience=EXPERIENCE.replace("  location:", "  url: https://wonka.example\n  location:"),
    )

    assert load_profile(tmp_path).get("wonka").url == "https://wonka.example"


def test_education_can_have_a_location(tmp_path):
    valid_profile(tmp_path)
    write_profile(
        tmp_path,
        education="""\
        - id: riverside
          institution: Riverside University
          location: Leeds, Yorkshire, UK
          degree: BSc Computer Science
        """,
    )

    assert load_profile(tmp_path).get("riverside").location == "Leeds, Yorkshire, UK"


def test_upcoming_education_can_start_in_the_future(tmp_path):
    valid_profile(tmp_path)
    write_profile(
        tmp_path,
        education="""\
        - id: msc
          institution: Riverside University
          degree: MSc Computer Science
          start: 2027-09
        """,
    )

    assert validate(tmp_path, today=date(2026, 12, 8)) == []


def test_a_number_that_is_not_written_as_a_plain_year_is_not_a_date(tmp_path):
    valid_profile(tmp_path)
    write_profile(tmp_path, experience=EXPERIENCE.replace("start: 2024-03", "start: 0x7E8"))

    problems = validate(tmp_path)

    assert [(p.file, p.entry) for p in problems] == [("experience.yaml", "wonka")]
    assert "YYYY" in problems[0].message


def test_an_added_entry_matches_a_file_written_one_entry_per_line(tmp_path):
    valid_profile(tmp_path)
    folder = write_profile(tmp_path, skills="- {id: python, name: Python, proof: [wonka-signup]}\n")

    add_entry(tmp_path, "skills", {"id": "sql", "name": "SQL", "proof": ["wonka-signup"]})

    assert (folder / "skills.yaml").read_text(encoding="utf-8") == (
        "- {id: python, name: Python, proof: [wonka-signup]}\n- {id: sql, name: SQL, proof: [wonka-signup]}\n"
    )


def test_a_yaml_indentation_error_says_where_and_how_to_fix_it(tmp_path):
    write_profile(tmp_path, skills="- id: python\n  name: Python\n - id: go\n  name: Go\n")

    [problem] = validate(tmp_path)

    assert "line 3" in problem.message
    assert "indentation" in problem.message


def test_a_tab_in_a_yaml_file_is_named_as_the_problem(tmp_path):
    write_profile(tmp_path, skills="- id: python\n\tname: Python\n")

    [problem] = validate(tmp_path)

    assert "line 2" in problem.message
    assert "tab" in problem.message and "spaces" in problem.message


def test_a_certification_needs_no_issuer(tmp_path):
    write_profile(tmp_path, certifications="""\
        - id: scrum
          name: Professional Scrum Master I
        """)

    assert validate(tmp_path) == []
    assert load_profile(tmp_path).get("scrum").issuer is None


def test_search_filters_in_preferences_load_and_a_wrong_one_is_reported(tmp_path):
    valid_profile(tmp_path)
    write_profile(tmp_path, preferences="""\
        target_roles: [Product Manager]
        title_keywords: [product, program]
        max_years_required: 3
        blocked_companies:
          - {name: Initech, reason: Interviewed in 2025; the process was a mess}
        remote_regions: [Worldwide, EMEA]
        """)

    preferences = load_profile(tmp_path).preferences
    assert (preferences.title_keywords, preferences.max_years_required, preferences.remote_regions) == (["product", "program"], 3, ["Worldwide", "EMEA"])
    assert (preferences.blocked_companies[0].name, preferences.blocked_companies[0].reason) == ("Initech", "Interviewed in 2025; the process was a mess")

    write_profile(tmp_path, preferences="max_years_required: -1\nblocked_companies: [Initech]\n")
    problems = validate(tmp_path)
    assert [p.file for p in problems] == ["preferences.yaml", "preferences.yaml"]
    assert "write each blocked company with its reason, like `- {name: Initech, reason: why you won't apply}`." in problems[1].message


def test_where_a_job_can_be_done_from_posting_age_and_blocked_title_words_load(tmp_path):
    valid_profile(tmp_path)
    write_profile(tmp_path, preferences="""\
        remote_regions: [Worldwide, Pakistan]
        blocked_locations: [United States, San Francisco]
        blocked_location_phrases: [US only, must be based in the US]
        blocked_title_words: [Senior, "word: Lead"]
        max_posting_age_days: 45
        """)

    preferences = load_profile(tmp_path).preferences
    assert (preferences.blocked_locations, preferences.blocked_location_phrases) == (
        ["United States", "San Francisco"], ["US only", "must be based in the US"])
    assert (preferences.blocked_title_words, preferences.max_posting_age_days) == (["Senior", "word: Lead"], 45)


WRITING_RULE = "write each rule as one line of text of up to 500 characters, like `- Keep the summary to two or three sentences`."
NEVER_USE = "write each word or phrase as one line of up to 100 characters, like `- Co-Founder`."
YEARS = "write a whole number of years from 0 to 50, like `max_years_required: 3`."
AGE = "write a whole number of days from 1 to 3650, like `max_posting_age_days: 45`."
TITLE_WORD = "write each as a word or words from a job title, like `- Senior`, or `- \"word: Lead\"` to match the whole word only."


@pytest.mark.parametrize("preferences, message", [
    ("max_years_required: -1\n", YEARS),
    ("max_years_required: 51\n", YEARS),
    ("max_years_required: 2+\n", YEARS),
    ("max_years_required: three\n", YEARS),
    ("max_years_required: 2.5\n", YEARS),
    ("title_keywords: manager\n", "write a list, like `title_keywords: [first, second]`."),
    ("remote_regions: EMEA\n", "write a list, like `remote_regions: [first, second]`."),
    ("blocked_companies:\n  - {name: Initech}\n", "write each blocked company with its reason, like `- {name: Initech, reason: why you won't apply}`."),
    ("blocked_companies:\n  - {name: '', reason: x}\n", "write each blocked company with its reason, like `- {name: Initech, reason: why you won't apply}`."),
    ("max_posting_age_days: 0\n", AGE),
    ("max_posting_age_days: 3651\n", AGE),
    ("max_posting_age_days: 6 weeks\n", AGE),
    ("blocked_locations: United States\n", "write a list, like `blocked_locations: [first, second]`."),
    ("blocked_locations: ['  ']\n", "write each place as text, like `- United States`."),
    ("blocked_location_phrases: ['']\n", "write each phrase as text, like `- US only`."),
    ("blocked_title_words: [' ']\n", TITLE_WORD),
    ("blocked_title_words: ['word:']\n", TITLE_WORD),
    ("blocked_title_words:\n  - {word: Lead}\n", TITLE_WORD),
    ("writing_rules: Keep it short\n", "write a list, like `writing_rules: [first, second]`."),
    ("writing_rules:\n  - {short: yes}\n", WRITING_RULE),
    ("writing_rules:\n  - ''\n", WRITING_RULE),
    ("never_use: Initech\n", "write a list, like `never_use: [first, second]`."),
    ("never_use:\n  - ''\n", NEVER_USE),
    ("never_use:\n  - '--'\n", NEVER_USE),
    ("never_use:\n  - {Initech: client}\n", NEVER_USE),
    ("never_use:\n  - " + "x" * 101 + "\n", NEVER_USE),
])
def test_a_wrong_search_filter_says_how_to_write_it(tmp_path, preferences, message):
    valid_profile(tmp_path)
    write_profile(tmp_path, preferences=preferences)

    problems = validate(tmp_path)

    assert [p.file for p in problems] == ["preferences.yaml"]
    assert problems[0].message.endswith(message)


NEW_BULLET = {"id": "wonka-cost", "text": "Cut hosting cost 30%: moved to one region"}


def test_a_bullet_is_added_after_the_last_one_of_its_role_and_nothing_else_changes(tmp_path):
    later = "\n# An older role\n- id: acme\n  organization: Acme\n  start: 2020\n  end: 2023  # a guess\n  titles: [Analyst]\n"
    folder = write_profile(tmp_path, experience=EXPERIENCE + later)

    add_bullet(tmp_path, "wonka", NEW_BULLET)

    assert (folder / "experience.yaml").read_text(encoding="utf-8") == (
        EXPERIENCE + "    - id: wonka-cost\n      text: 'Cut hosting cost 30%: moved to one region'\n" + later)
    assert [b.id for b in load_profile(tmp_path).get("wonka").bullets] == ["wonka-signup", "wonka-cost"]


HEAD = "organization: Wonka Labs\n  start: 2024-03\n  end: present\n  titles: [Founder]\n"
OLD = "{id: wonka-signup, text: Cut signup}"


@pytest.mark.parametrize("entry, had", [
    (f"- id: wonka\n  {HEAD}", 0),
    (f"- id: wonka\n  {HEAD}".rstrip("\n"), 0),  # no line break at the end of the file
    (f"- id: wonka\n  bullets: []  # none yet\n  {HEAD}", 0),
    (f"- id: wonka\n  {HEAD}  url:\n\n# the end\n", 0),
    (f"- id: wonka\n  {HEAD}  bullets:\n  - {OLD}  # kept\n", 1),
    (f"- id: wonka\n  {HEAD}  bullets: [{OLD}]\n", 1),
    (f"- id: wonka\n  bullets:\n    - id: wonka-signup\n      text: |\n        Cut signup\n        a lot\n\n  {HEAD}", 1),
    (f"- id: wonka\n  bullets:\n    - id: wonka-signup\n      text: Cut signup\n        a lot   # why\n    # more to come\n  {HEAD}", 1),
    ("- {id: wonka, organization: Wonka Labs, start: 2024-03, end: present, titles: [Founder]}\n", 0),
    ("- {id: wonka, organization: Wonka Labs, start: 2024-03, end: present, titles: [Founder], bullets: []}\n", 0),
    (f"- {{id: wonka, organization: Wonka Labs, start: 2024-03, end: present, titles: [Founder], bullets: [{OLD}]}}\n", 1),
])
@pytest.mark.parametrize("newline", ["\n", "\r\n"])
def test_a_bullet_can_be_added_however_the_role_is_written(tmp_path, entry, had, newline):
    folder = write_profile(tmp_path)
    path = folder / "experience.yaml"
    path.write_bytes(("# My roles\n" + entry).replace("\n", newline).encode("utf-8"))
    comments = path.read_text(encoding="utf-8").count("#")

    add_bullet(tmp_path, "wonka", NEW_BULLET)

    bullets = load_profile(tmp_path).get("wonka").bullets
    assert len(bullets) == had + 1 and bullets[-1].model_dump() == NEW_BULLET
    after = path.read_bytes().decode("utf-8")
    assert after.count("#") == comments
    assert after.count("\n") == after.count(newline)  # one kind of line break throughout


def test_a_bullet_that_would_break_the_profile_is_refused_and_nothing_changes(tmp_path):
    folder = valid_profile(tmp_path)

    with pytest.raises(ProfileInvalid) as err:
        add_bullet(tmp_path, "wonka", {"id": "python", "text": "Used Python"})

    assert "already used" in err.value.problems[0].message
    assert (folder / "experience.yaml").read_text(encoding="utf-8") == EXPERIENCE


def test_a_bullet_for_an_entry_that_cannot_hold_one_names_those_that_can(tmp_path):
    valid_profile(tmp_path)

    for entry_id in ("nobody", "python", "wonka-signup"):
        with pytest.raises(ValueError, match="wonka"):
            add_bullet(tmp_path, entry_id, NEW_BULLET)


@pytest.mark.parametrize("experience, entry", [
    ("- id: wonka\n  titles: [Founder\n", None),  # the file can't be read
    (EXPERIENCE.split("  bullets:")[0] + "  bullets:\n", "wonka"),  # the role itself has a problem
])
def test_a_bullet_is_not_added_to_a_broken_role_and_the_problem_is_named(tmp_path, experience, entry):
    folder = write_profile(tmp_path, experience=experience)

    with pytest.raises(ProfileInvalid) as err:
        add_bullet(tmp_path, "wonka", NEW_BULLET)

    assert [(p.file, p.entry) for p in err.value.problems] == [("experience.yaml", entry)]
    assert (folder / "experience.yaml").read_text(encoding="utf-8") == experience


def test_a_bullet_for_a_role_whose_other_bullet_is_broken_names_that_bullet(tmp_path):
    write_profile(tmp_path, experience=EXPERIENCE.replace("text: Cut", "txt: Cut"))

    with pytest.raises(ProfileInvalid) as err:
        add_bullet(tmp_path, "wonka", NEW_BULLET)

    assert {p.entry for p in err.value.problems} == {"wonka-signup"}


@pytest.mark.parametrize("stray", ["-\n", "- oops\n", "- [a, b]\n"])
def test_a_bullet_can_be_added_beside_a_stray_line(tmp_path, stray):
    folder = write_profile(tmp_path, experience=stray + EXPERIENCE)

    add_bullet(tmp_path, "wonka", NEW_BULLET)

    assert (folder / "experience.yaml").read_text(encoding="utf-8").startswith(stray + EXPERIENCE)


@pytest.mark.parametrize("skills, after", [
    ("  - id: py\n    name: Py\n", "  - id: py\n    name: Py\n  - id: sql\n    name: SQL\n"),
    ("# Mine\n[{id: py, name: Py}]  # so far\n", "# Mine\n[{id: py, name: Py}, {id: sql, name: SQL}]  # so far\n"),
    ("# My skills\n[]  # none yet\n# the end\n", "# My skills\n- id: sql\n  name: SQL\n  # none yet\n# the end\n"),
    ("[]", "- id: sql\n  name: SQL\n"),
])
def test_an_entry_can_be_added_however_the_list_is_written_and_comments_stay(tmp_path, skills, after):
    folder = write_profile(tmp_path)
    (folder / "skills.yaml").write_text(skills, encoding="utf-8")

    add_entry(tmp_path, "skills", {"id": "sql", "name": "SQL"})

    assert (folder / "skills.yaml").read_text(encoding="utf-8") == after


def test_an_entry_that_cannot_be_added_to_a_valid_file_says_to_add_it_by_hand(tmp_path):
    folder = write_profile(tmp_path)
    (folder / "skills.yaml").write_text("- {id: py, name: Py}\n...\n", encoding="utf-8")  # the YAML document ends there

    with pytest.raises(ProfileInvalid) as err:
        add_entry(tmp_path, "skills", {"id": "sql", "name": "SQL"})

    assert "by hand" in err.value.problems[0].message


@pytest.mark.parametrize("add", [
    lambda root: add_bullet(root, "wonka", {"id": "wonka-x"}),
    lambda root: add_entry(root, "experience", {"id": "acme"}),
])
def test_a_refused_entry_is_never_written_even_for_a_moment(tmp_path, monkeypatch, add):
    valid_profile(tmp_path)
    # Another program can lock the file between two writes, so a bad entry must not need a second one to be taken out.
    monkeypatch.setattr("jobfarming.basics.os.replace", lambda *_: pytest.fail("the file was replaced"))

    with pytest.raises(ProfileInvalid):
        add(tmp_path)


def test_text_with_a_colon_is_told_to_use_quotes(tmp_path):
    write_profile(tmp_path, experience=EXPERIENCE.replace("text: Cut", "text: Signup: cut"))

    problem, = validate(tmp_path)

    assert "needs quotes around it" in problem.message


def test_a_salary_written_short_says_to_write_it_in_digits(tmp_path):
    write_profile(tmp_path, preferences="min_salary: {amount: 50k, currency: GBP, period: year}\n")

    assert [p.message for p in validate(tmp_path)] == ["`min_salary.amount`: write the whole amount in digits, like `amount: 50000`."]


def profile_file(root, section, text):
    path = write_profile(root) / f"{section}.yaml"
    path.write_bytes(text.encode("utf-8"))
    return path


def test_an_entry_added_to_a_windows_file_keeps_its_line_breaks(tmp_path):
    path = profile_file(tmp_path, "skills", "- id: py\r\n  name: Py\r\n")

    add_entry(tmp_path, "skills", {"id": "sql", "name": "SQL"})

    assert path.read_bytes() == b"- id: py\r\n  name: Py\r\n- id: sql\r\n  name: SQL\r\n"


@pytest.mark.parametrize("before, after", [
    ("- id: py\n  name: Py", "- id: py\n  name: Py\n- id: sql\n  name: SQL\n"),  # no final line break
    ("- {id: py, name: Py}\n- id: go\n  name: Go\n", "- {id: py, name: Py}\n- id: go\n  name: Go\n- id: sql\n  name: SQL\n"),
])
def test_an_entry_goes_on_lines_of_its_own(tmp_path, before, after):
    path = profile_file(tmp_path, "skills", before)

    add_entry(tmp_path, "skills", {"id": "sql", "name": "SQL"})

    assert path.read_bytes().decode() == after


def test_the_first_entry_makes_the_profile_folder(tmp_path):
    add_entry(tmp_path, "skills", {"id": "sql", "name": "SQL"})

    assert load_profile(tmp_path).get("sql").name == "SQL"


def test_a_bullet_that_would_change_the_text_of_another_is_refused(tmp_path):
    # Without a final line break, anything put after the block text adds one to it.
    text = f"- id: wonka\n  {HEAD}  bullets:\n    - id: wonka-signup\n      text: |\n        Cut signup"
    path = profile_file(tmp_path, "experience", text)

    with pytest.raises(ProfileInvalid) as err:
        add_bullet(tmp_path, "wonka", NEW_BULLET)

    assert err.value.problems[0].entry == "wonka" and "by hand" in err.value.problems[0].message
    assert path.read_bytes().decode() == text


@pytest.mark.parametrize("section, entry_id, entry", [
    ("projects", "blog", "- id: blog\n  name: Blog\n"),
    ("education", "uni", "- id: uni\n  institution: Uni\n  degree: BSc\n"),
])
def test_a_bullet_is_added_to_a_project_or_education_entry(tmp_path, section, entry_id, entry):
    path = profile_file(tmp_path, section, entry)

    assert add_bullet(tmp_path, entry_id, NEW_BULLET) == section
    assert path.read_bytes().decode() == entry + "  bullets:\n    - id: wonka-cost\n      text: 'Cut hosting cost 30%: moved to one region'\n"


def test_a_bullet_after_one_line_bullets_is_one_line_too(tmp_path):
    path = profile_file(tmp_path, "experience", f"- id: wonka\n  {HEAD}  bullets:\n    - {OLD}\n")

    add_bullet(tmp_path, "wonka", {"id": "wonka-cost", "text": "Cut cost 30%"})

    assert path.read_bytes().decode().endswith(f"    - {OLD}\n    - {{id: wonka-cost, text: Cut cost 30%}}\n")


def test_a_bullet_after_an_empty_last_field_goes_before_the_comments_that_follow(tmp_path):
    path = profile_file(tmp_path, "experience", f"- id: wonka\n  {HEAD}  url:\n\n# the end\n")

    add_bullet(tmp_path, "wonka", NEW_BULLET)

    assert path.read_bytes().decode() == (f"- id: wonka\n  {HEAD}  url:\n  bullets:\n    - id: wonka-cost\n"
                                          "      text: 'Cut hosting cost 30%: moved to one region'\n\n# the end\n")


def test_a_bullet_is_added_in_a_list_that_is_indented(tmp_path):
    profile_file(tmp_path, "experience", textwrap.indent(f"- id: wonka\n  {HEAD}", "  "))

    add_bullet(tmp_path, "wonka", NEW_BULLET)

    assert load_profile(tmp_path).get("wonka").bullets[0].id == "wonka-cost"


def test_a_refused_bullet_names_only_the_files_that_could_hold_its_entry(tmp_path):
    write_profile(tmp_path, experience="- id: wonka\n  titles: [Founder\n", skills="- {id: [\n")

    with pytest.raises(ProfileInvalid) as err:
        add_bullet(tmp_path, "wonka", NEW_BULLET)

    assert {p.file for p in err.value.problems} == {"experience.yaml"}


def test_writing_rules_in_preferences_load_as_written(tmp_path):
    valid_profile(tmp_path)
    write_profile(tmp_path, preferences="""\
        writing_rules:
          - Keep the summary to two or three sentences
          - "Never call me a founder: I was the technical lead"
        """)

    assert load_profile(tmp_path).preferences.writing_rules == [
        "Keep the summary to two or three sentences", "Never call me a founder: I was the technical lead"]


PREFERENCES = """\
# What I want from a job
target_roles: [Product Manager]
writing_rules:
  - Keep the summary short   # career-ops had this too
# Search filters
title_keywords: [product]
"""


@pytest.mark.parametrize("before, after", [
    (PREFERENCES, PREFERENCES.replace("too\n", 'too\n  - "Cover letters: three short paragraphs"\n')),
    ("target_roles: [Product Manager]  # first\n",
     'target_roles: [Product Manager]  # first\nwriting_rules:\n  - "Cover letters: three short paragraphs"\n'),
    ("writing_rules: [Keep it short]\n", 'writing_rules: [Keep it short, "Cover letters: three short paragraphs"]\n'),
    ("writing_rules: []\n", 'writing_rules: ["Cover letters: three short paragraphs"]\n'),
    (PREFERENCES.replace("\n", "\r\n"),
     PREFERENCES.replace("too\n", 'too\n  - "Cover letters: three short paragraphs"\n').replace("\n", "\r\n")),
])
def test_a_writing_rule_is_added_after_the_others_and_every_other_character_is_kept(tmp_path, before, after):
    valid_profile(tmp_path)
    path = write_profile(tmp_path) / "preferences.yaml"
    path.write_bytes(before.encode("utf-8"))

    add_writing_rule(tmp_path, "Cover letters: three short paragraphs")

    assert path.read_bytes().decode("utf-8") == after


def test_a_writing_rule_makes_the_preferences_file_when_there_is_none(tmp_path):
    valid_profile(tmp_path)

    add_writing_rule(tmp_path, "Never use the word passionate")

    assert load_profile(tmp_path).preferences.writing_rules == ["Never use the word passionate"]


@pytest.mark.parametrize("rule", ["", "   ", "two\nlines"])
def test_an_empty_or_multi_line_writing_rule_is_refused_and_nothing_is_written(tmp_path, rule):
    valid_profile(tmp_path)
    path = write_profile(tmp_path, preferences=PREFERENCES) / "preferences.yaml"

    with pytest.raises(ValueError, match="one line of text"):
        add_writing_rule(tmp_path, rule)

    assert path.read_text(encoding="utf-8") == PREFERENCES


@pytest.mark.parametrize("text, says", [
    ("writing_rules:\n", "write a list, like `writing_rules: [first, second]`."),
    ("writing_rules:\n  a: b\n", "write a list, like `writing_rules: [first, second]`."),
    ("writing_rules: {a: b}\n", "write a list, like `writing_rules: [first, second]`."),
    ("max_years_required: 3\nmax_years_required: 4\n", "max_years_required"),
    ("max_years_required: 1\r\nwriting_rules:\n  - a\r\n", "can't be added to automatically"),  # mixed line endings
])
def test_a_writing_rule_isnt_added_to_preferences_with_a_problem_or_written_in_a_way_it_cant_extend(tmp_path, text, says):
    valid_profile(tmp_path)
    path = write_profile(tmp_path) / "preferences.yaml"
    path.write_bytes(text.encode("utf-8"))

    with pytest.raises(ProfileInvalid) as e:
        add_writing_rule(tmp_path, "Keep it short")

    assert says in e.value.problems[0].message
    assert path.read_bytes() == text.encode("utf-8")


def test_a_writing_rule_isnt_added_to_preferences_not_saved_as_utf8(tmp_path):
    valid_profile(tmp_path)
    path = write_profile(tmp_path) / "preferences.yaml"
    path.write_bytes("work_authorization: Citoyen fran\u00e7ais\n".encode("cp1252"))

    with pytest.raises(ProfileInvalid) as e:
        add_writing_rule(tmp_path, "Keep it short")

    assert "UTF-8" in e.value.problems[0].message


@pytest.mark.parametrize("rule", ["a\x85b", "a\u2028b", "a\u2029b"])
def test_a_writing_rule_with_a_line_break_yaml_reads_is_refused(tmp_path, rule):
    valid_profile(tmp_path)

    with pytest.raises(ValueError, match="one line of text"):
        add_writing_rule(tmp_path, rule)


def test_a_writing_rule_longer_than_the_profile_check_allows_is_refused_and_nothing_is_written(tmp_path):
    valid_profile(tmp_path)
    path = write_profile(tmp_path, preferences=PREFERENCES) / "preferences.yaml"

    with pytest.raises(ProfileInvalid) as e:
        add_writing_rule(tmp_path, "x" * 501)

    assert e.value.problems[0].message.endswith(WRITING_RULE)
    assert path.read_text(encoding="utf-8") == PREFERENCES


def test_a_never_use_phrase_is_added_after_the_others_and_every_other_character_is_kept(tmp_path):
    valid_profile(tmp_path)
    path = write_profile(tmp_path) / "preferences.yaml"
    path.write_bytes(PREFERENCES.replace("\n", "\r\n").encode("utf-8"))

    add_never_use(tmp_path, "Co-Founder")

    assert path.read_bytes().decode("utf-8") == (PREFERENCES + 'never_use:\n  - "Co-Founder"\n').replace("\n", "\r\n")
    assert load_profile(tmp_path).preferences.never_use == ["Co-Founder"]


@pytest.mark.parametrize("phrase", ["", "  ", "two\nlines"])
def test_an_empty_or_multi_line_never_use_phrase_is_refused_and_nothing_is_written(tmp_path, phrase):
    valid_profile(tmp_path)
    path = write_profile(tmp_path, preferences=PREFERENCES) / "preferences.yaml"

    with pytest.raises(ValueError, match="one word or phrase on one line"):
        add_never_use(tmp_path, phrase)

    assert path.read_text(encoding="utf-8") == PREFERENCES


@pytest.mark.parametrize("add, rule", [(add_writing_rule, "Keep the summary short"), (add_writing_rule, "keep the SUMMARY short  "),
                                       (add_never_use, "co-founder")])
def test_a_rule_or_word_already_in_preferences_is_refused_and_nothing_is_written(tmp_path, add, rule):
    valid_profile(tmp_path)
    text = PREFERENCES + "never_use: [Co-Founder]\n"
    path = write_profile(tmp_path, preferences=text) / "preferences.yaml"

    with pytest.raises(ValueError, match="is already in preferences.yaml"):
        add(tmp_path, rule)

    assert path.read_text(encoding="utf-8") == text


@pytest.mark.parametrize("phrase", ["co founder", "Cofounder", "CO-FOUNDERS", "co-founded", "Ｃｏ－Ｆｏｕｎｄｅｒ"])
def test_a_never_use_phrase_an_existing_one_already_matches_is_refused_naming_it(tmp_path, phrase):
    valid_profile(tmp_path)
    text = PREFERENCES + "never_use: [Initech, Co-Founder]\n"
    path = write_profile(tmp_path, preferences=text) / "preferences.yaml"

    with pytest.raises(ValueError, match=r"^`Co-Founder` is already in preferences.yaml, under `never_use`, and it already matches `"):
        add_never_use(tmp_path, phrase)

    assert path.read_text(encoding="utf-8") == text


def test_a_never_use_phrase_is_saved_without_the_spaces_around_it(tmp_path):
    valid_profile(tmp_path)
    path = write_profile(tmp_path, preferences=PREFERENCES) / "preferences.yaml"

    assert add_never_use(tmp_path, "  Co-Founder ") == "Co-Founder"

    assert path.read_text(encoding="utf-8") == PREFERENCES + 'never_use:\n  - "Co-Founder"\n'


def test_a_never_use_phrase_of_up_to_100_characters_is_saved_and_a_longer_one_refused(tmp_path):
    valid_profile(tmp_path)
    write_profile(tmp_path, preferences=PREFERENCES)
    add_never_use(tmp_path, "x" * 100)

    with pytest.raises(ProfileInvalid) as e:
        add_never_use(tmp_path, "y" * 101)

    assert e.value.problems[0].message.endswith(NEVER_USE)
    assert load_profile(tmp_path).preferences.never_use == ["x" * 100]


def test_a_hand_written_rule_with_a_colon_says_to_quote_it_and_counts_its_place_from_one(tmp_path):
    valid_profile(tmp_path)
    write_profile(tmp_path, preferences="writing_rules:\n  - Keep it short\n  - Cover letters: three short paragraphs\n")

    assert [p.message for p in validate(tmp_path)] == [
        "`writing_rules` item 2: YAML read this as a key and its value, since a colon followed by a space starts a key. "
        'Put the rule in quotes: `- "Cover letters: three short paragraphs"`.']


def test_a_problem_inside_an_entry_names_its_place_counted_from_one(tmp_path):
    write_profile(tmp_path, experience=EXPERIENCE.replace("    - id: wonka-signup\n      text: Cut onboarding time 40% by redesigning signup\n",
                                                          "    - id: wonka-signup\n      text: Cut onboarding time 40% by redesigning signup\n"
                                                          "    - id: wonka-two\n"))

    assert [p.message for p in validate(tmp_path)] == ["`bullets` item 2, `text`: this field is required."]

@pytest.mark.parametrize("files, message", [
    ({"preferences": "only_remote_regions: ture\n"}, "`only_remote_regions`: use true or false, like `only_remote_regions: true`."),
    ({"preferences": "min_salary: {amount: 5, currency: USD, period: week}\n"},
     "`min_salary.period`: write one of 'year', 'month' or 'hour'."),
    ({"preferences": "min_salary: 5000\n"},
     "`min_salary`: write it as fields under it, each `name: value` on its own line, as docs/profile-format.md shows."),
    ({"preferences": "work_authorization: [a]\n"},
     "`work_authorization`: write it as one line of text, in quotes if it starts with [ or { or is only a number, like `\"2024\"`."),
    ({"experience": EXPERIENCE.replace("titles: [Co-Founder, Product Manager, AI Engineer]", "titles: []")},
     "`titles`: give at least one, like `titles: [first]`."),
    ({"stories": STORIES.replace("kind: story", "kind: tale")}, "`kind`: write one of 'story' or 'key-decision'."),
])
def test_every_problem_pydantic_finds_carries_its_fix(tmp_path, files, message):
    valid_profile(tmp_path)
    write_profile(tmp_path, **files)

    assert [p.message for p in validate(tmp_path)] == [message]


def test_a_cv_template_jobfarming_does_not_have_is_a_problem_that_names_the_ones_it_has(tmp_path):
    folder = tmp_path / "data" / "profile"
    folder.mkdir(parents=True)
    (folder / "preferences.yaml").write_text("cv_template: classic\n", encoding="utf-8")
    assert validate(tmp_path) == []

    (folder / "preferences.yaml").write_text("cv_template: fancy\n", encoding="utf-8")
    [problem] = validate(tmp_path)
    assert (problem.file, problem.message) == ("preferences.yaml", "`cv_template`: write one of 'standard' or 'classic'.")
