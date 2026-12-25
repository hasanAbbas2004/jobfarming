"""The one-time import of a career-ops search: `import_career_ops(root, path, today)`.

The career-ops folder is a made-up sample (tests/fixtures/career-ops/), copied into a temp folder for each test."""

import os
import shutil
import stat
from datetime import date
from pathlib import Path

import pytest

from jobfarming.career_ops import FILTER_FIELDS, CareerOpsError, import_career_ops
from jobfarming.jobs import add_job, jobs_folder, load_job, set_status

SAMPLE = Path(__file__).parent / "fixtures" / "career-ops"
TODAY = date(2026, 12, 17)


@pytest.fixture
def career_ops(tmp_path) -> Path:
    folder = tmp_path / "career-ops"
    shutil.copytree(SAMPLE, folder)
    return folder


FIXTURES = Path(__file__).parent / "fixtures"
BOARDS = {"ashbyhq": "scan/ashby-board.json", "greenhouse": "scan/greenhouse-board.json", "lever": "scan/lever-board.json",
          "gem.com": "systems/gem-board.json", "breezy": "systems/breezy-board.json"}


def answer_boards(url, *data, **limits):
    """A saved answer for each job system's board: the import reads a board before it tracks it."""
    name = next(name for host, name in BOARDS.items() if host in url)
    return 200, (FIXTURES / name).read_bytes()


def fake_boards(monkeypatch) -> None:
    """The network boundary: every board read by the import gets a saved answer, and nothing waits."""
    monkeypatch.setattr("jobfarming.search.fetch._urlopen", answer_boards)
    monkeypatch.setattr("jobfarming.career_ops.time.sleep", lambda seconds: None)


@pytest.fixture(autouse=True)
def boards(monkeypatch):
    fake_boards(monkeypatch)


@pytest.fixture
def root(tmp_path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    return repo


def state(root: Path, slug: str) -> dict:
    return load_job(jobs_folder(root) / slug)


def test_each_tracker_row_becomes_a_job_with_its_status(root, career_ops):
    import_career_ops(root, career_ops, today=TODAY)

    statuses = {slug: state(root, slug)["status"] for slug in (
        "acme-backend-engineer", "globex-data-engineer", "initech-platform-engineer", "umbrella-ml-engineer",
        "hooli-product-manager")}
    assert statuses == {
        "acme-backend-engineer": "Applied",
        "globex-data-engineer": "Discarded",  # career-ops' SKIP
        "initech-platform-engineer": "Interview",  # written **Interview** in the tracker
        "umbrella-ml-engineer": "Rejected",  # the Spanish alias Rechazado
        "hooli-product-manager": "Evaluated",  # not a career-ops status
    }
    assert state(root, "acme-backend-engineer")["company"] == "Acme"
    assert state(root, "acme-backend-engineer")["role"] == "Backend Engineer"


def description(root: Path, slug: str) -> str:
    return (jobs_folder(root) / slug / "description.txt").read_text(encoding="utf-8")


def test_a_job_takes_its_posting_text_from_its_report_or_the_saved_file_the_report_points_to(root, career_ops):
    import_career_ops(root, career_ops, today=TODAY)

    assert description(root, "acme-backend-engineer") == (
        "Backend Engineer at Acme\n\n## About the team\nWe build the APIs behind every Acme product.\n\n"
        "Requirements: Python, PostgreSQL.\n")
    assert description(root, "initech-platform-engineer") == (
        "Platform Engineer at Initech\n\nRun the platform every Initech team ships on. Kubernetes, Terraform.\n")


def history(root: Path, slug: str) -> list[dict]:
    return [dict(entry) for entry in state(root, slug)["history"]]


def test_a_job_with_status_changes_in_career_ops_ledger_gets_one_dated_entry_for_each(root, career_ops):
    import_career_ops(root, career_ops, today=TODAY)

    assert history(root, "initech-platform-engineer") == [
        {"date": "2026-11-03", "status": "Evaluated", "note": "Imported from career-ops (row 3, score 3.8/5)."},
        {"date": "2026-11-04", "status": "Applied"},
        {"date": "2026-11-10", "status": "Interview", "note": "first round booked"},
    ]
    assert state(root, "initech-platform-engineer")["added"] == "2026-11-03"


def test_a_job_with_no_status_changes_in_the_ledger_gets_one_entry_dated_from_the_tracker_with_its_notes(root, career_ops):
    import_career_ops(root, career_ops, today=TODAY)

    assert history(root, "globex-data-engineer") == [
        {"date": "2026-11-02", "status": "Discarded",
         "note": "Imported from career-ops (row 2, score 3.1/5). Its notes there: Geo blocker."},
    ]


def test_a_row_without_posting_text_is_imported_with_an_empty_description_and_a_note_saying_so(root, career_ops):
    report = import_career_ops(root, career_ops, today=TODAY)

    assert description(root, "umbrella-ml-engineer") == ""
    assert history(root, "umbrella-ml-engineer")[0]["note"] == (
        "Imported from career-ops (row 4). Its notes there: Backfilled rejection. "
        "No posting text was found there: paste it into description.txt before a fit report.")
    missing = {job.slug for job in report.imported if job.no_text}
    assert missing == {"umbrella-ml-engineer", "hooli-product-manager"}


UMBRELLA_JD = "ML Engineer at Umbrella\n\nTrain the models.\n"


def test_a_row_without_a_report_takes_its_posting_text_from_the_jds_file_its_notes_name(root, career_ops):
    (career_ops / "jds" / "umbrella-ml-engineer.txt").write_text(UMBRELLA_JD, encoding="utf-8")
    set_cell(career_ops, "| Backfilled rejection |", "| Remote; JD in jds/umbrella-ml-engineer.txt; applied with the general CV |")

    report = import_career_ops(root, career_ops, today=TODAY)

    assert description(root, "umbrella-ml-engineer") == UMBRELLA_JD
    assert {job.slug for job in report.imported if job.no_text} == {"hooli-product-manager"}


def test_a_reimport_fills_an_empty_description_from_the_jds_file_and_never_replaces_text(root, career_ops):
    import_career_ops(root, career_ops, today=TODAY)
    (jobs_folder(root) / "hooli-product-manager" / "description.txt").write_text("Pasted by me.\n", encoding="utf-8")
    (career_ops / "jds" / "umbrella-ml-engineer.txt").write_text(UMBRELLA_JD, encoding="utf-8")
    (career_ops / "jds" / "hooli.md").write_text("Another text.\n", encoding="utf-8")
    set_cell(career_ops, "| Backfilled rejection |", "| JD in jds/umbrella-ml-engineer.txt |")
    set_cell(career_ops, "| Thinking about it | ❌ | — |  |", "| Thinking about it | ❌ | — | JD in jds/hooli.md |")
    before = (jobs_folder(root) / "umbrella-ml-engineer" / "state.yaml").read_bytes()

    report = import_career_ops(root, career_ops, today=TODAY)

    assert description(root, "umbrella-ml-engineer") == UMBRELLA_JD
    assert description(root, "hooli-product-manager") == "Pasted by me.\n"
    assert report.texts_added == ["umbrella-ml-engineer"]
    assert (jobs_folder(root) / "umbrella-ml-engineer" / "state.yaml").read_bytes() == before


@pytest.mark.parametrize("notes", ["JD in jds/a.txt and jds/b.txt", "JD in jds/umbrella.pdf", "JD in jds/../../secret.txt"])
def test_notes_naming_two_jds_files_a_pdf_or_a_file_outside_career_ops_give_no_posting_text(root, career_ops, tmp_path, notes):
    for name in ("a.txt", "b.txt", "umbrella.pdf"):  # the PDF is text, so only its suffix rules it out
        (career_ops / "jds" / name).write_text("%PDF-1.4 A posting.\n" if name.endswith(".pdf") else "A posting.\n", encoding="utf-8")
    (tmp_path / "secret.txt").write_text("secret\n", encoding="utf-8")
    set_cell(career_ops, "| Backfilled rejection |", f"| {notes} |")

    import_career_ops(root, career_ops, today=TODAY)

    assert description(root, "umbrella-ml-engineer") == ""


def test_a_status_career_ops_does_not_have_is_imported_as_evaluated_and_kept_in_the_note(root, career_ops):
    report = import_career_ops(root, career_ops, today=TODAY)

    assert "Its status there was `Thinking about it`, so it was imported as Evaluated." in (
        history(root, "hooli-product-manager")[0]["note"])
    assert {job.slug: job.unknown_status for job in report.imported if job.unknown_status} == {
        "hooli-product-manager": "Thinking about it"}


def snapshot(root: Path) -> dict:
    return {path: path.read_bytes() for path in jobs_folder(root).rglob("*") if path.is_file()}


def test_a_second_import_creates_nothing_new_changes_nothing_and_says_why_each_row_was_skipped(root, career_ops):
    import_career_ops(root, career_ops, today=TODAY)
    before = snapshot(root)

    report = import_career_ops(root, career_ops, today=date(2026, 12, 18))

    assert report.imported == []
    assert [(job.row, job.reason) for job in report.skipped] == [
        ("1", "already saved as acme-backend-engineer"),
        ("2", "already saved as globex-data-engineer"),
        ("3", "already saved as initech-platform-engineer"),
        ("4", "already saved as umbrella-ml-engineer"),
        ("5", "already saved as hooli-product-manager"),
    ]
    assert snapshot(root) == before


def test_a_job_the_user_already_saved_keeps_its_own_files_as_they_are(root, career_ops):
    add_job(root, "Acme", "Backend Engineer", "The posting as the user saved it.\n", today=date(2026, 10, 1))
    before = snapshot(root)

    report = import_career_ops(root, career_ops, today=TODAY)

    assert [(job.row, job.reason) for job in report.skipped] == [(
        "1", "already saved as acme-backend-engineer, which has no status here but is Applied in career-ops: "
             "run `jobfarming status acme-backend-engineer Applied` to match")]
    after = {path: data for path, data in snapshot(root).items() if "acme" in path.parent.name}
    link = f"url: https://job-boards.greenhouse.io/acme/jobs/1001{os.linesep}career_ops_score: 4.2{os.linesep}".encode()  # it had
    # neither: the only change to it
    assert {path: after.get(path) for path in before} == {path: data + (link if path.name == "state.yaml" else b"")
                                                         for path, data in before.items()}  # career-ops' files are added
    assert {path.name for path in after.keys() - before.keys()} == {"career-ops-report.md"}


def test_a_job_keeps_the_posting_link_its_report_names(root, career_ops):
    import_career_ops(root, career_ops, today=TODAY)

    assert state(root, "acme-backend-engineer")["url"] == "https://job-boards.greenhouse.io/acme/jobs/1001"
    assert state(root, "initech-platform-engineer")["url"] == "https://jobs.lever.co/initech/3c1e2f4a-0000-4000-8000-000000000003"


def test_a_job_saved_from_the_same_posting_under_other_names_counts_as_already_saved(root, career_ops):
    add_job(root, "Acme Corp", "Senior Backend Engineer", "Text.\n", url="https://job-boards.greenhouse.io/acme/jobs/1001")

    report = import_career_ops(root, career_ops, today=TODAY)

    assert [(job.row, job.reason) for job in report.skipped] == [("1", "already saved as acme-corp-senior-backend-engineer, which has no status here but is Applied in career-ops: run `jobfarming status acme-corp-senior-backend-engineer Applied` to match")]
    assert not (jobs_folder(root) / "acme-backend-engineer").exists()


def test_an_older_career_ops_with_its_tracker_at_the_top_of_its_folder_is_read_too(root, career_ops):
    (career_ops / "data" / "applications.md").replace(career_ops / "applications.md")

    report = import_career_ops(root, career_ops, today=TODAY)

    assert len(report.imported) == 5


def test_a_folder_without_a_career_ops_tracker_says_where_it_looked(root, tmp_path):
    with pytest.raises(CareerOpsError) as raised:
        import_career_ops(root, tmp_path / "nowhere", today=TODAY)

    message = str(raised.value)
    assert "data/applications.md" in message
    assert "the folder career-ops is installed in" in message
    assert not jobs_folder(root).exists()


def test_a_tracker_without_its_header_row_says_so(root, career_ops):
    (career_ops / "data" / "applications.md").write_text("| 1 | Acme | Backend Engineer | Applied |\n", encoding="utf-8")

    with pytest.raises(CareerOpsError, match="header row"):
        import_career_ops(root, career_ops, today=TODAY)


def test_a_row_that_cant_be_saved_is_skipped_with_the_reason_and_the_rest_are_imported(root, career_ops):
    tracker = career_ops / "data" / "applications.md"
    tracker.write_text(tracker.read_text(encoding="utf-8") + "| 6 | 2026-11-06 |  | Analyst | 3.0/5 | Evaluated | ❌ | — |  |\n",
                       encoding="utf-8")

    report = import_career_ops(root, career_ops, today=TODAY)

    assert len(report.imported) == 5
    assert [(job.row, job.role, job.reason) for job in report.skipped] == [
        ("6", "Analyst", "it has no company, and a job needs one: add it in the tracker, then import again")]


def test_a_tracker_and_ledger_saved_with_a_byte_order_mark_are_read_as_usual(root, career_ops):
    for name in ("applications.md", "status-log.tsv"):
        path = career_ops / "data" / name
        path.write_text(path.read_text(encoding="utf-8"), encoding="utf-8-sig")

    report = import_career_ops(root, career_ops, today=TODAY)

    assert len(report.imported) == 5
    assert [entry["status"] for entry in history(root, "acme-backend-engineer")] == ["Evaluated", "Applied"]


def test_a_report_or_saved_posting_that_isnt_text_gives_a_job_with_no_posting_text_and_the_rest_import(root, career_ops):
    (career_ops / "reports" / "001-acme-2026-11-01.md").write_bytes("Café de l'équipe\n".encode("cp1252"))
    (career_ops / "jds" / "003-initech-platform-engineer.pdf").write_bytes(b"%PDF-1.7\n\xff\xfe binary")
    report_3 = career_ops / "reports" / "003-initech-2026-11-03.md"
    report_3.write_text(report_3.read_text(encoding="utf-8").replace(".txt for", ".pdf for"), encoding="utf-8")

    report = import_career_ops(root, career_ops, today=TODAY)

    assert len(report.imported) == 5
    assert {job.slug for job in report.imported if job.no_text} >= {"acme-backend-engineer", "initech-platform-engineer"}


def test_a_tracker_that_isnt_utf8_says_to_save_it_as_utf8(root, career_ops):
    tracker = career_ops / "data" / "applications.md"
    tracker.write_bytes(tracker.read_text(encoding="utf-8").replace("Geo blocker", "Géo").replace("✅", "y")
                        .replace("❌", "n").encode("cp1252"))

    with pytest.raises(CareerOpsError, match="UTF-8"):
        import_career_ops(root, career_ops, today=TODAY)


def add_row(career_ops: Path, row: str) -> None:
    tracker = career_ops / "data" / "applications.md"
    tracker.write_text(tracker.read_text(encoding="utf-8") + row + "\n", encoding="utf-8")


def add_report(career_ops: Path, name: str, url: str, text: str = "The posting.") -> None:
    (career_ops / "reports" / name).write_text(
        f"# Evaluation\n\n**URL:** {url}\n\n## Job Description (archived verbatim)\n\n{text}\n\n## Machine Summary\n",
        encoding="utf-8")


def test_two_rows_with_the_same_company_and_role_but_different_postings_are_two_jobs(root, career_ops):
    add_report(career_ops, "006-acme.md", "https://job-boards.greenhouse.io/acme/jobs/2002")
    add_row(career_ops, "| 6 | 2026-11-06 | Acme | Backend Engineer | 4.0/5 | Evaluated | ❌ | [006](../reports/006-acme.md) |  |")

    report = import_career_ops(root, career_ops, today=TODAY)

    assert report.skipped == []
    assert state(root, "acme-backend-engineer-2")["url"] == "https://job-boards.greenhouse.io/acme/jobs/2002"


def test_the_ledger_is_replayed_as_career_ops_does_oldest_first_with_its_retractions_and_corrections(root, career_ops):
    (career_ops / "data" / "status-log.tsv").write_text("".join(f"{line}\n" for line in [
        "3\t2026-11-10\tApplied\tInterview\tset-status\tfirst round booked",  # out of date order
        "3\t2026-11-04\tEvaluated\tApplied\tset-status\t",
        "3\t2026-11-12\tApplied\tInterview\tcorrection\t",  # the interview was booked on the 12th
        "1\t2026-11-03\tEvaluated\tApplied\tset-status\t",
        "1\t2026-11-05\tApplied\tOffer\tset-status\t",
        "1\t2026-11-06\t-\t-\tset-status\tmis-click",  # takes back the Offer
        "3\tnot-a-date\tApplied\tOffer\tset-status\t",
        "junk line",
        "3\t2026-11-13\tInterview\tWhatever\tset-status\t",
    ]), encoding="utf-8")

    import_career_ops(root, career_ops, today=TODAY)

    assert [(e["date"], e["status"], e.get("note")) for e in history(root, "initech-platform-engineer")] == [
        ("2026-11-03", "Evaluated", "Imported from career-ops (row 3, score 3.8/5)."),
        ("2026-11-04", "Applied", None),
        ("2026-11-12", "Interview", "first round booked"),
    ]
    assert [(e["date"], e["status"]) for e in history(root, "acme-backend-engineer")] == [
        ("2026-11-01", "Evaluated"), ("2026-11-03", "Applied")]


def set_cell(career_ops: Path, old: str, new: str) -> None:
    tracker = career_ops / "data" / "applications.md"
    text = tracker.read_text(encoding="utf-8")
    assert text.count(old) == 1
    tracker.write_text(text.replace(old, new), encoding="utf-8")


def test_a_tracker_status_the_ledger_doesnt_record_comes_last_dated_the_last_day_career_ops_records(root, career_ops):
    set_cell(career_ops, "| 4.2/5 | Applied |", "| 4.2/5 | Offer |")  # the ledger ends at Applied, on 2026-11-03

    import_career_ops(root, career_ops, today=TODAY)

    assert history(root, "acme-backend-engineer") == [
        {"date": "2026-11-01", "status": "Evaluated",
         "note": "Imported from career-ops (row 1, score 4.2/5). Its notes there: Referred by a former colleague."},
        {"date": "2026-11-03", "status": "Applied"},
        {"date": "2026-11-03", "status": "Offer",
         "note": "As in career-ops' tracker, whose log doesn't say when: this is the last day it records."},
    ]


def test_a_status_career_ops_does_not_have_keeps_the_last_one_its_ledger_records(root, career_ops):
    with (career_ops / "data" / "status-log.tsv").open("a", encoding="utf-8") as ledger:
        ledger.write("5\t2026-11-06\tEvaluated\tApplied\tset-status\t\n")

    report = import_career_ops(root, career_ops, today=TODAY)

    assert [(e["date"], e["status"]) for e in history(root, "hooli-product-manager")] == [
        ("2026-11-05", "Evaluated"), ("2026-11-06", "Applied")]
    assert "Its status there was `Thinking about it`, so it was imported as Applied, the last one its log records." in (
        history(root, "hooli-product-manager")[0]["note"])
    assert [(job.status, job.unknown_status) for job in report.imported if job.slug == "hooli-product-manager"] == [
        ("Applied", "Thinking about it")]


def test_an_import_stopped_by_a_failed_write_leaves_no_half_saved_job_so_a_second_import_completes_it(
        root, career_ops, monkeypatch):
    import jobfarming.jobs

    real_replace, writes = jobfarming.jobs.os.replace, []

    def failing_replace(src, dst):  # the file system: Globex's status write fails, as a locked file would
        writes.append(dst)
        if len(writes) == 5:  # Acme: saved, Evaluated, Applied; Globex: saved, then this
            raise PermissionError(13, "the file is locked", str(dst))
        real_replace(src, dst)

    monkeypatch.setattr(jobfarming.jobs.os, "replace", failing_replace)
    with pytest.raises(PermissionError):
        import_career_ops(root, career_ops, today=TODAY)
    monkeypatch.setattr(jobfarming.jobs.os, "replace", real_replace)

    report = import_career_ops(root, career_ops, today=TODAY)

    assert [row.reason for row in report.skipped] == ["already saved as acme-backend-engineer"]  # saved whole before
    assert len(report.imported) == 4
    assert state(root, "globex-data-engineer")["status"] == "Discarded"


def test_giving_career_ops_data_folder_imports_from_the_folder_it_is_in(root, career_ops):
    report = import_career_ops(root, career_ops / "data", today=TODAY)

    assert [job.slug for job in report.imported if job.no_text] == ["umbrella-ml-engineer", "hooli-product-manager"]
    assert state(root, "acme-backend-engineer")["url"] == "https://job-boards.greenhouse.io/acme/jobs/1001"


def test_a_tracker_in_data_wins_over_an_old_one_left_at_the_top_of_the_folder(root, career_ops):
    (career_ops / "applications.md").write_text(
        "| # | Date | Company | Role | Score | Status |\n|---|---|---|---|---|---|\n| 1 | 2026-01-01 | Old | Gone | 1/5 | SKIP |\n",
        encoding="utf-8")

    report = import_career_ops(root, career_ops, today=TODAY)

    assert len(report.imported) == 5
    assert not (jobs_folder(root) / "old-gone").exists()


@pytest.mark.parametrize("link", ["../../secret.md", "{secret}", "//server/share/secret.md"])
def test_a_report_link_that_leads_outside_the_career_ops_folder_is_never_read(root, career_ops, tmp_path, link):
    secret = tmp_path / "secret.md"
    secret.write_text("## Job Description\n\nSECRET\n\n## Machine Summary\n", encoding="utf-8")
    set_cell(career_ops, "[001](../reports/001-acme-2026-11-01.md)", f"[001]({link.format(secret=secret.as_posix())})")

    report = import_career_ops(root, career_ops, today=TODAY)

    assert description(root, "acme-backend-engineer") == ""
    assert "acme-backend-engineer" in {job.slug for job in report.imported if job.no_text}


def test_a_pointer_to_the_saved_posting_may_follow_a_posted_line(root, career_ops):
    report_3 = career_ops / "reports" / "003-initech-2026-11-03.md"
    report_3.write_text(report_3.read_text(encoding="utf-8").replace("See jds/", "Posted: 2026-10-30\n\nSee jds/"),
                        encoding="utf-8")

    import_career_ops(root, career_ops, today=TODAY)

    assert description(root, "initech-platform-engineer").startswith("Platform Engineer at Initech\n")


def test_a_pointer_to_a_saved_posting_that_is_gone_gives_no_posting_text(root, career_ops):
    (career_ops / "jds" / "003-initech-platform-engineer.txt").unlink()

    report = import_career_ops(root, career_ops, today=TODAY)

    assert description(root, "initech-platform-engineer") == ""
    assert "initech-platform-engineer" in {job.slug for job in report.imported if job.no_text}


def test_a_posting_that_mentions_a_saved_file_is_kept_as_it_is(root, career_ops):
    add_report(career_ops, "006-vandelay.md", "(pasted)",
               "Importer at Vandelay.\nSee jds/other.txt for the full archive of our openings.")
    add_row(career_ops, "| 6 | 2026-11-06 | Vandelay | Importer | 3.0/5 | Applied | ❌ | [006](../reports/006-vandelay.md) |  |")

    import_career_ops(root, career_ops, today=TODAY)

    assert description(root, "vandelay-importer") == (
        "Importer at Vandelay.\nSee jds/other.txt for the full archive of our openings.\n")


def test_tracker_rows_are_read_as_career_ops_writes_them(root, career_ops):
    tracker = career_ops / "data" / "applications.md"
    tracker.write_text(tracker.read_text(encoding="utf-8").replace("|---|------|", "|:--|:----:|"), encoding="utf-8")
    add_row(career_ops, r"| **6** | 2026-11-06 | Vandelay | Importer \| Exporter | 3.0/5 | **Maybe** | ❌ | — | Call back! |")
    add_row(career_ops, "| 7 | 2026-11-07 | Kramerica | Intern | 2.0/5 | Applied |")  # its last cells left off
    add_row(career_ops, "|  | 2026-11-08 | Pendant | Editor | 2.0/5 | Applied | ❌ | — |  |")
    with (career_ops / "data" / "status-log.tsv").open("a", encoding="utf-8") as ledger:
        ledger.write("6\t2026-11-07\tEvaluated\tApplied\tset-status\t\n")

    report = import_career_ops(root, career_ops, today=TODAY)

    assert len(report.imported) == 8
    assert state(root, "vandelay-importer-exporter")["role"] == "Importer | Exporter"
    assert history(root, "vandelay-importer-exporter")[0]["note"] == (
        "Imported from career-ops (row 6, score 3.0/5). Its notes there: Call back! Its status there was `Maybe`, so "
        "it was imported as Applied, the last one its log records. No posting text was found there: paste it into "
        "description.txt before a fit report.")
    assert state(root, "kramerica-intern")["status"] == "Applied"
    assert history(root, "pendant-editor")[0]["note"].startswith("Imported from career-ops (score 2.0/5). No posting text")


def test_a_url_column_in_the_tracker_gives_the_job_its_link(root, career_ops):
    tracker = career_ops / "data" / "applications.md"
    lines = tracker.read_text(encoding="utf-8").splitlines()
    links = {"5": "https://jobs.lever.co/hooli/abc", "4": "(pasted)"}
    lines = [line + (" URL |" if line.startswith("| #") else " --- |" if line.startswith("|--")
                     else f" {links.get(line.split('|')[1].strip(), '')} |" if line.startswith("|") else "")
             for line in lines]
    tracker.write_text("\n".join(lines) + "\n", encoding="utf-8")

    import_career_ops(root, career_ops, today=TODAY)

    assert state(root, "hooli-product-manager")["url"] == "https://jobs.lever.co/hooli/abc"
    assert "url" not in state(root, "umbrella-ml-engineer")


def test_a_header_without_a_status_column_is_not_the_trackers_header(root, career_ops):
    (career_ops / "data" / "applications.md").write_text(
        "| # | Date | Company | Role |\n|---|---|---|---|\n| 1 | 2026-11-01 | Acme | Engineer |\n", encoding="utf-8")

    with pytest.raises(CareerOpsError, match="header row"):
        import_career_ops(root, career_ops, today=TODAY)


@pytest.mark.parametrize("company, role, reason", [
    ("Vandelay", "", "it has no role, and a job needs one"),
    ("株式会社", "Engineer", "Latin letters"),
])
def test_a_row_jobfarming_cant_name_a_job_from_is_skipped_with_the_fix(root, career_ops, company, role, reason):
    add_row(career_ops, f"| 6 | 2026-11-06 | {company} | {role} | 3.0/5 | Evaluated | ❌ | — |  |")

    report = import_career_ops(root, career_ops, today=TODAY)

    assert len(report.imported) == 5
    assert [row.row for row in report.skipped] == ["6"]
    assert reason in report.skipped[0].reason


def test_a_job_saved_with_another_status_says_how_to_match_career_ops(root, career_ops):
    from jobfarming.jobs import set_status

    set_status(add_job(root, "Globex", "Data Engineer", "Text.\n").folder, "Applied", today=TODAY)

    report = import_career_ops(root, career_ops, today=TODAY)

    assert [row.reason for row in report.skipped] == [
        "already saved as globex-data-engineer, which is Applied here but is Discarded in career-ops: "
        "run `jobfarming status globex-data-engineer Discarded` to match"]


def test_log_lines_with_a_status_career_ops_doesnt_have_are_left_out_before_its_undo_and_corrections(root, career_ops):
    (career_ops / "data" / "status-log.tsv").write_text("".join(f"{line}\n" for line in [
        "3\t2026-11-04\tEvaluated\tApplied\tset-status\t",
        "3\t2026-11-05\tApplied\tFoo\tset-status\t",  # career-ops drops it, so the undo below takes back Applied
        "3\t2026-11-06\tApplied\t-\tset-status\t",
        "1\t2026-11-03\tEvaluated\tApplied\tset-status\t",
        "1\t2026-11-04\tEvaluated\taplicado\tcorrection\t",  # Applied, written as career-ops' Spanish alias
    ]), encoding="utf-8")

    import_career_ops(root, career_ops, today=TODAY)

    assert [(e["date"], e["status"]) for e in history(root, "initech-platform-engineer")] == [("2026-11-03", "Interview")]
    assert [(e["date"], e["status"]) for e in history(root, "acme-backend-engineer")] == [
        ("2026-11-01", "Evaluated"), ("2026-11-04", "Applied")]


def test_a_failed_import_into_a_folder_the_user_already_had_keeps_their_files(root, career_ops, monkeypatch):
    import jobfarming.jobs

    folder = jobs_folder(root) / "acme-backend-engineer"
    folder.mkdir(parents=True)
    (folder / "notes.md").write_text("My notes.\n", encoding="utf-8")
    real_replace = jobfarming.jobs.os.replace

    def locked(src, dst):  # the file system: Acme's first status write fails, as a locked file would
        if "acme" in str(dst) and (Path(dst).parent / "state.yaml").exists():
            raise PermissionError(13, "the file is locked", str(dst))
        real_replace(src, dst)

    monkeypatch.setattr(jobfarming.jobs.os, "replace", locked)
    with pytest.raises(PermissionError):
        import_career_ops(root, career_ops, today=TODAY)

    assert sorted(path.name for path in folder.iterdir()) == ["notes.md"]


def test_a_job_the_tracker_lists_twice_is_imported_once_and_the_second_row_says_so(root, career_ops):
    add_row(career_ops, "| 7 | 2026-11-20 | Acme | Backend Engineer | 4.0/5 | Interview | ❌ | — | Re-applied |")

    report = import_career_ops(root, career_ops, today=TODAY)

    assert [(row.row, row.reason) for row in report.skipped] == [(
        "7", "the same job as row 1 (the same company and role), imported as acme-backend-engineer. It is Interview in "
             "this row: if that is where it stands now, run `jobfarming status acme-backend-engineer Interview`")]
    assert state(root, "acme-backend-engineer")["status"] == "Applied"


def test_two_rows_naming_one_posting_under_different_names_are_one_job_and_the_second_says_so(root, career_ops):
    add_report(career_ops, "006-vandelay.md", "https://job-boards.greenhouse.io/vandelay/jobs/777")
    add_report(career_ops, "007-vandelay.md", "https://boards.greenhouse.io/vandelay/jobs/777?gh_src=x")
    add_row(career_ops, "| 6 | 2026-11-06 | Vandelay | Importer | 4.0/5 | Evaluated | ❌ | [006](../reports/006-vandelay.md) |  |")
    add_row(career_ops, "| 7 | 2026-11-07 | Vandelay Industries | Latex Importer | 4.0/5 | Evaluated | ❌ | [007](../reports/007-vandelay.md) |  |")

    report = import_career_ops(root, career_ops, today=TODAY)

    assert [job.slug for job in report.imported if job.slug.startswith("vandelay")] == ["vandelay-importer"]
    assert not (jobs_folder(root) / "vandelay-industries-latex-importer").exists()
    assert [(row.row, row.reason) for row in report.skipped] == [
        ("7", "the same job as row 6 (the same posting), imported as vandelay-importer")]


@pytest.mark.parametrize("cell, report_line, score", [
    ("**5/5**", "", 5.0),
    ("N/A", "**Score:** 3.6/5\n", 3.6),
    ("6/5", "", None),
    ("4.5 / 5", "", 4.5),
])
def test_career_ops_scores_are_read_as_it_writes_them_and_one_over_5_is_none(root, career_ops, cell, report_line, score):
    (career_ops / "reports" / "006-vandelay.md").write_text(f"# Evaluation\n\n{report_line}\n## Job Description\n\nText.\n",
                                                            encoding="utf-8")
    add_row(career_ops, f"| 6 | 2026-11-06 | Vandelay | Importer | {cell} | Evaluated | ❌ | [006](../reports/006-vandelay.md) |  |")

    import_career_ops(root, career_ops, today=TODAY)

    assert state(root, "vandelay-importer").get("career_ops_score") == score


def test_a_saved_job_with_a_fit_report_and_no_status_is_described_as_jobs_lists_it(root, career_ops):
    from jobfarming.jobs import FIT_REPORT, record_output

    record_output(add_job(root, "Acme", "Backend Engineer", "Text.\n").folder, FIT_REPORT, verdict="Maybe")

    report = import_career_ops(root, career_ops, today=TODAY)

    assert [row.reason for row in report.skipped] == [
        "already saved as acme-backend-engineer, which is Evaluated here but is Applied in career-ops: "
        "run `jobfarming status acme-backend-engineer Applied` to match"]


PORTALS = """\
title_filter:
  positive: [Product Manager, AI]
  negative: [Clinical]
experience_filter: {enabled: true, stretch_years: 0, action: drop}
tracked_companies:
  - name: Acme
    careers_url: https://jobs.ashbyhq.com/acme
    enabled: true
  - name: Acme again
    careers_url: https://jobs.ashbyhq.com/Acme/
    enabled: true
  - name: Globex
    careers_url: https://globex.example/careers
    api: https://job-boards.greenhouse.io/globex
    enabled: true
  - name: Initech
    careers_url: https://careers.initech.example/jobs
    enabled: true
  - name: Umbrella
    careers_url: https://jobs.lever.co/umbrella
    enabled: false
"""

INBOX = """\
# Pipeline

## Pending
- [ ] https://jobs.ashbyhq.com/acme/1111 | Acme | AI Product Manager | Remote | posted: 2026-11-09
- [ ] https://jobs.lever.co/hooli/2222 | Hooli | Product Manager | EMEA; Remote
- [ ] https://job-boards.greenhouse.io/acme/jobs/1001 | Acme | Backend Engineer | Remote
- [x] https://jobs.lever.co/hooli/3333 | Hooli | Product Manager, Growth | Remote
- [ ] not a link | Nobody | Nothing
"""


def with_search(career_ops: Path, portals: str = PORTALS, inbox: str = INBOX) -> Path:
    (career_ops / "portals.yml").write_text(portals, encoding="utf-8")
    (career_ops / "data" / "pipeline.md").write_text(inbox, encoding="utf-8")
    return career_ops


def yaml_file(root: Path, name: str):
    from ruamel.yaml import YAML

    return YAML(typ="safe").load((root / "data" / name).read_text(encoding="utf-8"))


def test_companies_career_ops_tracks_on_a_job_system_jobfarming_reads_are_tracked_and_the_rest_listed_with_why(root, career_ops):
    report = import_career_ops(root, with_search(career_ops), today=TODAY)

    assert yaml_file(root, "companies.yaml") == [
        {"name": "Acme", "board": "https://jobs.ashbyhq.com/acme"},
        {"name": "Globex", "board": "https://job-boards.greenhouse.io/globex"},
    ]
    assert report.companies_tracked == ["Acme", "Globex"]
    assert report.companies_left == [("Acme again", "the same board as Acme")]
    assert report.companies_unreadable == [("Initech", "careers.initech.example")]  # said in one line with the rest
    assert report.companies_disabled == 1


def test_a_board_that_cant_be_read_is_left_with_why_and_the_others_are_read_once_before_they_are_tracked(root, career_ops):
    asked, read = [], []

    def opener(url, *data):
        asked.append(url)
        return (404, b"") if "greenhouse" in url else answer_boards(url)

    report = import_career_ops(root, with_search(career_ops), today=TODAY, opener=opener, reading=read.append)

    assert yaml_file(root, "companies.yaml") == [{"name": "Acme", "board": "https://jobs.ashbyhq.com/acme"}]
    assert read == ["the Acme board", "the Globex board"]  # Acme again is the Acme board: read once
    assert len(asked) == 2
    [(name, why)] = [left for left in report.companies_left if left[0] == "Globex"]
    assert why == ("its board couldn't be read, so it isn't tracked: Greenhouse has no board called `globex` (HTTP 404). Open the "
                   "company's careers page, follow it to its list of jobs, and track it with `jobfarming add-company <that link>`.")


def test_a_reimport_reads_no_board_already_tracked(root, career_ops):
    import_career_ops(root, with_search(career_ops), today=TODAY)

    report = import_career_ops(root, career_ops, today=TODAY, opener=lambda url, *data: pytest.fail(f"{url} was read again"))

    assert report.companies_already_tracked == 2


def test_a_company_already_tracked_is_left_as_it_is_and_the_file_keeps_its_comments(root, career_ops):
    (root / "data").mkdir()
    (root / "data" / "companies.yaml").write_text("# my list\n- {name: ACME Inc, board: https://jobs.ashbyhq.com/ACME}\n", encoding="utf-8")

    report = import_career_ops(root, with_search(career_ops), today=TODAY)

    text = (root / "data" / "companies.yaml").read_text(encoding="utf-8")
    assert text.startswith("# my list\n- {name: ACME Inc, board: https://jobs.ashbyhq.com/ACME}\n")
    assert report.companies_tracked == ["Globex"]
    assert ("Acme", "already tracked as ACME Inc") in report.companies_left  # under another name, so still said


def test_a_company_already_tracked_under_the_same_name_is_only_counted(root, career_ops):
    import_career_ops(root, with_search(career_ops), today=TODAY)

    report = import_career_ops(root, career_ops, today=TODAY)

    assert report.companies_tracked == []
    assert report.companies_already_tracked == 2
    assert not any(name in ("Acme", "Globex") for name, _ in report.companies_left)


def test_postings_waiting_in_career_ops_inbox_go_to_the_pipeline_checked_by_the_search_filters(root, career_ops):
    (root / "data" / "profile").mkdir(parents=True)
    (root / "data" / "profile" / "preferences.yaml").write_text(
        "blocked_companies:\n  - {name: Hooli, reason: Not for me}\n", encoding="utf-8")

    report = import_career_ops(root, with_search(career_ops), today=TODAY)

    pipeline = yaml_file(root, "pipeline.yaml")
    assert [(p["url"], p["company"], p["role"], p.get("location"), p["found"], p["filter"]) for p in pipeline] == [
        ("https://jobs.ashbyhq.com/acme/1111", "Acme", "AI Product Manager", "Remote", "2026-12-17", "passed"),
        ("https://jobs.lever.co/hooli/2222", "Hooli", "Product Manager", "EMEA; Remote", "2026-12-17", "skipped"),
    ]  # the third is row 1's posting, imported as a job; the fourth was done in career-ops; the last has no link
    assert "Hooli" in pipeline[1]["reason"]
    assert [p.url for p in report.inbox] == [p["url"] for p in pipeline]


def test_a_second_import_adds_no_company_or_posting_and_leaves_both_files_as_they_were(root, career_ops):
    import_career_ops(root, with_search(career_ops), today=TODAY)
    before = {name: (root / "data" / name).read_bytes() for name in ("companies.yaml", "pipeline.yaml")}

    report = import_career_ops(root, career_ops, today=date(2026, 12, 18))

    assert report.companies_tracked == [] and report.inbox == []
    assert {name: (root / "data" / name).read_bytes() for name in before} == before


def test_career_ops_search_filters_are_reported_for_the_user_to_set_not_copied(root, career_ops):
    report = import_career_ops(root, with_search(career_ops), today=TODAY)

    assert _by_name(report) == {"title keywords": ["Product Manager", "AI"], "titles to leave out": ["Clinical"],
                                         "years of experience": ["your years (not found in config/profile.yml), plus 0 to stretch"]}
    assert not (root / "data" / "profile" / "preferences.yaml").exists()


def test_each_of_career_ops_search_filters_is_reported_with_the_preference_it_would_set(root, career_ops):
    filters = """\
location_filter:
  always_allow: [Worldwide, Pakistan]
  allow: [Remote, EMEA]
  block: [United States, "EU -"]
  block_hard: [India]
country_eligibility_filter:
  exclusionary: [must be based in the us]
  inclusive: [work from anywhere]
max_posting_age_days: 45
experience_filter: {enabled: true, stretch_years: 0, action: drop}
"""
    (career_ops / "config").mkdir(exist_ok=True)
    (career_ops / "config" / "profile.yml").write_text("candidate:\n  years_of_experience: 2.5\nlocation:\n  country: Pakistan\n", encoding="utf-8")

    report = import_career_ops(root, with_search(career_ops, portals=PORTALS.replace("experience_filter: {enabled: true, stretch_years: 0, action: drop}\n", "") + filters), today=TODAY)

    assert _by_name(report) == {
        "title keywords": ["Product Manager", "AI"],
        "titles to leave out": ["Clinical"],
        "locations always allowed": ["Worldwide", "Pakistan"],
        "your country": ["Pakistan"],
        "locations allowed": ["Remote", "EMEA"],
        "locations blocked": ["United States", "EU -", "India"],
        "eligibility phrases that rule a posting out": ["must be based in the us"],
        "eligibility phrases that keep one": ["work from anywhere"],
        "oldest posting, in days": ["45"],
        "years of experience": ["2.5, plus 0 to stretch"],
    }
    assert all(preference == FILTER_FIELDS[name] for name, preference, _ in report.career_ops_filters)
    assert not (root / "data" / "profile" / "preferences.yaml").exists()


def test_a_career_ops_filter_is_reported_only_while_its_preference_isnt_set(root, career_ops):
    (root / "data" / "profile").mkdir(parents=True)
    (root / "data" / "profile" / "preferences.yaml").write_text("title_keywords: [Product]\nmax_years_required: 3\nblocked_title_words: []\n",
                                                              encoding="utf-8")

    report = import_career_ops(root, with_search(career_ops), today=TODAY)

    assert _by_name(report) == {"titles to leave out": ["Clinical"]}  # an empty list isn't set


@pytest.mark.parametrize("portals, reported", [
    ("max_posting_age_days: 0\n", {}),
    ("experience_filter: {enabled: true}\n", {"years of experience": ["4, plus 1 to stretch"]}),  # career-ops' default stretch
])
def test_a_posting_age_of_0_is_not_reported_and_experience_without_a_stretch_has_career_ops_default(root, career_ops, portals, reported):
    (career_ops / "config").mkdir(exist_ok=True)
    (career_ops / "config" / "profile.yml").write_text("candidate:\n  years_of_experience: 4\n", encoding="utf-8")

    report = import_career_ops(root, with_search(career_ops, portals=portals), today=TODAY)

    assert _by_name(report) == reported


def test_an_experience_filter_turned_off_is_not_reported(root, career_ops):
    portals = PORTALS.replace("enabled: true, stretch_years: 0", "enabled: false, stretch_years: 0")

    report = import_career_ops(root, with_search(career_ops, portals=portals), today=TODAY)

    assert "years of experience" not in _by_name(report)


def _by_name(report) -> dict:
    """career-ops' search filters the import reports, each by what it is, as its own words."""
    return {name: words for name, _, words in report.career_ops_filters}


def test_a_career_ops_without_portals_or_an_inbox_imports_its_tracker_as_before(root, career_ops):
    report = import_career_ops(root, career_ops, today=TODAY)

    assert len(report.imported) == 5
    assert report.companies_tracked == [] and report.inbox == [] and report.notes == []
    assert not (root / "data" / "companies.yaml").exists() and not (root / "data" / "pipeline.yaml").exists()


def test_a_portals_file_that_cant_be_read_is_noted_and_the_rest_is_imported(root, career_ops):
    report = import_career_ops(root, with_search(career_ops, portals="tracked_companies: [\n"), today=TODAY)

    assert len(report.imported) == 5 and len(report.inbox) == 2
    assert report.notes == ["career-ops' portals.yml isn't valid YAML, so no company was brought over: fix it, then import again."]


def test_career_ops_api_links_are_read_as_the_boards_they_belong_to_and_a_link_naming_no_board_is_left(root, career_ops):
    portals = """\
tracked_companies:
  - {name: Openish, careers_url: https://openish.example/careers, api: https://boards-api.greenhouse.io/v1/boards/openish/jobs}
  - {name: Euro, careers_url: https://euro.example/jobs, api: https://boards-api.eu.greenhouse.io/v1/boards/euro/jobs}
  - {name: Asher, careers_url: https://asher.example, api: https://api.ashbyhq.com/posting-api/job-board/asher}
  - {name: Leverly, careers_url: https://leverly.example, api: https://api.lever.co/v0/postings/leverly?mode=json}
  - {name: Gemmy, careers_url: https://gemmy.example/careers, api: https://api.gem.com/job_board/v0/gemmy/job_posts/}
  - {name: Breezer, careers_url: https://breezer.breezy.hr}
  - {name: Nobody, careers_url: https://jobs.lever.co/}
"""
    report = import_career_ops(root, with_search(career_ops, portals=portals), today=TODAY)

    assert yaml_file(root, "companies.yaml") == [
        {"name": "Openish", "board": "https://job-boards.greenhouse.io/openish"},
        {"name": "Euro", "board": "https://job-boards.eu.greenhouse.io/euro"},
        {"name": "Asher", "board": "https://jobs.ashbyhq.com/asher"},
        {"name": "Leverly", "board": "https://jobs.lever.co/leverly"},
        {"name": "Gemmy", "board": "https://jobs.gem.com/gemmy"},
        {"name": "Breezer", "board": "https://breezer.breezy.hr"},
    ]
    assert report.companies_left == [("Nobody", "its link, https://jobs.lever.co/, doesn't name a company's board: track it with "
                                                "`jobfarming add-company <board link>`")]


def test_a_waiting_posting_without_a_company_or_role_is_listed_not_lost(root, career_ops):
    inbox = "- [ ] https://jobs.lever.co/hooli/2222\n- [ ] https://jobs.lever.co/hooli/4444 | Hooli\n"

    report = import_career_ops(root, with_search(career_ops, inbox=inbox), today=TODAY)

    assert report.inbox == []
    assert report.inbox_left == ["https://jobs.lever.co/hooli/2222", "https://jobs.lever.co/hooli/4444"]


def test_a_companies_or_pipeline_file_that_cant_be_written_is_noted_and_the_imported_jobs_are_still_reported(root, career_ops, monkeypatch):
    replace = os.replace

    def locked(source, target):  # the disk refuses the two files, as a locked or read-only file would
        if Path(target).name in ("companies.yaml", "pipeline.yaml"):
            raise PermissionError(13, "Permission denied", str(target))
        replace(source, target)

    monkeypatch.setattr("jobfarming.basics.os.replace", locked)

    report = import_career_ops(root, with_search(career_ops), today=TODAY)

    assert len(report.imported) == 5
    assert [note.split(":")[0] for note in report.notes] == ["No company was brought over", "The postings in career-ops' inbox weren't brought over"]
    assert all("companies.yaml" in note or "pipeline.yaml" in note for note in report.notes)


def sent(career_ops: Path, company: str, files: dict[str, bytes]) -> None:
    folder = career_ops / "output" / "applied" / company
    folder.mkdir(parents=True, exist_ok=True)
    for name, data in files.items():
        (folder / name).write_bytes(data)


def test_what_was_sent_and_each_jobs_report_are_copied_into_its_folder_byte_for_byte(root, career_ops):
    sent(career_ops, "Acme", {"Hasan-CV.pdf": b"%PDF-1.4 cv\x00\xff", "application-answers.md": b"Why Acme?\r\n"})

    report = import_career_ops(root, career_ops, today=TODAY)

    acme = jobs_folder(root) / "acme-backend-engineer"
    assert (acme / "sent" / "Hasan-CV.pdf").read_bytes() == b"%PDF-1.4 cv\x00\xff"
    assert (acme / "sent" / "application-answers.md").read_bytes() == b"Why Acme?\r\n"
    assert (acme / "career-ops-report.md").read_bytes() == (career_ops / "reports" / "001-acme-2026-11-01.md").read_bytes()
    assert (jobs_folder(root) / "initech-platform-engineer" / "career-ops-report.md").is_file()
    assert not (jobs_folder(root) / "umbrella-ml-engineer" / "career-ops-report.md").exists()  # its row has no report
    assert sorted(report.kept) == [
        ("acme-backend-engineer", "career-ops-report.md"),
        ("acme-backend-engineer", "sent/Hasan-CV.pdf"),
        ("acme-backend-engineer", "sent/application-answers.md"),
        ("globex-data-engineer", "career-ops-report.md"),
        ("initech-platform-engineer", "career-ops-report.md"),
    ]


def test_a_second_import_copies_nothing_and_a_different_file_already_there_is_kept_and_listed(root, career_ops):
    sent(career_ops, "Acme", {"cv.pdf": b"sent"})
    import_career_ops(root, career_ops, today=TODAY)
    acme = jobs_folder(root) / "acme-backend-engineer"
    (acme / "sent" / "cv.pdf").write_bytes(b"the user's own copy")
    before = snapshot(root)
    folder_before = {p: p.read_bytes() for p in career_ops.rglob("*") if p.is_file()}

    report = import_career_ops(root, career_ops, today=TODAY)

    assert snapshot(root) == before
    assert report.kept == []
    assert report.kept_left == [(str(career_ops / "output" / "applied" / "Acme" / "cv.pdf"),
                                 "acme-backend-engineer already has a different sent/cv.pdf, which is kept")]
    assert {p: p.read_bytes() for p in career_ops.rglob("*") if p.is_file()} == folder_before


def test_a_company_folder_that_matches_no_job_or_several_is_listed_not_guessed(root, career_ops):
    add_job(root, "Acme", "Data Engineer", "Another Acme job.\n", today=TODAY)
    add_job(root, "Initech", "Platform Engineer II", "Another Initech job, not applied to.\n", today=TODAY)
    sent(career_ops, "Acme", {"cv.pdf": b"a"})
    sent(career_ops, "Initech", {"cv.pdf": b"i"})  # two Initech jobs, one applied to
    sent(career_ops, "Hooli Inc", {"cv.pdf": b"h"})  # the first words of no company
    sent(career_ops, "Hooli", {"cv.pdf": b"h"})  # one job, not applied to: still the only one it can be
    (career_ops / "output" / "applied" / "loose-cv.pdf").write_bytes(b"x")
    import_career_ops(root, career_ops, today=TODAY)
    set_status(jobs_folder(root) / "acme-data-engineer", "Applied", today=TODAY)

    report = import_career_ops(root, career_ops, today=TODAY)

    applied = career_ops / "output" / "applied"
    assert report.kept_left == [
        (str(applied / "Acme"), "it matches 2 jobs (acme-backend-engineer, acme-data-engineer), so which one is left to you"),
        (str(applied / "Hooli Inc"), "no saved job is for that company"),
        (str(applied / "loose-cv.pdf"), "it isn't in a company's folder, so it can't be matched to a job"),
    ]
    assert (jobs_folder(root) / "initech-platform-engineer" / "sent" / "cv.pdf").read_bytes() == b"i"
    assert not (jobs_folder(root) / "initech-platform-engineer-ii" / "sent").exists()
    assert (jobs_folder(root) / "hooli-product-manager" / "sent" / "cv.pdf").read_bytes() == b"h"


def test_a_folder_named_by_the_first_words_of_a_company_is_for_that_company(root, career_ops):
    add_job(root, "Plum Tree Group (CoPilot Innovations)", "AI Program Manager", "A posting.\n", today=TODAY)
    add_job(root, "Plumbing Co", "Engineer", "A posting.\n", today=TODAY)
    sent(career_ops, "Plum Tree", {"answers.md": b"answers"})

    import_career_ops(root, career_ops, today=TODAY)

    assert (jobs_folder(root) / "plum-tree-group-copilot-innovations-ai-program-manager" / "sent" / "answers.md").is_file()


def test_a_folder_named_by_only_the_start_of_a_word_is_for_no_company(root, career_ops):
    add_job(root, "Plumbing Co", "Engineer", "A posting.\n", today=TODAY)
    sent(career_ops, "Plum", {"cv.pdf": b"p"})

    report = import_career_ops(root, career_ops, today=TODAY)

    assert not (jobs_folder(root) / "plumbing-co-engineer" / "sent").exists()
    assert (str(career_ops / "output" / "applied" / "Plum"), "no saved job is for that company") in report.kept_left


def test_a_folder_named_by_one_first_word_is_listed_with_the_job_it_may_be_for_not_guessed(root, career_ops):
    add_job(root, "Scale Computing", "Engineer", "A posting.\n", today=TODAY)
    sent(career_ops, "Scale", {"cv.pdf": b"s"})

    report = import_career_ops(root, career_ops, today=TODAY)

    assert not (jobs_folder(root) / "scale-computing-engineer" / "sent").exists()
    assert (str(career_ops / "output" / "applied" / "Scale"),
            "its name is only the first word of scale-computing-engineer's company, so whether it is for that job is left to you"
            ) in report.kept_left


def test_a_folder_with_a_companys_whole_name_is_for_it_and_not_a_longer_name(root, career_ops):
    add_job(root, "Hooli Labs", "Engineer", "A posting.\n", today=TODAY)
    sent(career_ops, "Hooli", {"cv.pdf": b"h"})

    import_career_ops(root, career_ops, today=TODAY)

    assert (jobs_folder(root) / "hooli-product-manager" / "sent" / "cv.pdf").read_bytes() == b"h"
    assert not (jobs_folder(root) / "hooli-labs-engineer" / "sent").exists()


def test_a_folder_name_matches_whatever_its_case_and_separators(root, career_ops):
    sent(career_ops, "acme", {"cv.pdf": b"a"})

    import_career_ops(root, career_ops, today=TODAY)

    assert (jobs_folder(root) / "acme-backend-engineer" / "sent" / "cv.pdf").read_bytes() == b"a"


def test_files_in_subfolders_keep_their_place_under_sent(root, career_ops):
    sent(career_ops, "Acme", {"cv.pdf": b"a"})
    sent(career_ops, "Acme/drafts", {"v1.md": b"draft"})

    report = import_career_ops(root, career_ops, today=TODAY)

    assert (jobs_folder(root) / "acme-backend-engineer" / "sent" / "drafts" / "v1.md").read_bytes() == b"draft"
    assert ("acme-backend-engineer", "sent/drafts/v1.md") in report.kept


def test_a_file_linked_from_outside_career_ops_is_not_copied_but_listed(root, career_ops, tmp_path):
    secret = tmp_path / "elsewhere.txt"
    secret.write_bytes(b"private")
    sent(career_ops, "Acme", {"cv.pdf": b"a"})
    link = career_ops / "output" / "applied" / "Acme" / "link.txt"
    try:
        os.symlink(secret, link)
    except OSError:
        pytest.skip("this system can't make symbolic links")

    report = import_career_ops(root, career_ops, today=TODAY)

    assert not (jobs_folder(root) / "acme-backend-engineer" / "sent" / "link.txt").exists()
    assert (str(link), "it links outside the career-ops folder, so it wasn't read") in report.kept_left


def test_a_copy_that_fails_partway_leaves_no_cut_off_file_and_the_rest_is_still_imported(root, career_ops, monkeypatch):
    import jobfarming.career_ops

    sent(career_ops, "Acme", {"cv.pdf": b"the whole CV"})
    real = shutil.copyfileobj

    def disk_full(source, target, *args):
        if b"CV" in source.peek():
            target.write(b"the wh")
            raise OSError(28, "No space left on device")
        real(source, target, *args)

    monkeypatch.setattr(jobfarming.career_ops.shutil, "copyfileobj", disk_full)
    report = import_career_ops(root, with_search(career_ops), today=TODAY)

    assert not (jobs_folder(root) / "acme-backend-engineer" / "sent" / "cv.pdf").exists()
    assert (str(career_ops / "output" / "applied" / "Acme" / "cv.pdf"),
            "it couldn't be copied into acme-backend-engineer (No space left on device): free some space or close the file, "
            "then import again") in report.kept_left
    assert len(report.imported) == 5 and report.companies_tracked  # the rest of the import still ran
    assert ("acme-backend-engineer", "career-ops-report.md") in report.kept

    monkeypatch.setattr(jobfarming.career_ops.shutil, "copyfileobj", real)
    import_career_ops(root, career_ops, today=TODAY)
    assert (jobs_folder(root) / "acme-backend-engineer" / "sent" / "cv.pdf").read_bytes() == b"the whole CV"


def test_the_report_of_a_row_that_isnt_imported_is_listed_where_it_is(root, career_ops):
    tracker = career_ops / "data" / "applications.md"
    tracker.write_text(tracker.read_text(encoding="utf-8").replace("| Initech | Platform Engineer |", "| Initech |  |"),
                       encoding="utf-8")

    report = import_career_ops(root, career_ops, today=TODAY)

    assert (str((career_ops / "reports" / "003-initech-2026-11-03.md").resolve()),
            "its row (3) wasn't imported, so it is kept only here") in report.kept_left


def test_a_job_the_tracker_lists_twice_keeps_the_first_rows_report_and_the_second_is_listed(root, career_ops):
    tracker = career_ops / "data" / "applications.md"
    tracker.write_text(tracker.read_text(encoding="utf-8").replace(
        "| 2 | 2026-11-02 | Globex | Data Engineer |", "| 2 | 2026-11-02 | Acme | Backend Engineer |"), encoding="utf-8")

    report = import_career_ops(root, career_ops, today=TODAY)

    acme = jobs_folder(root) / "acme-backend-engineer" / "career-ops-report.md"
    assert acme.read_bytes() == (career_ops / "reports" / "001-acme-2026-11-01.md").read_bytes()
    assert (str((career_ops / "reports" / "002-globex-2026-11-02.md").resolve()),
            "its row (2) is the same job as row 1, whose report acme-backend-engineer keeps, so it is kept only here"
            ) in report.kept_left


def test_the_job_feeds_career_ops_reads_are_tracked_and_the_rest_listed_with_why(root, career_ops):
    portals = PORTALS + """\
job_boards:
  - {name: Remotive, provider: remotive, enabled: true}
  - {name: We Work Remotely, provider: We_Work_Remotely, enabled: true}
  - {name: RemoteOK, provider: remoteok, enabled: false}
  - {name: HN Who's Hiring, provider: hackernews, enabled: true}
  - {name: Startup Jobs, provider: startupjobs, enabled: true}
"""
    report = import_career_ops(root, with_search(career_ops, portals=portals), today=TODAY)

    assert report.feeds_tracked == ["Remotive", "We Work Remotely", "Hacker News"]
    assert report.feeds_left == ["Startup Jobs"]
    assert (root / "data" / "feeds.yaml").read_text(encoding="utf-8").endswith("- remotive\n- weworkremotely\n- hackernews\n")

    again = import_career_ops(root, career_ops, today=TODAY)
    assert again.feeds_tracked == []


# Links from career-ops' inbox, and the postings its scans had found (#69).

def test_a_job_without_a_link_takes_the_one_career_ops_inbox_gives_its_company_and_role(root, career_ops):
    import_career_ops(root, career_ops, today=TODAY)

    assert state(root, "globex-data-engineer")["url"] == "https://job-boards.greenhouse.io/globex/jobs/2102"
    assert state(root, "hooli-product-manager")["url"] == "https://jobs.ashbyhq.com/hooli/bbbb-0001"  # Hooli Inc., in lower case
    assert "url" not in state(root, "umbrella-ml-engineer")  # two postings for it: which one is left to the user
    assert state(root, "acme-backend-engineer")["url"] == "https://job-boards.greenhouse.io/acme/jobs/1001"  # its report's, kept


def test_a_job_saved_earlier_without_a_link_gains_it_and_nothing_else_changes(root, career_ops):
    (career_ops / "data" / "pipeline.md").unlink()
    import_career_ops(root, career_ops, today=TODAY)
    before = (jobs_folder(root) / "globex-data-engineer" / "state.yaml").read_text(encoding="utf-8")
    shutil.copy(SAMPLE / "data" / "pipeline.md", career_ops / "data" / "pipeline.md")

    report = import_career_ops(root, career_ops, today=date(2026, 12, 18))

    after = (jobs_folder(root) / "globex-data-engineer" / "state.yaml").read_text(encoding="utf-8")
    assert after == before + "url: https://job-boards.greenhouse.io/globex/jobs/2102\n"
    assert report.links_added == ["globex-data-engineer", "hooli-product-manager"]


def test_two_rows_for_one_company_and_role_take_no_link_from_the_inbox(root, career_ops):
    tracker = career_ops / "data" / "applications.md"
    tracker.write_text(tracker.read_text(encoding="utf-8") + "| 6 | 2026-11-06 | Globex | Data Engineer | 3.0/5 | Evaluated | ❌ | — |  |\n",
                       encoding="utf-8")

    import_career_ops(root, career_ops, today=TODAY)

    assert "url" not in state(root, "globex-data-engineer")


def test_a_job_career_ops_found_in_a_scan_takes_the_link_its_scan_history_gives(root, career_ops):
    add_row(career_ops, "| 6 | 2026-11-06 | Vandelay Industries | Latex Importer | 3.0/5 | Evaluated | ❌ | — |  |")

    import_career_ops(root, career_ops, today=TODAY)

    assert state(root, "vandelay-industries-latex-importer")["url"] == "https://job-boards.greenhouse.io/vandelay/jobs/501"


def test_a_guessed_link_never_makes_a_second_job_for_a_company_and_role_already_saved_with_another_link(root, career_ops):
    saved = add_job(root, "Vandelay Industries", "Latex Importer", "Saved from its board.\n",
                    url="https://job-boards.greenhouse.io/vandelay/jobs/999")
    before = (saved.folder / "state.yaml").read_bytes()
    add_row(career_ops, "| 6 | 2026-11-06 | Vandelay Industries | Latex Importer | 3.0/5 | Evaluated | ❌ | — |  |")

    report = import_career_ops(root, career_ops, today=TODAY)

    assert not (jobs_folder(root) / "vandelay-industries-latex-importer-2").exists()
    assert [(row.row, row.reason.split(",")[0]) for row in report.skipped] == [("6", "already saved as vandelay-industries-latex-importer")]
    assert (saved.folder / "state.yaml").read_bytes().startswith(before)  # its link kept; only its score added


def test_the_postings_career_ops_scans_had_found_are_kept_as_seen_unless_only_its_own_filters_dropped_them(root, career_ops):
    report = import_career_ops(root, career_ops, today=TODAY)

    lines = (root / "data" / "seen.txt").read_text(encoding="utf-8").splitlines()
    assert [line for line in lines if not line.startswith("#")] == [  # added, and expired; not skipped_title or skipped_experience
        "https://job-boards.greenhouse.io/vandelay/jobs/501", "https://jobs.lever.co/vandelay/cccc-0002"]
    assert report.seen == 2
    assert import_career_ops(root, career_ops, today=TODAY).seen == 0
    assert (root / "data" / "seen.txt").read_text(encoding="utf-8").splitlines() == lines


# career-ops' scores (#70).

def test_each_job_keeps_career_ops_score(root, career_ops):
    import_career_ops(root, career_ops, today=TODAY)

    assert state(root, "acme-backend-engineer")["career_ops_score"] == 4.2
    assert state(root, "hooli-product-manager")["career_ops_score"] == 2.0
    assert "career_ops_score" not in state(root, "umbrella-ml-engineer")  # N/A


def test_a_job_imported_before_scores_were_kept_gains_its_score_and_one_already_there_stays(root, career_ops):
    import_career_ops(root, career_ops, today=TODAY)
    path = jobs_folder(root) / "acme-backend-engineer" / "state.yaml"
    path.write_text(path.read_text(encoding="utf-8").replace("career_ops_score: 4.2\n", ""), encoding="utf-8")
    globex = jobs_folder(root) / "globex-data-engineer" / "state.yaml"
    globex.write_text(globex.read_text(encoding="utf-8").replace("career_ops_score: 3.1", "career_ops_score: 3.5  # mine"), encoding="utf-8")
    before = path.read_text(encoding="utf-8")

    import_career_ops(root, career_ops, today=TODAY)

    assert path.read_text(encoding="utf-8") == before + "career_ops_score: 4.2\n"
    assert "career_ops_score: 3.5  # mine" in globex.read_text(encoding="utf-8")


SEEN_BY_AN_OLD_IMPORT = (
    "# Postings found before by career-ops' scans, one link a line: `jobfarming scan` never lists them as new.\n"
    "# Delete a line to see that posting again.\n"
    "https://job-boards.greenhouse.io/vandelay/jobs/501\n"
    "https://jobs.lever.co/vandelay/cccc-0001\n"
    "# mine\n"
    "https://example.com/jobs/7\n"
)


def test_a_reimport_takes_out_of_seen_only_the_postings_career_ops_own_filters_dropped_and_keeps_the_users_lines(root, career_ops):
    (root / "data").mkdir()
    (root / "data" / "seen.txt").write_bytes(SEEN_BY_AN_OLD_IMPORT.replace("\n", "\r\n").encode("utf-8"))

    report = import_career_ops(root, career_ops, today=TODAY)

    assert (root / "data" / "seen.txt").read_bytes().decode("utf-8").splitlines() == [
        *SEEN_BY_AN_OLD_IMPORT.replace("https://jobs.lever.co/vandelay/cccc-0001\n", "").splitlines(),
        "https://jobs.lever.co/vandelay/cccc-0002"]
    assert (report.seen, report.seen_dropped) == (1, 1)
    assert import_career_ops(root, career_ops, today=TODAY).seen_dropped == 0


@pytest.mark.parametrize("history", [
    "url\tfirst_seen\tportal\ttitle\tcompany\tstatus\n{added}\t2026-11-16\tlever-api\tA\tB\tadded\n"
    "{dropped}\t2026-11-16\tlever-api\tC\tB\tskipped_title\n",
    "url\tstatus\tfirst_seen\tportal\ttitle\tcompany\n{added}\tadded\t2026-11-16\tlever-api\tA\tB\n"
    "{dropped}\tskipped_title\t2026-11-16\tlever-api\tC\tB\n",
])
def test_the_status_is_read_from_the_column_its_header_names(root, career_ops, history):
    added, dropped = "https://jobs.lever.co/b/aaaa-0001", "https://jobs.lever.co/b/aaaa-0002"
    (career_ops / "data" / "scan-history.tsv").write_text(history.format(added=added, dropped=dropped), encoding="utf-8")

    import_career_ops(root, career_ops, today=TODAY)

    lines = (root / "data" / "seen.txt").read_text(encoding="utf-8").splitlines()
    assert added in lines and dropped not in lines


def test_a_posting_career_ops_filters_dropped_and_later_added_under_another_link_stays_seen(root, career_ops):
    (root / "data").mkdir()
    (root / "data" / "seen.txt").write_text(SEEN_BY_AN_OLD_IMPORT, encoding="utf-8")
    history = career_ops / "data" / "scan-history.tsv"
    history.write_bytes(history.read_bytes() + b"https://jobs.lever.co/vandelay/cccc-0001?gh_src=feed\t2026-11-18\tlever-api\t"
                                               b"Sales Lead\tVandelay Industries\tadded\tNew York\t0a1b2c3d\r\n")

    report = import_career_ops(root, career_ops, today=TODAY)

    assert "https://jobs.lever.co/vandelay/cccc-0001" in (root / "data" / "seen.txt").read_text(encoding="utf-8").splitlines()
    assert report.seen_dropped == 0


def test_a_reimport_keeps_the_users_own_line_naming_a_posting_only_career_ops_filters_dropped(root, career_ops):
    (root / "data").mkdir()
    old = SEEN_BY_AN_OLD_IMPORT + "https://jobs.lever.co/vandelay/cccc-0001/apply\n"  # the user's, written another way
    (root / "data" / "seen.txt").write_text(old, encoding="utf-8")

    report = import_career_ops(root, career_ops, today=TODAY)

    lines = (root / "data" / "seen.txt").read_text(encoding="utf-8").splitlines()
    assert "https://jobs.lever.co/vandelay/cccc-0001" not in lines  # the import's own line
    assert "https://jobs.lever.co/vandelay/cccc-0001/apply" in lines
    assert report.seen_dropped == 1


def test_a_read_only_seen_file_is_never_replaced_and_the_rest_imports(root, career_ops):
    (root / "data").mkdir()
    seen = root / "data" / "seen.txt"
    seen.write_text(SEEN_BY_AN_OLD_IMPORT, encoding="utf-8")
    seen.chmod(stat.S_IREAD)
    try:
        report = import_career_ops(root, career_ops, today=TODAY)

        assert seen.read_text(encoding="utf-8") == SEEN_BY_AN_OLD_IMPORT
        assert len(report.imported) == 5 and report.seen_dropped == 0
        assert len(report.notes) == 1 and "(the file is read-only)" in report.notes[0]
    finally:
        seen.chmod(stat.S_IREAD | stat.S_IWRITE)


def test_a_seen_file_without_the_imports_header_keeps_every_line(root, career_ops):
    (root / "data").mkdir()
    mine = SEEN_BY_AN_OLD_IMPORT.split("\n", 2)[2]
    (root / "data" / "seen.txt").write_text(mine, encoding="utf-8")

    report = import_career_ops(root, career_ops, today=TODAY)

    assert (root / "data" / "seen.txt").read_text(encoding="utf-8") == mine + "https://jobs.lever.co/vandelay/cccc-0002\n"
    assert report.seen_dropped == 0


def test_a_scan_history_that_isnt_utf8_is_noted_and_the_rest_imports(root, career_ops):
    (career_ops / "data" / "scan-history.tsv").write_bytes("url\tfirst_seen\nhttps://x.example/caf\xe9\t2026-11-16\n".encode("latin-1"))

    report = import_career_ops(root, career_ops, today=TODAY)

    assert len(report.imported) == 5 and report.seen == 0
    assert report.notes == ["career-ops' data/scan-history.tsv isn't saved as UTF-8, so the postings its scans had found may come "
                            "back as new: save it as UTF-8, then import again."]
    assert not (root / "data" / "seen.txt").exists()
