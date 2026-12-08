from datetime import date

import pytest
from ruamel.yaml import YAML

from jobfarming.jobs import JobError, add_job, record_output

DESCRIPTION = "Senior Backend Engineer at Acme Corp\n\nWe need 5+ years of Python.\n"


def test_adding_a_job_creates_a_folder_named_from_company_and_role(tmp_path):
    job = add_job(tmp_path, "Acme Corp", "Senior Backend Engineer", DESCRIPTION, today=date(2026, 12, 8))

    assert job.created
    assert job.folder == tmp_path / "data" / "jobs" / "acme-corp-senior-backend-engineer"
    assert (job.folder / "description.txt").read_text(encoding="utf-8") == DESCRIPTION
    state = YAML(typ="safe").load((job.folder / "state.yaml").read_text(encoding="utf-8"))
    assert state == {"company": "Acme Corp", "role": "Senior Backend Engineer", "added": "2026-12-08", "outputs": []}


def test_adding_the_same_job_again_reuses_its_folder_and_keeps_what_is_there(tmp_path):
    first = add_job(tmp_path, "Acme Corp", "Senior Backend Engineer", DESCRIPTION, today=date(2026, 12, 8))
    (first.folder / "fit.json").write_text("{}", encoding="utf-8")
    state_before = (first.folder / "state.yaml").read_bytes()

    again = add_job(tmp_path, "ACME corp", "Senior Backend Engineer!", "a re-pasted, slightly different text", today=date(2026, 12, 9))

    assert (again.folder, again.created) == (first.folder, False)
    assert (again.folder / "description.txt").read_text(encoding="utf-8") == DESCRIPTION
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
