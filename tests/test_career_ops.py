"""The one-time import of a career-ops search: `import_career_ops(root, path, today)`.

The career-ops folder is a made-up sample (tests/fixtures/career-ops/), copied into a temp folder for each test."""

import shutil
from datetime import date
from pathlib import Path

import pytest

from jobfarming.career_ops import CareerOpsError, import_career_ops
from jobfarming.jobs import add_job, jobs_folder, load_job

SAMPLE = Path(__file__).parent / "fixtures" / "career-ops"
TODAY = date(2026, 12, 17)


@pytest.fixture
def career_ops(tmp_path) -> Path:
    folder = tmp_path / "career-ops"
    shutil.copytree(SAMPLE, folder)
    return folder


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


def test_a_job_the_user_already_saved_is_left_as_it_is(root, career_ops):
    add_job(root, "Acme", "Backend Engineer", "The posting as the user saved it.\n", today=date(2026, 10, 1))
    before = snapshot(root)

    report = import_career_ops(root, career_ops, today=TODAY)

    assert [(job.row, job.reason) for job in report.skipped] == [("1", "already saved as acme-backend-engineer")]
    assert {path: data for path, data in snapshot(root).items() if "acme" in path.parent.name} == before


def test_a_job_keeps_the_posting_link_its_report_names(root, career_ops):
    import_career_ops(root, career_ops, today=TODAY)

    assert state(root, "acme-backend-engineer")["url"] == "https://job-boards.greenhouse.io/acme/jobs/1001"
    assert "url" not in state(root, "globex-data-engineer")  # its report says (pasted)


def test_a_job_saved_from_the_same_posting_under_other_names_counts_as_already_saved(root, career_ops):
    add_job(root, "Acme Corp", "Senior Backend Engineer", "Text.\n", url="https://job-boards.greenhouse.io/acme/jobs/1001")

    report = import_career_ops(root, career_ops, today=TODAY)

    assert [(job.row, job.reason) for job in report.skipped] == [("1", "already saved as acme-corp-senior-backend-engineer")]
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
