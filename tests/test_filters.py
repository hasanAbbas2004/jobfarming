"""The search filters: the years a job asks for, read from its description, and the checks against preferences.

The phrasings below come from career-ops' tests (tests/jd-years.test.mjs, MIT licence), which collected them from
real job boards. The property they protect: a job is over the user's limit only for a clear, required, overall
figure. Preferred-only, skill-only, ceilings, other people's experience and unclear sections never are."""

import pytest

from jobfarming.search.filters import over_limit, years_required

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
    ("5+ years of Software Engineering experience", "stated", 5, True, "5+"),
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
    ("5–7+ years of Product Management experience, ideally in SaaS or fintech", "stated", 5, True, "5-7"),
    ("6+ years of experience, preferably at a startup", "stated", 6, True, "6+"),
    ("6+ years of experience, ideally", "preferred-only", None, False, "pref 6+"),
    ("6+ years of experience preferred, ideally in SaaS", "preferred-only", None, False, "pref 6+"),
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
    # ... and so are "N years of <a named skill>" and "experience in <a named skill>"
    ("5+ years of Python experience", "skill-only", None, False, "skill 5+"),
    ("- 5+ years of Java", "skill-only", None, False, "skill 5+"),
    ("5+ years of hands-on Kubernetes experience", "skill-only", None, False, "skill 5+"),
    ("3+ years of experience in SQL", "skill-only", None, False, "skill 3+"),
    ("4+ years of C++ development", "skill-only", None, False, "skill 4+"),
    # A field, discipline or role written as a short name is the candidate's experience, not a skill
    ("3+ years of PM experience", "stated", 3, True, "3+"),
    ("2+ years of TPM experience", "stated", 2, True, "2+"),
    ("4+ years of UX experience", "stated", 4, True, "4+"),
    ("3+ years of SaaS experience", "stated", 3, True, "3+"),
    ("5+ years of DevOps experience", "stated", 5, True, "5+"),
    ("3 years in product management", "stated", 3, True, "3+"),
    ("3+ years of Product Management experience", "stated", 3, True, "3+"),
    ("4+ years of software development", "stated", 4, True, "4+"),
    ("5+ years of consulting experience", "stated", 5, True, "5+"),
    ("3+ years as a PM", "stated", 3, True, "3+"),
    ("Must have 2+ years of Python and 6+ years of overall experience", "stated", 6, True, "6+"),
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
    # A short line with a spelled number is a requirement, not a heading
    ("Five years of sales experience", "stated", 5, True, "5+"),
    ("One year of experience in retail", "stated", 1, True, "1+"),
    # A figure over 20 is company history; up to 20 is a hiring bar
    ("Requirements:\n- 25+ years of experience in banking", "none", None, False, "none stated"),
    ("15+ years of experience in sales", "stated", 15, True, "15+"),
    # The candidate's voice wins over the company's
    ("We are looking for someone with 5+ years of experience", "stated", 5, True, "5+"),
    # "3 and 5 years" is two figures, "5-5" one
    ("Requirements:\n- 3 and 5 years of experience in sales and marketing respectively", "stated", 5, True, "5+"),
    ("5-5 years of experience", "stated", 5, True, "5+"),
    # A bare "N years." needs experience named nearby
    ("Must have 5 years.", "none", None, False, "none stated"),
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
    "Requirements:\n- 8+ years of Java\n- 6+ years of Python experience",
    # The company or a member of staff, before any heading
    "Globex has 12 years of experience building fintech products.\nWhat you'll do:\n- Build APIs",
    "The hiring manager has 15 years of experience in the field.",
    # A long preferred lead-in, and a preferred item that is long for a heading
    "Requirements:\n- 2+ years of experience with SQL\nIt would be really great if you also happen to have some of the following things\n"
    "- 7+ years of experience in fintech",
    "Requirements:\n- 2+ years of experience with SQL\nPreferred qualifications:\nHands-on knowledge of the following modern data and "
    "analytics skills:\n- 8+ years of experience in payments",
]


@pytest.mark.parametrize("description", [
    "Requirements:\n- 5+ years of experience (C++ <templates>, Go)",
    "Requirements:\n- 5+ years of experience building Map<String, List<Integer>> services",
    "Requirements:\n- 5+ years of experience in R&amp;D. Apply to Jane <jobs@acme.example>",
])
def test_text_that_only_looks_like_markup_is_quoted_as_written(description):
    found = years_required(description)

    assert found.min == 5
    assert found.quote in description


@pytest.mark.parametrize("description", NEVER_OVER)
def test_a_ceiling_someone_elses_experience_or_an_unclear_figure_is_never_over_the_limit(description):
    assert not over_limit(years_required(description), 4)


@pytest.mark.parametrize("description, limit, over", [
    ("About the role\n- You have 8+ years of experience in fintech.", 4, True),
    ("What We Require\n- Ability to travel (50%+) per business needs\n- 10+ years of outbound sales experience", 4, True),
    ("Experience\n- 8+ years of software engineering", 4, True),
    ("Skills & Experience\n- 8+ years of software engineering", 4, True),
    ("- Requirements:\n- 8+ years of software engineering", 4, True),
    ("Nice to have\n- Kubernetes\nRequirements\n- 8+ years of experience in payments", 4, True),
    ("Requirements:\n- Has 6+ years of experience in payments", 4, True),
    ("The candidate has 6+ years of experience in payments.", 4, True),
    ("Minimum qualifications\n- Experience in fintech\n- 8+ years of experience in payments", 4, True),
    ("3+ years of experience", 3, False),
    ("3-5 years of experience", 3, False),
    ("4+ years of experience", 3, True),
    ("5-7 years of experience", 3, True),
    ("7 years of experience with a Bachelor’s degree, or 3 years with a Master’s degree", 3, False),
    ("5+ years of experience; 2+ years leading a team", 3, False),
    ("5+ years of experience in strategy; 9+ years in finance", 3, True),
    ("3+ years of PM experience", 2, True),  # a job asking for 3+ is over a limit of 2
    ("3+ years of PM experience", 3, False),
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
    from jobfarming.search.filters import passes_filters
    job = {"company": "Initech", "role": "Program Manager", "description": DESCRIPTION}
    prefs = preferences(max_years_required=3, blocked_companies=[{"name": "initech, inc.", "reason": "The process was a mess"}])

    ok, hits = passes_filters(job, prefs)

    assert not ok
    assert [(h.preference, h.job_says, h.forces_skip) for h in hits] == [
        ("blocked_companies", "Initech", True),
        ("max_years_required", "5+ years of experience in program management.", True),
    ]
    assert hits[0].reason == "You blocked Initech: The process was a mess."
    assert hits[1].reason == "The job asks for 5+ years of experience; your limit is 3."


def test_a_title_without_your_keywords_is_only_a_warning_and_no_filters_set_passes_everything():
    from jobfarming.search.filters import passes_filters
    job = {"company": "Globex", "role": "Senior Data Engineer", "description": DESCRIPTION}

    ok, hits = passes_filters(job, preferences(title_keywords=["product", "program"], max_years_required=5))
    assert ok
    assert [(h.preference, h.job_says, h.forces_skip) for h in hits] == [("title_keywords", "Senior Data Engineer", False)]
    assert hits[0].reason == "The title has none of your title keywords."

    assert passes_filters({**job, "role": "Program Manager"}, preferences(title_keywords=["PROGRAM"])) == (True, [])
    assert passes_filters(job, preferences()) == (True, [])
    assert passes_filters(job, None) == (True, [])


@pytest.mark.parametrize("blocked, company", [
    ("Palantir Technologies, Inc.", "Palantir"),
    ("INITECH, inc", "Initech Corp"),
    ("Nestlé", "Nestle"),
    ("O'Reilly", "OReilly"),
    ("SmartRecruiters", "Smart Recruiters"),
    ("AT&T", "AT and T"),
])
def test_a_blocked_company_matches_whatever_its_case_accents_spacing_punctuation_or_legal_suffix(blocked, company):
    from jobfarming.search.filters import company_key
    assert company_key(blocked) == company_key(company)


@pytest.mark.parametrize("blocked, company", [("Acme", "Acme Bank"), ("Meta", "Metabase"), ("Co", "Coinbase")])
def test_a_different_company_is_not_blocked(blocked, company):
    from jobfarming.search.filters import company_key
    assert company_key(blocked) != company_key(company)


@pytest.mark.parametrize("keywords, role, warned", [
    (["AI"], "Retail Sales Associate", True),
    (["AI"], "Maintenance Technician", True),
    (["Go"], "Cargo Handler", True),
    (["PM"], "Development Lead", True),
    (["AI"], "AI Engineer", False),
    (["ai"], "Applied AI Researcher", False),
    (["engineer"], "Engineering Manager", False),
    (["C++"], "Senior C++ Developer", False),
    ([".NET"], "Lead .NET Developer", False),
    (["program manager"], "Senior Program Manager", False),
])
def test_a_title_keyword_counts_only_at_the_start_of_a_word(keywords, role, warned):
    from jobfarming.search.filters import passes_filters
    _, hits = passes_filters({"company": "Globex", "role": role, "description": ""}, preferences(title_keywords=keywords))
    assert bool(hits) is warned


def test_a_single_year_is_counted_once():
    assert len(years_required("One year of experience in customer support").mentions) == 1


def test_the_blocked_company_counts_once_and_its_reason_ends_with_one_full_stop():
    from jobfarming.search.filters import passes_filters
    job = {"company": "Initech", "role": "Engineer", "description": ""}
    blocked = [{"name": "Initech", "reason": "No."}, {"name": "initech", "reason": "b"}]

    _, hits = passes_filters(job, preferences(blocked_companies=blocked))

    assert [h.reason for h in hits] == ["You blocked Initech: No."]


@pytest.mark.parametrize("company, blocked, hit", [
    ("...", "!!", False),  # a name with no letters never matches
    ("AT&T", "AT and T", True),
    ("Ｉｎｉｔｅｃｈ", "Initech", True),  # full-width letters
])
def test_a_blocked_company_is_matched_on_its_letters(company, blocked, hit):
    from jobfarming.search.filters import passes_filters
    job = {"company": company, "role": "Engineer", "description": ""}
    _, hits = passes_filters(job, preferences(blocked_companies=[{"name": blocked, "reason": "x"}]))
    assert bool(hits) is hit


def test_blank_title_keywords_are_ignored():
    from jobfarming.search.filters import passes_filters
    job = {"company": "Globex", "role": "Data Engineer", "description": ""}
    _, hits = passes_filters(job, preferences(title_keywords=["", "  ", "product"]))
    assert [h.reason for h in hits] == ["The title has none of your title keywords."]


def test_a_years_limit_of_zero_counts_and_the_quote_is_the_lowest_figures_sentence():
    from jobfarming.search.filters import passes_filters
    job = {"company": "Globex", "role": "Engineer", "description": "- 2+ years of experience in finance\n- 6+ years of experience in strategy"}

    _, zero = passes_filters({**job, "description": "Requirements:\n- 2+ years of experience."}, preferences(max_years_required=0))
    assert [h.reason for h in zero] == ["The job asks for 2+ years of experience; your limit is 0."]

    _, one = passes_filters(job, preferences(max_years_required=1))
    assert [h.job_says for h in one] == ["2+ years of experience in finance"]


@pytest.mark.parametrize("words, role, says", [
    (["Senior"], "Senior Product Manager", "Senior"),
    (["senior"], "Product Manager, SENIOR", "senior"),
    (["Staff", "Principal"], "Principal Engineer", "Principal"),
    (["Sr"], "Sr. Data Analyst", "Sr"),
    (["Intern"], "Internship, Marketing", "Intern"),  # at the start of a word
    (["word: Intern"], "Operations Intern", "Intern"),
    (["Head of"], "Head  of Product", "Head of"),
    (["word: Lead"], "Internal Tools", None),
    (["word: Intern"], "International Sales Manager", None),
    (["Lead"], "Team Leader", "Lead"),
    (["word:Lead"], "Team Leader", None),
    (["Lead"], "Mislead Detector", None),  # never inside a word
    (["Senior"], "Product Manager", None),
])
def test_a_blocked_title_word_counts_at_the_start_of_a_word_or_as_a_whole_word_with_word_prefix(words, role, says):
    from jobfarming.search.filters import passes_filters
    ok, hits = passes_filters({"company": "Globex", "role": role, "description": ""}, preferences(blocked_title_words=words))

    assert ok  # a warning in a fit report: the user chose the job; a scan skips it
    assert [(h.preference, h.job_says, h.forces_skip) for h in hits] == ([("blocked_title_words", role, False)] if says else [])
    if says:
        assert hits[0].reason == f"The title has {says}, one of your blocked title words."


BLOCKED = ["United States", "US", "U.S.", "Europe", "San Francisco", "EU -"]


@pytest.mark.parametrize("location, blocked", [
    ("Remote - US", "US"),
    ("San Francisco, CA", "San Francisco"),
    ("Remote (U.S.)", "U.S."),
    ("united states", "United States"),
    ("EU - Remote", "EU -"),
    ("Remote - US / Remote - Europe", "US"),  # every place it names is blocked
    ("Remote", None),
    ("Worldwide", None),
    ("", None),
    (None, None),
    ("Austin, Texas", None),  # `US` is never inside a word
    ("Remote - US; Lahore, Pakistan", None),  # one of its places isn't blocked
    ("New York / Remote", None),
    ("Remote - US or EMEA", None),  # a place in your remote regions
    ("Remote - US or Lahore, Pakistan", None),  # split at "or": Lahore isn't blocked
    ("Remote - US or Europe", "US"),  # both places blocked
    ("Remote, Worldwide (US preferred)", None),
])
def test_a_posting_whose_every_place_is_a_blocked_location_and_none_your_regions_is_ruled_out(location, blocked):
    from jobfarming.search.filters import passes_filters
    job = {"company": "Globex", "role": "Product Manager", "description": "Fully remote.", "location": location}

    ok, hits = passes_filters(job, preferences(blocked_locations=BLOCKED, remote_regions=["Worldwide", "EMEA"]))

    assert ok  # a warning in a fit report, which still judges where the job can be done from; a scan skips it
    assert [(h.preference, h.job_says, h.forces_skip) for h in hits] == ([("blocked_locations", location, False)] if blocked else [])
    if blocked:
        assert hits[0].reason == f"The posting's location, {location}, names {blocked}, one of your blocked locations."


def test_a_saved_job_is_checked_by_the_location_lines_its_fetched_description_starts_with():
    from jobfarming.search.filters import passes_filters
    description = "Location: Remote - US\nAdditional locations: San Francisco\nTeam: Product\n\nAbout us. Location: anywhere."
    job = {"company": "Globex", "role": "Product Manager", "description": description}

    _, hits = passes_filters(job, preferences(blocked_locations=BLOCKED))
    assert [(h.preference, h.job_says) for h in hits] == [("blocked_locations", "Remote - US; San Francisco")]

    _, hits = passes_filters({**job, "description": description.replace("San Francisco", "Lahore")}, preferences(blocked_locations=BLOCKED))
    assert hits == []


PHRASES = ["US only", "must be based in the US", "US-based candidates"]


@pytest.mark.parametrize("description, says", [
    ("This role is US only.", "US only"),
    ("You must be <b>based</b> in the\nUS to apply.", "must be based in the US"),
    ("Open to US based candidates.", "US based candidates"),  # a hyphen or a space
    ("We hire US-BASED CANDIDATES.", "US-BASED CANDIDATES"),
    ("Our focus only on quality.", None),  # never inside a word
    ("Must be based in the USA.", None),  # nor the start of a longer one
    ("This role is US only, or remote from Pakistan.", None),  # it names one of your remote regions
    ("Work from anywhere in the world (US only for payroll reasons).", None),
    ("Fully remote.", None),
])
def test_a_description_with_a_blocked_location_phrase_and_none_of_your_regions_is_ruled_out(description, says):
    from jobfarming.search.filters import passes_filters
    job = {"company": "Globex", "role": "Product Manager", "description": description, "location": "Remote"}

    ok, hits = passes_filters(job, preferences(blocked_location_phrases=PHRASES, remote_regions=["Pakistan", "anywhere in the world"]))

    assert ok
    assert [(h.preference, h.job_says, h.forces_skip) for h in hits] == ([("blocked_location_phrases", says, False)] if says else [])
    if says:
        assert hits[0].reason == f"The description says “{says}”, one of your blocked location phrases."


def test_a_blocked_location_phrase_counts_once_and_the_location_filter_on_its_own():
    from jobfarming.search.filters import passes_filters
    job = {"company": "Globex", "role": "Product Manager", "description": "US only. Really, US only.", "location": "Remote - US"}

    _, hits = passes_filters(job, preferences(blocked_location_phrases=PHRASES, blocked_locations=["US"]))

    assert [h.preference for h in hits] == ["blocked_locations", "blocked_location_phrases"]


@pytest.mark.parametrize("posted, days", [
    ("2026-11-06", 46),
    ("2024-03-28", 999),
    ("2026-11-07", None),  # 45 days old: within the limit
    ("2026-12-30", None),  # a date ahead of today
    (None, None),  # a board that gives no date: never ruled out for its age
    ("soon", None),
])
def test_a_posting_older_than_your_limit_is_ruled_out_and_one_without_a_date_never(posted, days):
    from datetime import date

    from jobfarming.search.filters import passes_filters
    job = {"company": "Globex", "role": "Product Manager", "description": "", "posted": posted}

    ok, hits = passes_filters(job, preferences(max_posting_age_days=45), today=date(2026, 12, 22))

    assert ok
    assert [(h.preference, h.job_says, h.forces_skip) for h in hits] == ([("max_posting_age_days", posted, False)] if days else [])
    if days:
        assert hits[0].reason == f"The posting is {days} days old; your limit is 45."


REGIONS = ["Worldwide", "Global", "Anywhere", "Pakistan", "EMEA", "APAC", "Asia"]


@pytest.mark.parametrize("location, ruled_out", [
    ("Romania", True),
    ("Prague, Czech Republic", True),
    ("Austin, Texas", True),
    ("Remote - US", True),
    ("Remote; Poland", True),  # a place, and none of your regions
    ("Home Based - Americas", True),
    ("Remote", False),  # names no place at all
    ("Hybrid", False),
    ("Remote - Anywhere", False),
    ("", False),
    (None, False),
    ("Worldwide", False),
    ("Remote - US or EMEA", False),  # one of its places is a region of yours
    ("Remote - US or Lahore, Pakistan", False),
    ("Home Based - APAC", False),
    ("Remote (Asia)", False),
    ("STT Global Data Centres India", True),  # "Global" is part of a name here
    ("KR-SEONGNAM-GLOBAL R&D CENTER", True),
    ("Chennai, Global Infocity", True),
    ("Global Remote", False),
    ("Worldwide Eligible", False),
])
def test_with_only_remote_regions_a_posting_must_name_one_of_your_regions_or_no_place(location, ruled_out):
    from jobfarming.search.filters import passes_filters
    job = {"company": "Globex", "role": "Product Manager", "description": "Fully remote.", "location": location}

    ok, hits = passes_filters(job, preferences(remote_regions=REGIONS, only_remote_regions=True))

    assert ok  # a warning in a fit report, like the other location filters; a scan skips it
    assert [(h.preference, h.job_says, h.forces_skip) for h in hits] == ([("remote_regions", location, False)] if ruled_out else [])
    if ruled_out:
        assert hits[0].reason == f"The posting's location, {location}, names none of your remote regions."  # not the list again


@pytest.mark.parametrize("location, ruled_out", [
    ("Remote - Anywhere in the World", False),
    ("100% Remote", False),
    ("Remote (any timezone)", False),
    ("Remote - any time zone", False),
    ("International / Remote", False),
    ("Remote, in any country", False),
    ("Remote - Earth", False),
    ("Remote - US", True),
    ("Remote (US time zones)", True),
])
def test_words_for_anywhere_name_no_place(location, ruled_out):
    from jobfarming.search.filters import passes_filters
    job = {"company": "Globex", "role": "Product Manager", "description": "Fully remote.", "location": location}

    _, hits = passes_filters(job, preferences(remote_regions=["Pakistan", "EMEA"], only_remote_regions=True))

    assert [h.preference for h in hits] == (["remote_regions"] if ruled_out else [])


def test_without_only_remote_regions_a_place_you_did_not_block_still_passes():
    from jobfarming.search.filters import passes_filters
    job = {"company": "Globex", "role": "Product Manager", "description": "Fully remote.", "location": "Romania"}

    assert passes_filters(job, preferences(remote_regions=REGIONS, blocked_locations=["US"]))[1] == []
    assert passes_filters(job, preferences(only_remote_regions=True))[1] == []  # no regions listed: nothing to allow, so it does nothing


def test_only_remote_regions_and_a_blocked_location_give_one_reason():
    from jobfarming.search.filters import passes_filters
    job = {"company": "Globex", "role": "Product Manager", "description": "Fully remote.", "location": "Remote - US"}

    _, hits = passes_filters(job, preferences(remote_regions=REGIONS, only_remote_regions=True, blocked_locations=["US"]))

    assert [h.preference for h in hits] == ["remote_regions"]


@pytest.mark.parametrize("description, location, says", [
    ("This role is US only. We are a global team.", "Remote", "US only"),  # a region named in another sentence doesn't count
    ("US only. Our customers are across Asia.", "Remote", "US only"),
    ("We are a global team. This role is US only.", "Remote", "US only"),  # nor in an earlier one
    ("Our Asia and U.K. teams hire US only.", "Remote", None),  # "U.K." doesn't end the sentence
    ("US only; global team spread across Asia", "Remote", "US only"),  # a semicolon always ends one
    ("Hiring US only. our team is in Asia.", "Remote", "US only"),  # so does a stop before a lowercase word
    ("US only, e.g. not for Asia", "Remote", None),  # but not an abbreviation's
    ("This role is US only, or remote from Pakistan.", "Remote", None),  # in the same sentence
    ("This role is US only.", "Remote - EMEA", None),  # or in the posting's location
])
def test_a_blocked_phrase_is_let_through_only_by_a_region_in_its_own_sentence_or_the_location(description, location, says):
    from jobfarming.search.filters import passes_filters
    job = {"company": "Globex", "role": "Product Manager", "description": description, "location": location}

    _, hits = passes_filters(job, preferences(blocked_location_phrases=PHRASES, remote_regions=REGIONS))

    assert [h.job_says for h in hits] == ([says] if says else [])


JETBRAINS = ("At JetBrains, code is our passion.\n\nHeadquarters: Berlin, Germany; Remote, Germany; Warsaw, Poland; Yerevan\n\n"
             "We offer relocation support.\n#LI-HYBRID")


@pytest.mark.parametrize("description, says", [
    (JETBRAINS, "Remote, Germany"),  # a headquarters line counts only for the remote places it lists
    ("We hire globally.\nYou must be based in the US or Canada to apply.", "must be based in the US or Canada"),
    ("This role is open to candidates in the Americas, Europe, or Israel.", "open to candidates in the Americas, Europe, or Israel"),
    ("Locations: London, Paris\nAbout the team", "Locations: London, Paris"),
    ("Office: Austin, Texas", None),  # where the company is, not the job
    ("Remote, Germany", "Remote, Germany"),
    ("Candidates must be located in Brazil.", "must be located in Brazil"),
    # Company blurbs, and statements that name a region of yours or no place, never count.
    ("We have offices in 20 countries and customers in Europe.", None),
    ("Based in Berlin, Acme builds tools that thousands of teams across Europe and Asia use every day.", None),
    ("Our headquarters are in Berlin, and we work remotely.", None),
    ("You must be based in Pakistan or the EU.", None),
    ("Location: Remote, anywhere in the world", None),
    ("Open to candidates in any time zone.", None),
    ("#LI-Hybrid", None),  # names no place
    ("Headquarters: Berlin, Germany\nThis role is open to candidates in EMEA.", None),  # a region of yours is named too
    ("Fully remote.", None),
])
def test_with_only_remote_regions_a_description_saying_where_the_job_is_based_must_name_one_of_your_regions(description, says):
    from jobfarming.search.filters import passes_filters
    job = {"company": "JetBrains", "role": "Product Manager", "location": "Anywhere in the World",
           "description": "Location (as We Work Remotely gives it, often too broad): Anywhere in the World\n\n" + description}

    _, hits = passes_filters(job, preferences(remote_regions=["Pakistan", "EMEA", "Anywhere"], only_remote_regions=True))

    assert [(h.preference, h.job_says) for h in hits] == ([("remote_regions", says)] if says else [])
    if says:
        assert hits[0].reason == f"The description says “{says}”, naming none of your remote regions."


def test_a_description_saying_where_the_job_is_based_counts_only_with_only_remote_regions_and_not_over_the_employers_location():
    from jobfarming.search.filters import passes_filters
    job = {"company": "JetBrains", "role": "Product Manager", "location": "Remote - EMEA", "description": JETBRAINS}

    assert passes_filters(job, preferences(remote_regions=["EMEA"], only_remote_regions=True))[1] == []  # the board's own location
    assert passes_filters({**job, "location": None}, preferences(remote_regions=["EMEA"]))[1] == []


@pytest.mark.parametrize("description, says", [
    ("Remote, flexible working hours", None),
    ("Open to candidates in any of the following countries:\n- Spain\n- Portugal\n\nAbout us", None),
    ("Open to candidates in any of the following countries:\n- Germany\n- France\n\nAbout us",
     "Open to candidates in any of the following countries: Germany, France"),
    ("You must be based in the same time zone as the team.", None),
    ("Headquarters: San Francisco\nFully remote, open to Europe.", None),
    ("Offices: we have none, we are async", None),
    ("You must be based in Brazil or Chile.", "must be based in Brazil or Chile"),
    ("Applicants should be based in the US.", "should be based in the US"),
    ("This role is open to applicants in Brazil", "open to applicants in Brazil"),
    ("Remote, #LI-Remote", None),
    ("You must be based in Brazil.\nAgain: you must be based in Brazil.", "must be based in Brazil"),  # once
    ("<p>Headquarters: Berlin, Germany</p><p>We build tools.</p>", None),  # where the company is, in markup too
    ("<p>Remote, Germany</p><p>We build tools.</p>", "Remote, Germany"),
])
def test_a_description_counts_as_saying_where_the_job_is_based_only_when_it_names_places(description, says):
    from jobfarming.search.filters import passes_filters
    job = {"company": "Globex", "role": "Product Manager", "location": "Anywhere",
           "description": "Location (as Remotive gives it, often too broad): Anywhere\n\n" + description}

    _, hits = passes_filters(job, preferences(remote_regions=["Europe", "Portugal"], only_remote_regions=True))

    assert [h.job_says for h in hits] == ([says] if says else [])


@pytest.mark.parametrize("location, ruled_out", [
    ("This position can be based anywhere in the US.", True),  # "anywhere", but in a place that isn't yours
    ("Remote - anywhere within the United States", True),
    ("Worldwide (within the EU)", True),
    ("Anywhere in the World", False),
    ("Remote - Anywhere", False),
    ("Anywhere in Pakistan", False),  # the place is yours
    ("Global", False),
    ("Remote (across the US)", True),
    ("Global (in the US)", True),
])
def test_a_region_word_like_anywhere_counts_only_when_no_place_follows_it(location, ruled_out):
    from jobfarming.search.filters import passes_filters
    job = {"company": "OpenSesame", "role": "Product Manager", "description": "Fully remote.", "location": location}

    _, hits = passes_filters(job, preferences(remote_regions=["Anywhere", "Worldwide", "Global", "Pakistan"], only_remote_regions=True))

    assert [h.preference for h in hits] == (["remote_regions"] if ruled_out else [])


def test_a_saved_jobs_location_line_saying_anywhere_in_a_place_is_judged_by_that_place():
    from jobfarming.search.filters import passes_filters
    job = {"company": "OpenSesame", "role": "Product Manager",
           "description": "Location: This position can be based anywhere in the US.\n\nAbout the role."}

    _, hits = passes_filters(job, preferences(remote_regions=["Anywhere"], only_remote_regions=True))

    assert [h.job_says for h in hits] == ["This position can be based anywhere in the US."]


OLD_FEED_TEXT = ("JetBrains: Product Manager\n\nLocation: Anywhere in the World\n\nAt JetBrains, code is our passion.\n"
                 "Headquarters: Berlin, Germany; Remote, Germany; Warsaw, Poland\n#LI-HYBRID")


@pytest.mark.parametrize("url", ["https://weworkremotely.com/remote-jobs/jetbrains-product-manager", None])
def test_a_job_saved_from_a_feed_in_the_older_format_has_its_location_statements_read(url):
    from jobfarming.search.filters import passes_filters
    job = {"company": "JetBrains", "role": "Product Manager", "description": OLD_FEED_TEXT, "url": url}

    _, hits = passes_filters(job, preferences(remote_regions=["Anywhere", "Pakistan"], only_remote_regions=True))

    assert [h.job_says for h in hits] == ["Remote, Germany"]


@pytest.mark.parametrize("role, ruled_out", [
    ("Senior AI Engineer - EU", True),
    ("Product Manager - USA", True),
    ("Product Manager (Remote Eligible in Bulgaria)", True),
    ("Product Manager, LATAM", True),
    ("Product Manager - EMEA", False),  # a region of yours
    ("AI Engineer - Platform", False),  # not a place
    ("Senior AI Engineer", False),
    ("Product Manager - US", True),
    ("PM (Remote from Brazil only)", True),
    ("Join us as Product Manager", False),
    ("Product Manager - MENUS", False),
    ("Engineer-EU", True),  # a hyphen without spaces
])
def test_a_region_named_in_the_title_counts_as_the_postings_location(role, ruled_out):
    from jobfarming.search.filters import passes_filters
    job = {"company": "Typeform", "role": role, "description": "", "location": None}

    _, hits = passes_filters(job, preferences(remote_regions=["EMEA", "Pakistan"], only_remote_regions=True))

    assert [h.preference for h in hits] == (["remote_regions"] if ruled_out else [])


def test_a_region_named_in_the_title_is_checked_against_blocked_locations():
    from jobfarming.search.filters import passes_filters
    job = {"company": "Typeform", "role": "Product Manager - USA", "description": "", "location": None}

    _, hits = passes_filters(job, preferences(blocked_locations=["USA"]))

    assert [(h.preference, h.job_says) for h in hits] == [("blocked_locations", "USA")]


@pytest.mark.parametrize("role, location, prefs, says", [
    ("US Payroll Specialist", "Remote", {"remote_regions": ["Pakistan"], "only_remote_regions": True}, None),  # a code, not where
    ("Head of UK Sales", None, {"remote_regions": ["Pakistan"], "only_remote_regions": True}, None),
    ("Engineer - EU", "Berlin", {"blocked_locations": ["Berlin"]}, ("blocked_locations", "Berlin")),
    ("Engineer | APAC", "Remote", {"remote_regions": ["Pakistan"], "only_remote_regions": True}, ("remote_regions", "APAC")),
    ("Engineer (EMEA)", None, {"remote_regions": ["Pakistan"], "only_remote_regions": True}, ("remote_regions", "EMEA")),
])
def test_a_region_code_counts_only_at_the_end_of_a_title_or_in_brackets_and_stays_out_of_the_quoted_location(role, location, prefs, says):
    from jobfarming.search.filters import passes_filters
    job = {"company": "Typeform", "role": role, "description": "", "location": location}

    _, hits = passes_filters(job, preferences(**prefs))

    assert [(h.preference, h.job_says) for h in hits] == ([says] if says else [])


@pytest.mark.parametrize("place", ["Rio de Janeiro", "San Francisco Bay Area"])
def test_a_statement_names_a_place_written_in_many_words_or_in_lowercase(place):
    from jobfarming.search.filters import passes_filters
    job = {"company": "Globex", "role": "Product Manager", "location": "Anywhere",
           "description": f"Location (as Remotive gives it, often too broad): Anywhere\n\nYou must be based in {place}."}

    _, hits = passes_filters(job, preferences(remote_regions=["Portugal"], only_remote_regions=True))

    assert [h.job_says for h in hits] == [f"must be based in {place}"]


def test_a_saved_job_with_a_link_that_isnt_one_is_checked_without_failing():
    from jobfarming.search.filters import passes_filters
    job = {"company": "Globex", "role": "Product Manager", "location": "Remote - EMEA", "url": "http://[bad",
           "description": "You must be based in Brazil."}

    _, hits = passes_filters(job, preferences(remote_regions=["EMEA"], only_remote_regions=True))

    assert hits == []


def test_a_reason_for_a_region_in_the_title_says_it_is_the_titles():
    from jobfarming.search.filters import passes_filters
    job = {"company": "Typeform", "role": "Engineer (EMEA)", "description": "", "location": "Remote"}

    _, remote = passes_filters(job, preferences(remote_regions=["Pakistan"], only_remote_regions=True))
    _, blocked = passes_filters({**job, "location": None}, preferences(blocked_locations=["EMEA"]))

    assert [h.reason for h in remote + blocked] == ["The title names EMEA, none of your remote regions.",
                                                    "The title names EMEA, one of your blocked locations."]


@pytest.mark.parametrize("role, location, regions, ruled_out", [
    ("Product Manager - US", None, ["United States"], False),
    ("PM - EU", None, ["Europe"], False),
    ("PM (Remote, US)", None, ["USA"], False),
    ("Product Manager", "Remote - US", ["United States"], False),
    ("Product Manager", "Remote - United Kingdom", ["UK"], False),
    ("PM - US", None, ["Europe"], True),  # another area
    ("PM - EMEA", None, ["Europe"], True),  # a wider one: no containment
])
def test_a_region_code_in_the_title_matches_the_region_it_stands_for(role, location, regions, ruled_out):
    from jobfarming.search.filters import passes_filters
    job = {"company": "Typeform", "role": role, "description": "", "location": location}

    _, hits = passes_filters(job, preferences(remote_regions=regions, only_remote_regions=True))

    assert [h.preference for h in hits] == (["remote_regions"] if ruled_out else [])


def test_a_region_code_of_yours_is_not_read_in_ordinary_lowercase_words():
    from jobfarming.search.filters import passes_filters
    job = {"company": "Globex", "role": "Product Manager", "location": "Remote",
           "description": "Come and work with us, Canada only."}

    _, hits = passes_filters(job, preferences(remote_regions=["United States"], blocked_location_phrases=["Canada only"]))

    assert [h.job_says for h in hits] == ["Canada only"]  # "us" there isn't the US


@pytest.mark.parametrize("url, location, description, says", [
    ("https://weworkremotely.com/remote-jobs/globex-pm", "Remote - EMEA", "About us.\n\nRemote, Germany\n", ["Remote, Germany"]),
    ("https://job-boards.greenhouse.io/globex/jobs/1", "Remote - EMEA", "About us.\n\nRemote, Germany\n", []),
    ("https://job-boards.greenhouse.io/globex/jobs/1", "Anywhere in the World", "About us.\n\nRemote, Germany\n", ["Remote, Germany"]),
    (None, "Remote - EMEA", "Location (as Remotive gives it, often too broad): Remote - EMEA\n\nAbout us.\n\nRemote, Germany\n",
     ["Remote, Germany"]),
])
def test_a_feeds_location_naming_your_region_does_not_vouch_for_a_description_that_says_otherwise(url, location, description, says):
    from jobfarming.search.filters import passes_filters
    job = {"company": "Globex", "role": "Product Manager", "location": location, "description": description,
           **({"url": url} if url else {})}

    _, hits = passes_filters(job, preferences(remote_regions=["EMEA", "Anywhere"], only_remote_regions=True))

    assert [h.job_says for h in hits] == says


OPENSESAME = ("Location: Remote\n\nAbout OpenSesame\n\nOpenSesame is transforming workforce development.\n\n"
              "Location: This position can be based anywhere in the US. We operate as a remote-first company and invest in "
              "all-company in-person meetings several times a year.\n\n"
              "Performance Driven: We're looking for self-starters. All positions can be based anywhere in the US, and require up "
              "to 20 days of travel per year, with senior management and leadership teams requiring up to 35 days.\n")


def test_a_location_line_that_is_a_sentence_saying_anywhere_in_a_place_is_judged_by_that_place():
    from jobfarming.search.filters import passes_filters
    job = {"company": "OpenSesame", "role": "Applied AI Engineer, Internal Automation", "description": OPENSESAME,
           "url": "https://boards.greenhouse.io/opensesame/jobs/8435728"}

    _, hits = passes_filters(job, preferences(remote_regions=["Worldwide", "Global", "Anywhere", "Pakistan", "EMEA", "APAC"],
                                              only_remote_regions=True))

    assert [(h.preference, h.job_says) for h in hits] == [("remote_regions", "can be based anywhere in the US")]


BRIDGER = ("Program Manager (APAC)\nBridger Photonics, Inc.\nLocation: Australia\n\nAbout\nBridger creates LiDAR sensors.\n"
           "This position is based in Perth, Australia\n")


@pytest.mark.parametrize("job, only_regions, hit", [
    ({"location": "Australia", "description": "Bridger creates LiDAR sensors."}, True, "blocked_locations"),  # as a scan reads it
    ({"description": BRIDGER}, False, "blocked_locations"),  # as `filters` reads the saved job: its location is in the description
    ({"description": BRIDGER}, True, "remote_regions"),  # the description says Perth, Australia: one reason is enough
    ({"description": "About\nBridger creates LiDAR sensors.\nThis position is based in Perth, Australia\n"}, False, "blocked_locations"),
])
def test_a_blocked_location_wins_over_a_region_of_yours_in_the_title(job, only_regions, hit):
    from jobfarming.search.filters import passes_filters
    job = {"company": "Bridger Photonics", "role": "Program Manager (APAC)",
           "url": "https://himalayas.app/companies/bridger-photonics-inc/jobs/program-manager-apac", **job}

    _, hits = passes_filters(job, preferences(remote_regions=["Worldwide", "Anywhere", "Pakistan", "EMEA", "APAC", "Asia"],
                                              only_remote_regions=only_regions, blocked_locations=["Australia"]))

    assert [h.preference for h in hits] == [hit]


@pytest.mark.parametrize("role, blocked", [
    ("Engineer (US/EMEA)", False),  # a region of yours is named too
    ("Engineer (US/UK)", False),  # not every place it names is blocked
    ("Engineer (US)", True),
])
def test_a_title_is_blocked_only_when_every_place_it_names_is_and_none_is_yours(role, blocked):
    from jobfarming.search.filters import passes_filters
    job = {"company": "Globex", "role": role, "description": "", "location": None}

    _, hits = passes_filters(job, preferences(remote_regions=["EMEA"], blocked_locations=["US"]))

    assert [h.preference for h in hits] == (["blocked_locations"] if blocked else [])


@pytest.mark.parametrize("sentence, says", [
    ("Candidates must be located in compatible timezones.", None),
    ("You must be based in commuting distance of an office.", None),
    ("You must be based in reasonable proximity to the team.", None),
    ("You must be based in germany.", "must be based in germany"),  # your lists name Germany
    ("You must be based in latin america.", "must be based in latin america"),  # an area jobfarming knows
])
def test_a_lowercase_place_counts_only_when_it_is_an_area_jobfarming_or_your_lists_know(sentence, says):
    from jobfarming.search.filters import passes_filters
    job = {"company": "Globex", "role": "Product Manager", "location": "Anywhere",
           "description": f"Location (as Remotive gives it, often too broad): Anywhere\n\n{sentence}"}

    _, hits = passes_filters(job, preferences(remote_regions=["Portugal"], only_remote_regions=True, blocked_locations=["Germany"]))

    assert [h.job_says for h in hits] == ([says] if says else [])


@pytest.mark.parametrize("description, says", [
    ("Location: Remote - United States, Canada, Mexico or Brazil only", ["Location: Remote - United States, Canada, Mexico or Brazil only"]),
    ("Location: This position can be based anywhere in the US. We are remote-first.", ["can be based anywhere in the US"]),
])
def test_a_location_label_is_a_list_of_places_however_long_unless_it_reads_as_a_sentence(description, says):
    from jobfarming.search.filters import passes_filters
    job = {"company": "Globex", "role": "Product Manager", "location": "Anywhere",
           "description": "Location (as Remotive gives it, often too broad): Anywhere\n\n" + description}

    _, hits = passes_filters(job, preferences(remote_regions=["Pakistan", "EMEA"], only_remote_regions=True))

    assert [h.job_says for h in hits] == says


@pytest.mark.parametrize("role, says", [
    ("Engineer - US/EMEA", "US; EMEA"),
    ("Engineer (EMEA only)", "EMEA"),
    ("Engineer (Remote - EMEA)", "EMEA"),
    ("Engineer, UK Payments", None),
])
def test_the_region_codes_a_title_ends_with_or_holds_in_brackets_are_quoted(role, says):
    from jobfarming.search.filters import passes_filters
    job = {"company": "Globex", "role": role, "description": "", "location": None}

    _, hits = passes_filters(job, preferences(remote_regions=["Pakistan"], only_remote_regions=True))

    assert [h.job_says for h in hits] == ([says] if says else [])


def test_a_feed_jobs_location_line_in_its_first_lines_is_its_location():
    from jobfarming.search.filters import passes_filters
    job = {"company": "Bridger Photonics", "role": "Program Manager (APAC)",
           "url": "https://himalayas.app/companies/bridger-photonics-inc/jobs/program-manager-apac",
           "description": "Program Manager (APAC)\nBridger Photonics, Inc.\nLocation: Australia\n\nAbout\nBridger creates LiDAR sensors.\n"}

    _, hits = passes_filters(job, preferences(remote_regions=["Pakistan"], only_remote_regions=True))

    assert [(h.preference, h.job_says) for h in hits] == [("remote_regions", "Australia")]


def test_a_board_postings_own_location_wins_over_a_location_line_in_its_description():
    from jobfarming.search.filters import passes_filters
    job = {"company": "Globex", "role": "Product Manager", "location": "Lahore, Pakistan",
           "url": "https://job-boards.greenhouse.io/globex/jobs/1", "description": "We are hiring.\nLocation: Germany\n\nAbout us."}

    _, hits = passes_filters(job, preferences(remote_regions=["Pakistan"], only_remote_regions=True, blocked_locations=["Germany"]))

    assert hits == []


def test_a_location_naming_another_name_of_your_region_passes():
    from jobfarming.search.filters import passes_filters
    job = {"company": "Globex", "role": "Product Manager", "description": "", "location": "Remote, UK"}

    assert passes_filters(job, preferences(remote_regions=["Great Britain"], only_remote_regions=True))[1] == []


@pytest.mark.parametrize("description, says", [
    ("Location: St. Louis, MO", ["Location: St. Louis, MO"]),
    ("Location: Ft. Worth, TX", ["Location: Ft. Worth, TX"]),
    ("Location: Our distributed team collaborates with offices in Berlin and London", []),
    ("Locations: Work with us from anywhere", []),
])
def test_a_location_label_reads_as_places_only_when_it_lists_places(description, says):
    from jobfarming.search.filters import passes_filters
    job = {"company": "Globex", "role": "Product Manager", "location": "Anywhere",
           "description": "Location (as Remotive gives it, often too broad): Anywhere\n\n" + description}

    _, hits = passes_filters(job, preferences(remote_regions=["Pakistan", "EMEA"], only_remote_regions=True))

    assert [h.job_says for h in hits] == says


def test_us_in_lowercase_is_a_word_even_when_your_regions_name_the_us():
    from jobfarming.search.filters import passes_filters
    job = {"company": "Globex", "role": "Product Manager", "location": "Anywhere",
           "description": "Location (as Remotive gives it, often too broad): Anywhere\n\nYou must be based in us time."}

    _, hits = passes_filters(job, preferences(remote_regions=["Pakistan"], blocked_locations=["US"], only_remote_regions=True))

    assert hits == []


def test_a_blocked_place_written_in_lowercase_rules_the_job_out():
    from jobfarming.search.filters import passes_filters
    job = {"company": "Globex", "role": "Product Manager", "location": None,
           "description": "About us.\n\nYou must be based in germany.\n"}

    _, hits = passes_filters(job, preferences(blocked_locations=["Germany"]))

    assert [h.preference for h in hits] == ["blocked_locations"]


def test_a_blocked_code_in_the_title_is_let_through_by_another_name_of_your_region():
    from jobfarming.search.filters import passes_filters
    job = {"company": "Globex", "role": "Engineer (UK)", "description": "", "location": None}

    assert passes_filters(job, preferences(blocked_locations=["UK"], remote_regions=["Great Britain"]))[1] == []


def test_a_feed_jobs_location_line_in_its_first_lines_wins_over_the_feeds_anywhere():
    from jobfarming.search.filters import passes_filters
    job = {"company": "Bridger Photonics", "role": "Program Manager (APAC)", "location": "Anywhere",
           "url": "https://remotive.com/remote-jobs/project-management/program-manager-apac-1",
           "description": "Program Manager (APAC)\nBridger Photonics, Inc.\nLocation: Australia\n\nAbout\nBridger creates LiDAR sensors.\n"}

    _, hits = passes_filters(job, preferences(remote_regions=["Pakistan"], only_remote_regions=True))

    assert [(h.preference, h.job_says) for h in hits] == [("remote_regions", "Australia")]


def test_a_feed_description_naming_your_region_in_lowercase_in_one_of_its_statements_passes():
    from jobfarming.search.filters import passes_filters
    job = {"company": "Globex", "role": "Product Manager", "location": "Anywhere",
           "url": "https://remotive.com/remote-jobs/product/product-manager-1",
           "description": "You must be based in Berlin.\nYou must be based in portugal."}

    assert passes_filters(job, preferences(remote_regions=["Portugal"], only_remote_regions=True))[1] == []


@pytest.mark.parametrize("description, says", [
    ("Location: The role is based in Berlin", ["role is based in Berlin"]),  # a sentence, read for what it says
    ("Location: Applicants may be hired in Berlin", []),  # a sentence that says nothing the filters read
    ("Location: Remote within Europe. Berlin office optional", ["Location: Remote within Europe. Berlin office optional"]),
    ("Location: Berlin, Germany. Office optional", ["Location: Berlin, Germany. Office optional"]),  # places, then a note
])
def test_a_location_label_is_read_as_places_when_it_names_them_and_as_a_sentence_otherwise(description, says):
    from jobfarming.search.filters import passes_filters
    job = {"company": "Globex", "role": "Product Manager", "location": "Anywhere",
           "description": "Location (as Remotive gives it, often too broad): Anywhere\n\n" + description}

    _, hits = passes_filters(job, preferences(remote_regions=["Pakistan"], only_remote_regions=True))

    assert [h.job_says for h in hits] == says

