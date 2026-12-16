"""The search filters: the years a job asks for, read from its description, and the checks against preferences.

The phrasings below come from career-ops' tests (tests/jd-years.test.mjs, MIT licence), which collected them from
real job boards. The property they protect: a job is over the user's limit only for a clear, required, overall
figure. Preferred-only, skill-only, ceilings, other people's experience and unclear sections never are."""

import pytest

from jobfarming.filters import over_limit, years_required

# (description, status, gating minimum, confident, display)
PHRASINGS = [
    # Plain required figures
    ("5+ years of experience in product management", "stated", 5, True, "5+"),
    ("Minimum of five (5) years of relevant experience", "stated", 5, True, "5+"),
    ("A minimum of 6 years’ experience in management consulting", "stated", 6, True, "6+"),
    ("5 or more years of experience", "stated", 5, True, "5+"),
    ("At least two years in investment banking or consulting", "stated", 2, True, "2+"),
    ("3+ yrs exp in data analytics", "stated", 3, True, "3+"),
    ("10-plus years of software engineering experience", "stated", 10, True, "10+"),
    ("Seven plus years of experience leading teams", "stated", 7, True, "7+"),
    ("Experience: 3+ years.", "stated", 3, True, "3+"),
    ("3 years of experience required.", "stated", 3, True, "3+"),
    ("At least 1 year of experience in a fast-paced environment", "stated", 1, True, "1+"),
    ("18 months of experience in a customer-facing role", "stated", 1.5, True, "1.5+"),
    ("5+ years of Python experience", "stated", 5, True, "5+"),
    # Ranges count by their floor
    ("3-5 years experience in finance", "stated", 3, True, "3-5"),
    ("Typically requires 2–4 years of related experience", "stated", 2, True, "2-4"),
    ("Between 3 and 6 years of experience in consulting", "stated", 3, True, "3-6"),
    ("4 to 8 years of experience in corporate development", "stated", 4, True, "4-8"),
    ("- 4-8 years of experience in corporate development\n- MBA preferred", "stated", 4, True, "4-8"),
    ("0-2 years of professional experience", "stated", 0, True, "0-2"),
    # Degree-conditional alternatives: the lowest figure counts
    ("Bachelor degree with 7 years of experience, or a Master degree with 5 years of experience.", "stated", 5, True, "5/7+ by degree"),
    ("10 or more years with a Bachelor’s Degree, or at least 8 years with an Advanced Degree, or 2 years with a PhD",
     "stated", 2, True, "2/8/10+ by degree"),
    ("BS in Computer Science + 7 years of experience / MS + 5 years", "stated", 5, True, "5/7+ by degree"),
    # Years instead of a degree bind only candidates without it
    ("Bachelor’s degree or 4 years of equivalent experience.", "none", None, False, "none stated"),
    ("Bachelor's degree and 5+ years of experience, or equivalent", "stated", 5, True, "5+"),
    # Required or preferred
    ("Ideally 4+ years in a strategy role", "preferred-only", None, False, "pref 4+"),
    ("Preferred qualifications:\n- 8 years of experience in strategy", "preferred-only", None, False, "pref 8+"),
    ("Minimum qualifications:\n- 5 years of experience in finance\nPreferred qualifications:\n- 8 years of experience in strategy",
     "stated", 5, True, "5+"),
    ("Preferred qualifications\n-\n8 years of experience in strategy", "preferred-only", None, False, "pref 8+"),
    # Lists as Greenhouse and Lever write them, each item's text on a new line (`<li>\n<p>`), or an empty item
    ("<ul><li>4-8 years of experience in corporate development</li><li>MBA preferred</li></ul>", "stated", 4, True, "4-8"),
    ("<p>Preferred qualifications</p><ul><li>\n<p>8 years of experience in strategy</p>\n</li></ul>", "preferred-only", None, False, "pref 8+"),
    ("<p>Minimum qualifications</p><ul><li>\n<p>5 years of experience in finance</p>\n</li></ul><p>Preferred qualifications</p>"
     "<ul><li>\n<p>8 years of experience in strategy</p>\n</li></ul>", "stated", 5, True, "5+"),
    ("<p>Preferred qualifications</p><ul><li></li><li>8 years of experience in strategy</li></ul>", "preferred-only", None, False, "pref 8+"),
    ("<p>Minimum qualifications</p><ul><li></li><li>5 years of experience in finance</li></ul>", "stated", 5, True, "5+"),
    ("Preferred qualifications:\n*\n8 years of experience in strategy", "preferred-only", None, False, "pref 8+"),
    ("1.5 years of experience in finance", "stated", 1.5, True, "1.5+"),
    ("Required: 3+ years in FP&A. Preferred: 5+ years in strategy.", "stated", 3, True, "3+"),
    ("5+ years of experience is a plus", "preferred-only", None, False, "pref 5+"),
    ("Nice to have\n- 3 years of experience in fintech", "preferred-only", None, False, "pref 3+"),
    ("Minimum of 2 years of frontend engineering experience preferred", "preferred-only", None, False, "pref 2+"),
    ("- Minimum 5 years of experience building software\n- Minimum 3 years of experience building in AWS (with Terraform)",
     "stated", 3, True, "3/5+"),
    # Skill-specific figures don't count
    ("2+ years of experience with SQL", "skill-only", None, False, "skill 2+"),
    ("3+ years of hands-on experience with Kubernetes", "skill-only", None, False, "skill 3+"),
    # A part of the experience doesn't lower the overall figure
    ("7+ years of experience, including 2 years managing people", "stated", 7, True, "7+"),
    # Several required figures: all shown, the lowest counts
    ("3+ years of experience in strategy; 6+ years in finance", "stated", 3, True, "3/6+"),
    ("- 5+ years of professional software development experience\n- 2+ years of experience as a mentor or tech lead",
     "stated", 2, True, "2/5+"),
    # Phrasings seen on live boards
    ("- 8+ years practicing employment law", "stated", 8, True, "8+"),
    ("What We Require:\n- 3+ years of experience in finance within a US multi-national company", "stated", 3, True, "3+"),
    ("- Extensive security experience (3+ years) in at least one major platform", "stated", 3, True, "3+"),
    ("- 2+ years technical engineering experience", "stated", 2, True, "2+"),
    ("- 4+ years of experience with Linux system administration", "skill-only", None, False, "skill 4+"),
    # "No experience required" states zero
    ("No prior experience required", "stated", 0, True, "0+"),
    # Not about the candidate's experience
    ("We have over 20 years of experience serving clients.", "none", None, False, "none stated"),
    ("Our team brings 15 years of combined experience to every engagement.", "none", None, False, "none stated"),
    ("Four-year degree required.", "none", None, False, "none stated"),
    ("A 4-year degree in economics", "none", None, False, "none stated"),
    ("Must be 18 years of age or older", "none", None, False, "none stated"),
    ("Our company was founded 12 years ago", "none", None, False, "none stated"),
    ("Equity vests over 4 years", "none", None, False, "none stated"),
    ("Within 2 years you will lead the team.", "none", None, False, "none stated"),
    ("Over the past 10 years, Acme has grown to 5,000 employees.", "none", None, False, "none stated"),
    ("This is a 12-month contract", "none", None, False, "none stated"),
    ("Revenue grew 40% year-over-year for 3 years", "none", None, False, "none stated"),
    ("", "none", None, False, "none stated"),
    ("This is a year-long rotational program for new graduates", "none", None, False, "none stated"),
    ("Pay is about $100K a year, depending on experience.", "none", None, False, "none stated"),
    ("Join our 3-year rotational program; prior experience welcome", "none", None, False, "none stated"),
    ("You'll work alongside engineers with 10+ years of experience", "none", None, False, "none stated"),
    ("Learn from mentors who have 15 years in the industry.", "none", None, False, "none stated"),
    ("Even better if you have:\n- 8+ years of experience in strategy", "preferred-only", None, False, "pref 8+"),
    ("Bonus points:\n- 6 years in fintech", "preferred-only", None, False, "pref 6+"),
    # Another way to qualify: shown, never confident
    ("5+ years of experience, or an equivalent combination of education and experience", "stated", 5, False, "5+ or equivalent"),
    ("- 5+ years of relevant experience\n- Or an equivalent combination of education and experience", "stated", 5, False, "5+ or equivalent"),
    ("A year of experience in customer support", "stated", 1, True, "1+"),
]


@pytest.mark.parametrize("description, status, minimum, confident, display", PHRASINGS)
def test_the_years_a_job_asks_for_are_read_from_real_phrasings(description, status, minimum, confident, display):
    found = years_required(description)

    assert (found.status, found.min, found.confident, found.display) == (status, minimum, confident, display)


NEVER_OVER = [
    # A ceiling is not a floor
    "Up to 10 years of experience in finance.",
    "Less than 8 years of professional experience",
    "No more than 6 years of experience",
    "5 years of experience maximum.",
    "Requirements:\n- 6 years of experience or less",
    # Someone else's experience
    "You'll join a team that averages 12 years of industry experience.",
    "Manage a team of analysts with 5-8 years of experience.",
    "Responsibilities:\n- Support clients with 10+ years of experience in the market.",
    "Experience hiring candidates with 10+ years of experience.",
    # A heading the parser doesn't know is not a required section
    "Requirements:\n- 2+ years of experience with SQL\nWhat we'd love to see\n- 8+ years of experience in fintech",
    "Requirements:\n- 2+ years of experience with SQL\nAdditional Qualifications\n- 8+ years of experience in fintech",
    "Requirements:\n- 2+ years of experience with SQL\nPreferred Qualifications (any 2 of the following)\n- 7+ years of experience in fintech",
    "Requirements:\n- 2+ years of experience with SQL\nIt would be great if you also have the following things\n- 7+ years of experience in fintech",
    # A list item holding a heading word doesn't start a required section
    "Requirements:\n- 2+ years of experience with SQL\nPreferred qualifications\n- Excellent communication skills\n- 8+ years of experience in fintech",
    "Requirements:\n- 2+ years of experience with SQL\nNice to have\n- Experience in fintech\n- 8+ years of experience in payments",
    "Requirements:\n- 2+ years of experience with SQL\nBonus points\n- Startup experience\n- 7+ years of experience with data platforms",
    "Requirements:\n2+ years of experience with SQL\nPreferred qualifications\nExperience in fintech\n8+ years of experience in payments",
    "Requirements:\n- 2+ years of experience with SQL\nPreferred qualifications\n-\nStrong analytical skills\n- 8+ years of experience in fintech",
    "Requirements:\n- 2+ years of experience with SQL\nPreferred qualifications\n-\n\nExcellent communication skills\n- 8+ years of experience in fintech",
    "Requirements:\n- 2+ years of experience with SQL\nPreferred qualifications\nExperience in fintech:\n- 8+ years of experience in payments",
    "Requirements:\n- 2+ years of experience with SQL\nNice to have\n- Experience with:\n- 8+ years of Kafka",
    # Another way to qualify, preferred-only, skill-only or nothing stated
    "7+ years of experience, or an equivalent combination of education and experience",
    "No years mentioned anywhere.",
    "Ideally 10+ years in a strategy role",
    "8+ years of experience with Kubernetes",
]


@pytest.mark.parametrize("description", NEVER_OVER)
def test_a_ceiling_someone_elses_experience_or_an_unclear_figure_is_never_over_the_limit(description):
    assert not over_limit(years_required(description), 4)


@pytest.mark.parametrize("description, limit, over", [
    ("About the role\n- You have 8+ years of experience in fintech.", 4, True),
    ("What We Require\n- Ability to travel (50%+) per business needs\n- 10+ years of outbound sales experience", 4, True),
    ("Experience\n- 8+ years of Python", 4, True),
    ("Skills & Experience\n- 8+ years of Python", 4, True),
    ("- Requirements:\n- 8+ years of Python", 4, True),
    ("Nice to have\n- Kubernetes\nRequirements\n- 8+ years of experience in Python", 4, True),
    ("Minimum qualifications\n- Experience in fintech\n- 8+ years of experience in payments", 4, True),
    ("3+ years of experience", 3, False),
    ("3-5 years of experience", 3, False),
    ("4+ years of experience", 3, True),
    ("5-7 years of experience", 3, True),
    ("7 years of experience with a Bachelor’s degree, or 3 years with a Master’s degree", 3, False),
    ("5+ years of experience; 2+ years leading a team", 3, False),
    ("5+ years of experience in strategy; 9+ years in finance", 3, True),
])
def test_a_clear_required_figure_is_over_the_limit_only_when_even_its_lowest_reading_is(description, limit, over):
    assert over_limit(years_required(description), limit) is over


def test_a_whole_description_counts_only_its_required_section_and_keeps_the_sentence_to_quote():
    description = "\n".join([
        "About Acme",
        "Founded 25 years ago, we have served customers for over 20 years.",
        "What you will do",
        "- Own the quarterly planning cycle",
        "Minimum Qualifications:",
        "- Bachelor’s degree in Finance, Economics, or a related field.",
        "- 4+ years of experience in corporate strategy, consulting, or investment banking.",
        "- 2+ years of experience with SQL.",
        "Preferred Qualifications:",
        "- 7+ years of experience in strategy.",
        "Benefits",
        "- 401(k) match after 1 year of service",
    ])

    found = years_required(description)

    assert (found.status, found.min, found.confident) == ("stated", 4, True)
    assert found.quote == "4+ years of experience in corporate strategy, consulting, or investment banking."
    assert any(m.kind == "preferred" and m.floor == 7 for m in found.mentions)
    assert any(m.scope == "skill" and m.floor == 2 for m in found.mentions)


@pytest.mark.parametrize("description", [f"5+ years{' ' * 60_000}of experience. Next", "<a" * 30_000, "5 " * 20_000 + "years"])
def test_odd_input_is_read_in_well_under_a_second(description):
    import time
    start = time.perf_counter()
    years_required(description)
    assert time.perf_counter() - start < 1


def preferences(**fields):
    from jobfarming.profile import Preferences
    return Preferences(**fields)


DESCRIPTION = "Requirements:\n- 5+ years of experience in program management.\n- Fully remote."


def test_a_blocked_company_or_too_many_years_fails_and_forces_skip_with_the_reason_and_the_jobs_words():
    from jobfarming.filters import passes_filters
    job = {"company": "INITECH, inc", "role": "Program Manager", "description": DESCRIPTION}
    prefs = preferences(max_years_required=3, blocked_companies=[{"name": "Initech Inc.", "reason": "The process was a mess"}])

    ok, hits = passes_filters(job, prefs)

    assert not ok
    assert [(h.preference, h.job_says, h.forces_skip) for h in hits] == [
        ("blocked_companies", "INITECH, inc", True),
        ("max_years_required", "5+ years of experience in program management.", True),
    ]
    assert hits[0].reason == "You blocked Initech Inc.: The process was a mess."
    assert hits[1].reason == "The job asks for 5+ years of experience; your limit is 3."


def test_a_title_without_your_keywords_is_only_a_warning_and_no_filters_set_passes_everything():
    from jobfarming.filters import passes_filters
    job = {"company": "Globex", "role": "Senior Data Engineer", "description": DESCRIPTION}

    ok, hits = passes_filters(job, preferences(title_keywords=["product", "program"], max_years_required=5))
    assert ok
    assert [(h.preference, h.job_says, h.forces_skip) for h in hits] == [("title_keywords", "Senior Data Engineer", False)]
    assert hits[0].reason == "The title has none of your title keywords: product, program."

    assert passes_filters({**job, "role": "Program Manager"}, preferences(title_keywords=["PROGRAM"])) == (True, [])
    assert passes_filters(job, preferences()) == (True, [])
    assert passes_filters(job, None) == (True, [])
