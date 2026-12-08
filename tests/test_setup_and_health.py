import pytest

from jobfarming.health import health_check
from jobfarming.setup import SetupError, run_setup


def failures(checks):
    return [c for c in checks if not c.ok]


def test_fresh_install_reports_missing_data_area_with_fix(tmp_path):
    checks = health_check(tmp_path)

    failed = failures(checks)
    assert [c.name for c in failed] == ["data area"]
    assert "jobfarming setup" in failed[0].fix


def test_after_setup_every_check_passes(tmp_path):
    run_setup(tmp_path)

    assert failures(health_check(tmp_path)) == []
    assert (tmp_path / "data" / "profile").is_dir()
    assert (tmp_path / "data" / "jobs").is_dir()


def test_running_setup_again_keeps_user_data(tmp_path):
    run_setup(tmp_path)
    readme = tmp_path / "data" / "profile" / "README.md"
    readme.write_text("my own notes", encoding="utf-8")
    (tmp_path / "data" / "profile" / "experience.yaml").write_text("roles: []", encoding="utf-8")

    run_setup(tmp_path)

    assert readme.read_text(encoding="utf-8") == "my own notes"
    assert (tmp_path / "data" / "profile" / "experience.yaml").read_text(encoding="utf-8") == "roles: []"


def test_missing_dependency_is_reported_with_fix(tmp_path):
    run_setup(tmp_path)

    checks = health_check(tmp_path, required_modules=["pydantic", "no_such_module_xyz"])

    failed = failures(checks)
    assert [c.name for c in failed] == ["dependency: no_such_module_xyz"]
    assert "uv sync" in failed[0].fix


def test_data_file_in_the_way_is_reported_with_a_fix_that_works(tmp_path):
    (tmp_path / "data").write_text("not a folder", encoding="utf-8")

    failed = failures(health_check(tmp_path))

    assert [c.name for c in failed] == ["data area"]
    assert "not a folder" in failed[0].fix


def test_setup_with_a_data_file_in_the_way_fails_with_a_fix(tmp_path):
    (tmp_path / "data").write_text("not a folder", encoding="utf-8")

    with pytest.raises(SetupError) as err:
        run_setup(tmp_path)

    assert "not a folder" in str(err.value)


def test_invalid_profile_fails_the_health_check_with_a_fix(tmp_path):
    run_setup(tmp_path)
    (tmp_path / "data" / "profile" / "skills.yaml").write_text("- id: Not Valid\n  name: X\n", encoding="utf-8")

    failed = failures(health_check(tmp_path))

    assert [c.name for c in failed] == ["profile"]
    assert "jobfarming validate" in failed[0].fix


def test_missing_package_with_a_dotted_name_is_reported(tmp_path):
    run_setup(tmp_path)

    checks = health_check(tmp_path, required_modules=["no_such_pkg_xyz.yaml"])

    assert [c.name for c in failures(checks)] == ["dependency: no_such_pkg_xyz.yaml"]


def test_with_no_profile_yet_the_check_passes_and_says_how_to_import(tmp_path):
    run_setup(tmp_path)

    [profile] = [c for c in health_check(tmp_path) if c.name == "profile"]
    assert profile.ok
    assert "/jobfarming import" in profile.note
