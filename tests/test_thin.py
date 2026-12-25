import pytest
from test_profile import write_profile

from jobfarming.profile import load_profile
from jobfarming.thin import thin_entries

FILTERS = ("max_years_required: 3\nblocked_title_words: [Senior]\nremote_regions: [Worldwide]\nblocked_locations: [United States]\n"
           "blocked_location_phrases: [US only]\nmax_posting_age_days: 45\n")
UNFILTERED = ("Search filters not set: max_years_required, blocked_title_words, blocked_locations, blocked_location_phrases, "
              "max_posting_age_days. A scan lets through every posting they would rule out.")
# A sample profile with nothing thin in it, and the sample files that each bring in one known weakness.
STRONG = {
    "experience": """\
- id: acme
  organization: Acme
  start: 2022-01
  end: present
  titles: [Account Manager]
  bullets:
    - {id: acme-renewals, text: Raised renewals by 40%}
    - {id: acme-team, text: Led a team of six}
""",
    "projects": "- id: blog\n  name: Blog\n  bullets:\n    - {id: blog-readers, text: 'Grew to 2,000 readers'}\n",
    "skills": "- {id: crm, name: CRM, proof: [acme-renewals]}\n",
    "stories": "- {id: rescue, kind: story, title: A rescue, situation: A client was leaving., action: I called., result: They renewed for 3 years.}\n",
    "preferences": "target_roles: [Account Manager]\nlocations: [Remote]\nmin_salary: {amount: 30000, currency: USD, period: year}\n"
                   "work_authorization: Citizen of Pakistan\n" + FILTERS,
}


def thin(root, **files):
    write_profile(root, **{**STRONG, **files})
    return [(t.file, t.entries, t.message) for t in thin_entries(load_profile(root))]


def role(*bullets):
    head = STRONG["experience"].split("  bullets:")[0]
    return head + ("  bullets:\n" + "".join(f"    - {{id: b{n}, text: {b}}}\n" for n, b in enumerate(bullets, 1)) if bullets else "")


def test_a_profile_with_numbers_proof_stories_and_preferences_has_nothing_thin(tmp_path):
    assert thin(tmp_path) == []


def test_a_role_lists_its_bullets_with_no_number(tmp_path):
    found = thin(tmp_path, experience=role("Ran the Berlin office", "Raised renewals by 40%", "Wrote the sales guide in 2023"),
                 skills="- {id: crm, name: CRM, proof: [b1]}\n")

    assert found == [("experience.yaml", ["b1", "b3"], "`acme`: 2 of 3 bullets without a number. What changed, and by how much?")]


@pytest.mark.parametrize("text, has_number", [
    ("Cut costs by a third", False),
    ("Moved 2024 budget to S3 and n8n", False),  # a year and names
    ("Trained two dozen people", True),
    ("Closed $1.2 million", True),
    ("Sold 2,024 seats", True),
    ("Sold 2,024 seats in 2024", True),
    ("Grew to 2,000 users by 2000", True),
    ("Shipped it in 2024-03", False),
    ("Ran operations since 03/2021", False),
    ("Shipped it on 4 March 2024", False),
    ("Modernised a 1990s system", False),
    ("Shipped it on March 4, 2024", False),
    ("Shipped it on 2024-03-04", False),
    ("Shipped 14 services in March 2024", True),
    ("Sold 4500 seats", True),
    ("Since March 12 clients joined", True),
    ("Shipped it on 4 of March 2024", False),
    ("shipped it on 4 march 2024", False),
])
def test_a_year_or_a_digit_in_a_name_is_not_a_number(tmp_path, text, has_number):
    found = thin(tmp_path, experience=role(text.replace(",", "")) if "," not in text else role(f"'{text}'"),
                 skills="- {id: crm, name: CRM, proof: [b1]}\n")

    assert (found == []) is has_number


def test_a_role_or_project_with_no_bullets_is_thin(tmp_path):
    found = thin(tmp_path, experience=role(), projects="- {id: blog, name: Blog}\n", skills="- {id: crm, name: CRM, proof: [acme]}\n")

    assert found == [("experience.yaml", ["acme"], "No bullets. What did you do there?"),
                     ("projects.yaml", ["blog"], "No bullets. What did you do there?")]


def test_skills_with_no_proof_are_listed_together(tmp_path):
    found = thin(tmp_path, skills=STRONG["skills"] + "- {id: excel, name: Excel}\n- {id: sql, name: SQL, proof: []}\n")

    assert found == [("skills.yaml", ["excel", "sql"], "No proof. Which role, bullet or project shows each one?")]


def test_a_story_whose_result_has_no_number_is_thin(tmp_path):
    found = thin(tmp_path, stories=STRONG["stories"].replace(" for 3 years", ""))

    assert found == [("stories.yaml", ["rescue"], "The result has no number. How did it end, and by how much?")]


def test_empty_sections_and_missing_preferences_are_listed(tmp_path):
    found = thin(tmp_path, experience="", skills="", stories="", preferences="target_roles: [Account Manager]\n")

    assert found == [
        ("experience.yaml", [], "No roles yet."),
        ("skills.yaml", [], "No skills yet."),
        ("stories.yaml", [], "No stories yet. Interviews and application forms ask for them: what went well, went wrong, or was a hard choice?"),
        ("preferences.yaml", [], "Not set: locations, min_salary, work_authorization. Jobs can't be judged against them."),
        ("preferences.yaml", [], UNFILTERED),
    ]


def test_a_profile_with_no_preferences_file_lists_all_of_them(tmp_path):
    folder = write_profile(tmp_path, **STRONG)
    (folder / "preferences.yaml").unlink()

    assert [t.message for t in thin_entries(load_profile(tmp_path))] == [
        "Not set: target_roles, locations, min_salary, work_authorization. Jobs can't be judged against them.", UNFILTERED]


def test_a_story_with_numbers_only_before_its_result_is_thin(tmp_path):
    story = "- {id: rescue, kind: story, title: A rescue, situation: 3 clients were leaving., action: I called 5 times., result: They renewed.}\n"

    assert [(f, ids) for f, ids, _ in thin(tmp_path, stories=story)] == [("stories.yaml", ["rescue"])]


def test_writing_rules_are_optional_and_never_listed_as_missing(tmp_path):
    found = thin(tmp_path, preferences=STRONG["preferences"])

    assert not any("writing_rules" in t.message for t in thin_entries(load_profile(tmp_path)))
    assert all(t.file != "preferences.yaml" for t in found)


def test_each_search_filter_not_set_is_suggested_and_blocked_locations_without_your_regions_are_flagged(tmp_path):
    preferences = STRONG["preferences"].split("max_years_required")[0] + "blocked_locations: [United States]\nmax_posting_age_days: 45\n"

    assert [m for f, _, m in thin(tmp_path, preferences=preferences)] == [
        "Search filters not set: max_years_required, blocked_title_words, blocked_location_phrases. A scan lets through every "
        "posting they would rule out.",
        "Blocked locations but no remote_regions: a posting open both to a blocked place and to where you can work from, such as "
        "`Remote - US or EMEA`, is skipped unless remote_regions names yours.",
    ]
