import re
import stat
from datetime import date

import pytest
from ruamel.yaml import YAML

from jobfarming.jobs import (
    JobError,
    add_job,
    fill_description,
    find_job,
    link_index,
    list_jobs,
    load_job,
    record_check,
    record_output,
    set_status,
)

DESCRIPTION = "Senior Backend Engineer at Acme Corp\r\n\r\nWe need 5+ years of Python, café-style.\n"


def test_adding_a_job_creates_a_folder_named_from_company_and_role(tmp_path):
    job = add_job(tmp_path, "Acme Corp", "Senior Backend Engineer", DESCRIPTION, today=date(2026, 12, 8))

    assert job.created
    assert job.folder == tmp_path / "data" / "jobs" / "acme-corp-senior-backend-engineer"
    assert (job.folder / "description.txt").read_bytes() == DESCRIPTION.encode()
    state = YAML(typ="safe").load((job.folder / "state.yaml").read_text(encoding="utf-8"))
    assert state == {"company": "Acme Corp", "role": "Senior Backend Engineer", "added": "2026-12-08", "outputs": []}


def test_adding_the_same_job_again_reuses_its_folder_and_keeps_what_is_there(tmp_path):
    first = add_job(tmp_path, "Acme Corp", "Senior Backend Engineer", DESCRIPTION, today=date(2026, 12, 8))
    (first.folder / "fit.json").write_text("{}", encoding="utf-8")
    state_before = (first.folder / "state.yaml").read_bytes()

    again = add_job(tmp_path, "ACME corp", "Senior Backend Engineer!", "a re-pasted, slightly different text", today=date(2026, 12, 9))

    assert (again.folder, again.created) == (first.folder, False)
    assert (again.folder / "description.txt").read_bytes() == DESCRIPTION.encode()
    assert (again.folder / "state.yaml").read_bytes() == state_before
    assert (again.folder / "fit.json").exists()
    assert [p.name for p in (tmp_path / "data" / "jobs").iterdir()] == ["acme-corp-senior-backend-engineer"]


def test_accents_and_symbols_make_a_readable_folder_name_and_a_name_with_no_letters_is_refused(tmp_path):
    job = add_job(tmp_path, "Société Générale", "Data Scientist (m/w/d)", DESCRIPTION)

    assert job.slug == "societe-generale-data-scientist-m-w-d"
    with pytest.raises(JobError, match="Latin letters"):
        add_job(tmp_path, "株式会社", "エンジニア", DESCRIPTION)


def test_recording_an_output_lists_it_once_in_the_state_file(tmp_path):
    job = add_job(tmp_path, "Acme Corp", "Senior Backend Engineer", DESCRIPTION, today=date(2026, 12, 8))

    record_output(job.folder, "fit-report")
    record_output(job.folder, "fit-report")

    state = YAML(typ="safe").load((job.folder / "state.yaml").read_text(encoding="utf-8"))
    assert state["outputs"] == ["fit-report"]
    assert state["added"] == "2026-12-08"


def test_a_different_job_with_the_same_folder_name_gets_its_own_folder(tmp_path):
    cpp = add_job(tmp_path, "Acme", "C++ Developer", DESCRIPTION)
    csharp = add_job(tmp_path, "Acme", "C# Developer", "We need C#.\n")
    again = add_job(tmp_path, "acme", "C# developer.", "We need C#!\n")

    assert (cpp.slug, csharp.slug) == ("acme-c-developer", "acme-c-developer-2")
    assert (again.folder, again.created) == (csharp.folder, False)
    assert (cpp.folder / "description.txt").read_bytes() == DESCRIPTION.encode()


def test_a_half_saved_job_is_finished_but_a_half_saved_other_job_is_left_alone(tmp_path):
    jobs = tmp_path / "data" / "jobs"
    (jobs / "acme-corp-senior-backend-engineer").mkdir(parents=True)
    (jobs / "acme-corp-senior-backend-engineer" / "description.txt").write_bytes(DESCRIPTION.encode())
    (jobs / "acme-c-developer").mkdir()
    (jobs / "acme-c-developer" / "description.txt").write_bytes(b"We need C#.")

    same = add_job(tmp_path, "Acme Corp", "Senior Backend Engineer", DESCRIPTION)
    other = add_job(tmp_path, "Acme", "C++ Developer", "We need C++.")

    assert (same.slug, same.created) == ("acme-corp-senior-backend-engineer", True)
    assert (same.folder / "state.yaml").exists()
    assert other.slug == "acme-c-developer-2"
    assert (jobs / "acme-c-developer" / "description.txt").read_bytes() == b"We need C#."
    assert not (jobs / "acme-c-developer" / "state.yaml").exists()


def test_a_broken_state_file_is_reported_with_its_fix_and_a_missing_outputs_list_is_started(tmp_path):
    job = add_job(tmp_path, "Acme Corp", "Senior Backend Engineer", DESCRIPTION)
    (job.folder / "state.yaml").write_text("company: Acme Corp\nrole: Engineer\n", encoding="utf-8")
    record_output(job.folder, "fit-report")
    assert YAML(typ="safe").load((job.folder / "state.yaml").read_text(encoding="utf-8"))["outputs"] == ["fit-report"]

    (job.folder / "state.yaml").write_text("company: [unclosed\n", encoding="utf-8")
    with pytest.raises(JobError, match="Your documents in the folder are fine"):
        record_output(job.folder, "fit-report")


def test_a_blank_company_or_role_or_one_with_no_latin_letters_is_refused(tmp_path):
    for company, role, says in [
        ("  ", "Data Engineer", "Give the company"),
        ("Acme Corp", "", "Give the role"),
        ("株式会社", "Data Engineer", "Latin letters"),
        ("Acme Corp", "エンジニア", "Latin letters"),
    ]:
        with pytest.raises(JobError, match=says):
            add_job(tmp_path, company, role, DESCRIPTION)
    assert not (tmp_path / "data" / "jobs").exists()


def test_a_state_file_without_its_company_or_role_is_reported_and_a_blank_outputs_list_is_started(tmp_path):
    job = add_job(tmp_path, "Acme Corp", "Senior Backend Engineer", DESCRIPTION)
    (job.folder / "state.yaml").write_text("company: Acme Corp\nrole: Engineer\noutputs:\n", encoding="utf-8")
    record_output(job.folder, "fit-report")
    assert load_job(job.folder)["outputs"] == ["fit-report"]

    (job.folder / "state.yaml").write_text("role: Engineer\noutputs: []\n", encoding="utf-8")
    with pytest.raises(JobError, match="company"):
        load_job(job.folder)


def test_a_job_added_from_a_link_keeps_the_link_in_its_state_file(tmp_path):
    url = "https://job-boards.greenhouse.io/acme/jobs/123"

    job = add_job(tmp_path, "Acme Corp", "Senior Backend Engineer", DESCRIPTION, today=date(2026, 12, 8), url=url)

    assert load_job(job.folder)["url"] == url
    record_output(job.folder, "fit-report")
    assert load_job(job.folder)["url"] == url


def test_a_long_link_stays_on_one_line_in_the_state_file(tmp_path):
    url = "https://jobs.example-careers.com/en-us/positions/" + "senior-backend-engineer-platform-" * 4 + "12345?gh_src=x"

    job = add_job(tmp_path, "Acme Corp", "Senior Backend Engineer", DESCRIPTION, url=url)

    assert f"url: {url}\n" in (job.folder / "state.yaml").read_text(encoding="utf-8")


def test_two_postings_with_the_same_title_are_two_jobs_but_one_posting_is_one_job_however_its_link_is_written(tmp_path):
    london = add_job(tmp_path, "Acme", "Engineer", "London.\n", url="https://job-boards.greenhouse.io/acme/jobs/111")
    berlin = add_job(tmp_path, "Acme", "Engineer", "Berlin.\n", url="https://boards.greenhouse.io/acme/jobs/222?gh_src=x")
    london_again = add_job(tmp_path, "Acme", "Engineer (London)", "again\n", url="http://boards.greenhouse.io/acme/jobs/111/")
    berlin_again = add_job(tmp_path, "Acme", "Engineer", "again\n", url="https://acme.com/careers?gh_jid=222")
    pasted = add_job(tmp_path, "Acme", "Engineer", "pasted, no link\n")

    assert (london.slug, berlin.slug) == ("acme-engineer", "acme-engineer-2")
    assert (london_again.folder, london_again.created) == (london.folder, False)
    assert (berlin_again.folder, berlin_again.created) == (berlin.folder, False)
    assert (pasted.folder, pasted.created) == (london.folder, False)  # no link is unknown, never a different posting


def test_a_guessed_link_only_fills_a_job_with_the_same_company_and_role_and_never_makes_a_second(tmp_path):
    london = add_job(tmp_path, "Acme", "Engineer", "London.\n", url="https://job-boards.greenhouse.io/acme/jobs/111")
    plain = add_job(tmp_path, "Globex", "Engineer", "Text.\n")

    guessed = add_job(tmp_path, "Acme", "Engineer", "", url="https://jobicy.com/jobs/222-engineer", link_guessed=True)
    filled = add_job(tmp_path, "Globex", "Engineer", "", url="https://jobicy.com/jobs/333-engineer", link_guessed=True)

    assert (guessed.folder, guessed.created, guessed.link_added) == (london.folder, False, False)
    assert load_job(london.folder)["url"] == "https://job-boards.greenhouse.io/acme/jobs/111"
    assert (filled.folder, filled.link_added) == (plain.folder, True)
    assert load_job(plain.folder)["url"] == "https://jobicy.com/jobs/333-engineer"
    assert sorted(p.name for p in (tmp_path / "data" / "jobs").iterdir()) == ["acme-engineer", "globex-engineer"]


def test_a_job_saved_with_no_posting_text_gains_it_and_text_already_there_is_never_replaced(tmp_path):
    empty = add_job(tmp_path, "Acme", "Engineer", "")
    pasted = add_job(tmp_path, "Globex", "Engineer", "Pasted.\n")

    assert fill_description(empty.folder, "The posting.\n") and not fill_description(empty.folder, "Another.\n")
    assert not fill_description(pasted.folder, "The posting.\n")
    assert (empty.folder / "description.txt").read_text(encoding="utf-8") == "The posting.\n"
    assert (pasted.folder / "description.txt").read_text(encoding="utf-8") == "Pasted.\n"


def test_a_read_only_empty_description_is_never_replaced(tmp_path):
    empty = add_job(tmp_path, "Acme", "Engineer", "")
    path = empty.folder / "description.txt"
    path.chmod(stat.S_IREAD)
    try:
        with pytest.raises(PermissionError, match="read-only"):
            fill_description(empty.folder, "The posting.\n")
        assert path.read_bytes() == b""
    finally:
        path.chmod(stat.S_IREAD | stat.S_IWRITE)


def test_add_job_with_a_link_index_reuses_the_same_job_as_without_one(tmp_path):
    link = "https://job-boards.greenhouse.io/acme/jobs/111"
    first = add_job(tmp_path, "Acme", "Engineer", "one\n", url=link)
    second = add_job(tmp_path, "Acme", "Engineer, again", "two\n")
    set_status(second.folder, "Applied")
    (second.folder / "state.yaml").write_text((second.folder / "state.yaml").read_text(encoding="utf-8") + f"url: {link}\n",
                                              encoding="utf-8")  # two jobs saved with one link, as before the fixes
    assert {first.slug, second.slug} == {"acme-engineer", "acme-engineer-again"}

    without = add_job(tmp_path, "Acme", "Engineer", "three\n", url=link)
    with_index = add_job(tmp_path, "Acme", "Engineer", "three\n", url=link, links=link_index(tmp_path))

    assert (with_index.folder, with_index.created) == (without.folder, False)


def test_lever_and_ashby_postings_are_told_apart_by_their_ids(tmp_path):
    lever = "https://jobs.lever.co/acme/6ed76ce8-4156-4b60-b120-403538bd66cd"
    first = add_job(tmp_path, "Acme", "Engineer", "one\n", url=lever)
    other = add_job(tmp_path, "Acme", "Engineer", "two\n", url="https://jobs.lever.co/acme/7458d4e9-da2e-47bd-98cb-adfda43d42b2")
    applied = add_job(tmp_path, "Acme", "Engineer", "again\n", url=lever.upper().replace("HTTPS://JOBS.LEVER.CO", "jobs.lever.co") + "/apply")
    ashby = add_job(tmp_path, "Acme", "Engineer", "three\n", url="https://jobs.ashbyhq.com/acme/6ed76ce8-4156-4b60-b120-403538bd66cd/application")

    assert other.folder != first.folder and ashby.folder not in (first.folder, other.folder)
    assert (applied.folder, applied.created) == (first.folder, False)


def test_checking_a_job_adds_only_whether_it_is_open_and_when_keeping_every_other_line(tmp_path):
    job = add_job(tmp_path, "Acme", "Engineer", DESCRIPTION, today=date(2026, 12, 8), url="https://jobs.lever.co/acme/1")
    state_file = job.folder / "state.yaml"
    state_file.write_text("# my note about this job\n" + state_file.read_text(encoding="utf-8") + "salary_asked: 90k  # from the call\n",
                          encoding="utf-8")
    before = state_file.read_text(encoding="utf-8")

    record_check(job.folder, False, today=date(2026, 12, 15))
    record_check(job.folder, True, today=date(2026, 12, 16))

    after = state_file.read_text(encoding="utf-8")
    assert after == before + "open: true\nchecked: '2026-12-16'\n"
    assert (load_job(job.folder)["open"], load_job(job.folder)["checked"]) == (True, "2026-12-16")


def test_a_job_saved_before_open_checks_still_loads_without_them(tmp_path):
    folder = tmp_path / "data" / "jobs" / "acme-engineer"
    folder.mkdir(parents=True)
    (folder / "state.yaml").write_text("company: Acme\nrole: Engineer\nadded: '2026-12-01'\noutputs: []\n", encoding="utf-8")

    state = load_job(folder)

    assert "open" not in state and "checked" not in state


def test_a_state_file_with_a_date_that_does_not_exist_is_reported_with_its_fix(tmp_path):
    job = add_job(tmp_path, "Acme", "Engineer", DESCRIPTION)
    (job.folder / "state.yaml").write_text("company: Acme\nrole: Engineer\nchecked: 2026-13-45\n", encoding="utf-8")

    with pytest.raises(JobError, match=r"state.yaml has a date that doesn't exist .*Write dates as 2026-12-15"):
        load_job(job.folder)


def test_a_job_folder_that_does_not_exist_is_reported_with_the_saved_jobs(tmp_path):
    add_job(tmp_path, "Acme", "Engineer", DESCRIPTION)

    with pytest.raises(JobError, match=r"There's no saved job in .*acme-eng.*The closest are:\n  acme-engineer$"):
        load_job(tmp_path / "data" / "jobs" / "acme-eng")


def test_setting_a_status_adds_a_dated_history_entry_and_keeps_every_other_line(tmp_path):
    job = add_job(tmp_path, "Acme Corp", "Senior Backend Engineer", DESCRIPTION, today=date(2026, 12, 8))
    path = job.folder / "state.yaml"
    path.write_text("# my notes\n" + path.read_text(encoding="utf-8") + "salary: 90k  # asked for\n", encoding="utf-8")
    before = path.read_text(encoding="utf-8")

    set_status(job.folder, "applied", today=date(2026, 12, 10))
    set_status(job.folder, "Interview", note="Recruiter call with Jane", today=date(2026, 12, 14))

    after = path.read_text(encoding="utf-8")
    assert after.startswith(before)
    state = YAML(typ="safe").load(after)
    assert state["status"] == "Interview"
    assert state["history"] == [
        {"date": "2026-12-10", "status": "Applied"},
        {"date": "2026-12-14", "status": "Interview", "note": "Recruiter call with Jane"},
    ]


def test_an_unknown_status_or_a_broken_history_fails_with_its_fix_and_changes_nothing(tmp_path):
    job = add_job(tmp_path, "Acme Corp", "Senior Backend Engineer", DESCRIPTION)
    path = job.folder / "state.yaml"
    before = path.read_bytes()

    with pytest.raises(JobError, match="`Ghosted` isn't a status. Use one of: Evaluated, Applied, Responded, Assessment, Interview, Offer, Hired, Rejected, Discarded."):
        set_status(job.folder, "Ghosted")
    assert path.read_bytes() == before

    path.write_text(path.read_text(encoding="utf-8") + "history: applied last week\n", encoding="utf-8")
    before = path.read_bytes()
    with pytest.raises(JobError, match="`history` should be a list"):
        set_status(job.folder, "Applied")
    assert path.read_bytes() == before


def test_the_job_list_has_every_job_and_works_out_a_status_for_old_ones_without_writing_it(tmp_path):
    applied = add_job(tmp_path, "Acme Corp", "Backend Engineer", DESCRIPTION, today=date(2026, 12, 1))
    set_status(applied.folder, "Applied", today=date(2026, 12, 5))
    old = add_job(tmp_path, "Globex", "Data Engineer", DESCRIPTION, today=date(2026, 11, 20))
    (old.folder / "fit.json").write_text('{"verdict": "Go"}', encoding="utf-8")
    record_output(old.folder, "fit-report")
    fresh = add_job(tmp_path, "Initech", "Developer", DESCRIPTION, today=date(2026, 12, 9))
    (fresh.folder / "fit.json").write_text('{"verdict": "Skip"}', encoding="utf-8")  # not checked yet: no verdict
    broken = tmp_path / "data" / "jobs" / "umbrella-chemist"
    broken.mkdir()
    (broken / "state.yaml").write_text("company: [unclosed\n", encoding="utf-8")
    states = {p: p.read_bytes() for p in (tmp_path / "data" / "jobs").glob("*/state.yaml")}

    rows = {row.slug: row for row in list_jobs(tmp_path)}

    assert list(rows) == ["acme-corp-backend-engineer", "globex-data-engineer", "initech-developer", "umbrella-chemist"]
    a, g, i, u = rows.values()
    assert (a.company, a.role, a.verdict, a.status, a.changed) == ("Acme Corp", "Backend Engineer", None, "Applied", "2026-12-05")
    assert (g.verdict, g.status, g.changed) == ("Go", "Evaluated", "2026-11-20")
    assert (i.verdict, i.status, i.changed) == (None, None, "2026-12-09")
    assert u.problem.endswith("Your documents in the folder are fine.") and u.status is None
    assert {p: p.read_bytes() for p in states} == states


def test_a_second_status_keeps_the_comments_and_lines_written_below_the_history(tmp_path):
    job = add_job(tmp_path, "Acme Corp", "Backend Engineer", DESCRIPTION, today=date(2026, 12, 1))
    set_status(job.folder, "Applied", today=date(2026, 12, 5))
    path = job.folder / "state.yaml"
    path.write_text(path.read_text(encoding="utf-8") + "# salary notes\nsalary: 90k\n", encoding="utf-8")

    set_status(job.folder, "Interview", today=date(2026, 12, 9))

    text = path.read_text(encoding="utf-8")
    assert text.endswith("  status: Interview\n# salary notes\nsalary: 90k\n")


def test_an_inline_comment_stays_on_its_line_and_a_note_of_several_lines_is_kept_as_written(tmp_path):
    job = add_job(tmp_path, "Acme Corp", "Backend Engineer", DESCRIPTION)
    path = job.folder / "state.yaml"
    path.write_text(path.read_text(encoding="utf-8") + "history:\n- date: 2026-12-01\n  status: Applied  # by email\n# end of history\n",
                    encoding="utf-8")

    set_status(job.folder, "Interview", note="Call with Sam.\nNext: a take-home task.\n", today=date(2026, 12, 9))

    text = path.read_text(encoding="utf-8")
    assert "  status: Applied  # by email\n- date: '2026-12-09'\n" in text
    assert "  note: |-\n    Call with Sam.\n    Next: a take-home task.\n# end of history\n" in text
    assert load_job(job.folder)["history"][-1]["note"] == "Call with Sam.\nNext: a take-home task."


@pytest.mark.parametrize("lines, problem", [
    ("status: Aplied\n", "`status: Aplied` isn't a status. Use one of: Evaluated, Applied,"),
    ("history:\n- date: last tuesday\n  status: Applied\n", "Write dates as 2026-12-15"),
    ("history:\n- date: 2026-12-01\n  status: Sent\n", "`status: Sent` isn't a status. Use one of: Evaluated, Applied,"),
    ("history:\n- applied on monday\n", "each entry in `history` should have a date and a status"),
])
def test_a_hand_edited_status_or_history_that_cant_be_used_fails_with_its_fix_and_the_list_says_so(tmp_path, lines, problem):
    job = add_job(tmp_path, "Acme Corp", "Backend Engineer", DESCRIPTION)
    path = job.folder / "state.yaml"
    path.write_text(path.read_text(encoding="utf-8") + lines, encoding="utf-8")
    before = path.read_bytes()

    with pytest.raises(JobError, match=re.escape(problem)):
        set_status(job.folder, "Applied")
    assert path.read_bytes() == before
    [row] = list_jobs(tmp_path)
    assert problem in row.problem and str(path) in row.problem


def test_a_status_written_by_hand_in_any_case_or_an_empty_history_line_is_fine(tmp_path):
    job = add_job(tmp_path, "Acme Corp", "Backend Engineer", DESCRIPTION, today=date(2026, 12, 1))
    path = job.folder / "state.yaml"
    path.write_text(path.read_text(encoding="utf-8") + "status: interview\nhistory:\n", encoding="utf-8")

    assert list_jobs(tmp_path)[0].status == "Interview"
    set_status(job.folder, "  offer ", note="   ", today=date(2026, 12, 10))
    assert load_job(job.folder)["history"] == [{"date": "2026-12-10", "status": "Offer"}]


def test_a_recorded_status_wins_over_evaluated_and_changed_is_the_day_the_shown_status_was_set(tmp_path):
    job = add_job(tmp_path, "Acme Corp", "Backend Engineer", DESCRIPTION, today=date(2026, 12, 1))
    (job.folder / "fit.json").write_text('{"verdict": "Go"}', encoding="utf-8")
    record_output(job.folder, "fit-report")
    set_status(job.folder, "Applied", today=date(2026, 12, 5))
    set_status(job.folder, "Interview", today=date(2026, 12, 12))
    set_status(job.folder, "Applied", note="sent the take-home", today=date(2026, 12, 14))

    [row] = list_jobs(tmp_path)
    assert (row.verdict, row.status, row.changed) == ("Go", "Applied", "2026-12-14")

    path = job.folder / "state.yaml"
    path.write_text(path.read_text(encoding="utf-8").replace("status: Applied\nhistory", "status: Offer\nhistory"), encoding="utf-8")
    assert (list_jobs(tmp_path)[0].status, list_jobs(tmp_path)[0].changed) == ("Offer", "2026-12-01")


def test_the_job_list_survives_a_fit_report_edited_after_its_check(tmp_path):
    for n, text in enumerate(["{not json", '{"verdict": 3}', '﻿{"verdict": "Go"}']):
        job = add_job(tmp_path, "Acme Corp", f"Engineer {n}", DESCRIPTION)
        (job.folder / "fit.json").write_text(text, encoding="utf-8")
        record_output(job.folder, "fit-report")

    assert [row.verdict for row in list_jobs(tmp_path)] == [None, None, "Go"]


def test_the_same_status_again_adds_nothing_unless_it_brings_a_note(tmp_path):
    job = add_job(tmp_path, "Acme Corp", "Backend Engineer", DESCRIPTION)
    assert set_status(job.folder, "Interview", today=date(2026, 12, 5)) == ("Interview", True)
    before = (job.folder / "state.yaml").read_bytes()

    assert set_status(job.folder, "interview", today=date(2026, 12, 6)) == ("Interview", False)
    assert (job.folder / "state.yaml").read_bytes() == before
    assert set_status(job.folder, "Interview", note="second round booked", today=date(2026, 12, 7)) == ("Interview", True)
    assert len(load_job(job.folder)["history"]) == 2


def test_a_state_file_that_cant_be_written_is_left_as_it_was_with_no_leftovers(tmp_path, monkeypatch):
    job = add_job(tmp_path, "Acme Corp", "Backend Engineer", DESCRIPTION)
    before = (job.folder / "state.yaml").read_bytes()

    def full_disk(*args):
        raise OSError(28, "No space left on device")
    monkeypatch.setattr("jobfarming.jobs.os.replace", full_disk)
    with pytest.raises(OSError):
        set_status(job.folder, "Applied")

    assert (job.folder / "state.yaml").read_bytes() == before
    assert sorted(p.name for p in job.folder.iterdir()) == ["description.txt", "state.yaml"]


@pytest.mark.parametrize("first, second, same", [
    ("https://careers.globex.com/#/jobs/1", "https://careers.globex.com/#/jobs/2", False),
    ("https://careers.globex.com/#!/jobs/1", "https://careers.globex.com/#!/jobs/1", True),
    ("https://careers.globex.com/vacancy?ref=101", "https://careers.globex.com/vacancy?ref=102", False),
    ("https://careers.globex.com/jobs/1?ref=linkedin&source=feed", "https://careers.globex.com/jobs/1#apply", True),
])
def test_two_links_name_the_same_posting_only_if_nothing_that_tells_jobs_apart_differs(tmp_path, first, second, same):
    add_job(tmp_path, "Globex", "Engineer", "One job.", url=first)

    other = add_job(tmp_path, "Globex", "Accountant", "Another job.", url=second)

    assert other.created is not same


def saved(root, *names):
    for company, role in names:
        add_job(root, company, role, DESCRIPTION)


@pytest.mark.parametrize("given, found", [("toptal", "toptal-senior-engineer"), ("Toptal Senior", "toptal-senior-engineer"),
                                          ("globex backend", "globex-backend-engineer"), ("acme-engineer", "acme-engineer")])
def test_a_job_is_found_by_the_start_of_its_name_or_by_its_words_when_only_one_job_has_them(tmp_path, given, found):
    saved(tmp_path, ("Toptal", "Senior Engineer"), ("Globex", "Backend Engineer"), ("Acme", "Engineer"), ("Acme", "Engineering Manager"))

    assert find_job(tmp_path, given).name == found


def test_a_name_several_jobs_start_with_lists_them_one_per_line(tmp_path):
    saved(tmp_path, ("Acme", "Engineer"), ("Acme", "Designer"), ("Globex", "Engineer"))

    with pytest.raises(JobError) as e:
        find_job(tmp_path, "acme")

    assert str(e.value) == ("`acme` could be 2 saved jobs. Give the whole name of the one you mean:\n"
                            "  acme-designer\n  acme-engineer")


def test_a_name_no_job_has_lists_only_the_closest_few_one_per_line(tmp_path):
    saved(tmp_path, *[(f"Company{n}", "Engineer") for n in range(8)], ("Toptal", "Senior Engineer"))

    with pytest.raises(JobError) as e:
        find_job(tmp_path, "toptol")

    assert str(e.value) == ("There's no saved job in `toptol`. Give the job's name or folder, like data/jobs/<company-role>. "
                            "The closest are:\n  toptal-senior-engineer")


def test_the_closest_jobs_are_at_most_3_best_first(tmp_path):
    saved(tmp_path, ("Globex", "Engineer"), ("Globe", "Engineer"), ("Glob", "Engineer"), ("Globexx", "Engineer"), ("Acme", "Engineer"))

    with pytest.raises(JobError) as e:
        find_job(tmp_path, "globox-engineer")

    assert str(e.value).split("The closest are:\n")[1].splitlines() == [
        "  globex-engineer", "  glob-engineer", "  globexx-engineer"]  # 4 are close: the best 3


def test_a_whole_name_wins_over_a_longer_name_it_starts_and_words_need_not_be_at_the_start(tmp_path):
    add_job(tmp_path, "Acme", "Engineer", DESCRIPTION, url="https://jobs.lever.co/acme/1")
    assert add_job(tmp_path, "Acme", "Engineer", DESCRIPTION, url="https://jobs.lever.co/acme/2").slug == "acme-engineer-2"
    saved(tmp_path, ("Globex", "Backend Engineer"))

    assert find_job(tmp_path, "acme-engineer").name == "acme-engineer"
    assert find_job(tmp_path, "backend engineer").name == "globex-backend-engineer"


def test_the_job_list_gives_the_score_career_ops_gave_a_job(tmp_path):
    job = add_job(tmp_path, "Acme", "Backend Engineer", "text\n")
    path = job.folder / "state.yaml"
    path.write_text(path.read_text(encoding="utf-8") + "career_ops_score: 4.2\n", encoding="utf-8")
    add_job(tmp_path, "Globex", "QA", "text\n")

    assert [row.score for row in list_jobs(tmp_path)] == [4.2, None]
