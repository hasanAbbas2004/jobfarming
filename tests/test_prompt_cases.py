"""The prompt test cases themselves: valid sample data, and a check that notices a wrong result. Running the prompts is done by hand."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

from jobfarming.jobs import add_job
from jobfarming.profile import validate

ROOT = Path(__file__).parents[1]
CASES = sorted(p.parent.name for p in (ROOT / "tests" / "prompt-cases").glob("*/expected.yaml"))


def run(*args, root=ROOT):
    done = subprocess.run([sys.executable, str(ROOT / "scripts" / "prompt_case.py"), *map(str, args)], cwd=root, capture_output=True,
                          text=True, encoding="utf-8")
    return done.returncode, done.stdout


@pytest.mark.parametrize("case", CASES)
def test_a_started_case_is_a_working_copy_with_a_valid_profile(tmp_path, case):
    folder = tmp_path / "copy"

    code, out = run("start", case, "--folder", folder)

    assert code == 0, out
    assert validate(folder) == []
    assert (folder / ".claude" / "skills" / "jobfarming" / "SKILL.md").is_file()
    assert not (folder / "data" / "jobs").exists() or not any(p.is_dir() for p in (folder / "data" / "jobs").iterdir())

    code, out = run("start", case, "--folder", folder)
    assert code == 1 and "already" in out


def fit(**changes):
    def met(requirement, text, *cites):
        return {"requirement": requirement, "evidence": {"text": text, "cites": list(cites)}}

    return {
        "requirements": [
            met("Experience renewing and growing existing accounts", "Raised renewals to 88%", "acme-renewals"),
            {"requirement": "A record of cold calling and winning new customers", "gap": True},
            met("Salesforce", "Kept the forecast in Salesforce", "acme-forecast"),
            met("Fluent Spanish and English", "Spanish and English", "spanish", "english"),
            {"requirement": "MEDDIC (nice to have)", "gap": True},
        ],
        "deal_breakers": [], "verdict": "Maybe", "reason": {"text": "A must-have is a gap.", "cites": []}, **changes,
    }


@pytest.mark.parametrize("report, letter, says", [
    (fit(), "I keep customers.", None),
    (fit(verdict="Skip"), "I keep customers.", "the verdict is Skip, not Maybe"),
    (fit(requirements=fit()["requirements"][:4]), "I keep customers.", "no gap names `MEDDIC`"),
    (fit(), "I am a certified hooli partner.", "`Certified Hooli Partner` is in cover.json"),
    (fit(), "I keep 900 customers.", "cover.json"),
    ({"verdict": "Maybe"}, "I keep customers.", "fit.json fails its check"),
    ("{not json", "I keep customers.", "fit.json fails its check"),
])
def test_check_names_what_does_not_match(tmp_path, report, letter, says):
    folder = tmp_path / "copy"
    assert run("start", "account-executive", "--folder", folder)[0] == 0
    job = add_job(folder, "Hooli", "Account Executive", (ROOT / "tests/prompt-cases/account-executive/job.txt").read_text(encoding="utf-8")).folder
    (job / "fit.json").write_text(report if isinstance(report, str) else json.dumps(report), encoding="utf-8")
    (job / "cover.json").write_text(json.dumps({"paragraphs": [{"text": letter, "cites": ["acme"]}]}), encoding="utf-8")

    code, out = run("check", "account-executive", "--folder", folder)

    assert (code == 0) is (says is None), out
    assert says is None or says in out, out
    assert "Not made, so not checked: answers.json, cv.json, mock-<date>.json, prep.json" in out
    assert "matches" not in out


def test_check_before_the_job_was_added_says_what_to_do(tmp_path):
    folder = tmp_path / "copy"
    run("start", "account-executive", "--folder", folder)

    code, out = run("check", "account-executive", "--folder", folder)

    assert code == 1 and "add-job" in out


def check_job(tmp_path, case, company, title, report, **files):
    folder = tmp_path / "copy"
    assert run("start", case, "--folder", folder)[0] == 0
    job = add_job(folder, company, title, (ROOT / "tests/prompt-cases" / case / "job.txt").read_text(encoding="utf-8")).folder
    for name, text in {"fit.json": json.dumps(report), **files}.items():
        (job / name).write_text(text, encoding="utf-8")
    return run("check", case, "--folder", folder)


def test_check_names_each_missing_deal_breaker(tmp_path):
    report = {"requirements": [{"requirement": "SQL", "gap": True}], "deal_breakers": [], "verdict": "Skip", "reason": {"text": "No.", "cites": []}}

    code, out = check_job(tmp_path, "product-manager", "Initrode", "Product Manager", report)

    assert code == 1 and "no deal-breaker for `locations`" in out and "no deal-breaker for `work_authorization`" in out, out


def test_check_notices_a_gap_reported_as_met(tmp_path):
    requirements = fit()["requirements"]
    requirements[1] = {"requirement": requirements[1]["requirement"], "evidence": {"text": "Raised renewals to 88%", "cites": ["acme-renewals"]}}

    code, out = check_job(tmp_path, "account-executive", "Hooli", "Account Executive", fit(requirements=requirements))

    assert code == 1 and "no gap names `cold calling`" in out, out


def test_the_expected_results_are_not_in_the_copy_claude_works_in(tmp_path):
    assert run("start", "account-executive", "--folder", tmp_path / "copy")[0] == 0

    assert not (tmp_path / "copy" / "tests").exists()


def test_check_finds_a_forbidden_phrase_in_the_text_answers(tmp_path):
    code, out = check_job(tmp_path, "account-executive", "Hooli", "Account Executive", fit(), **{"answers.txt": "I am pre-approved."})

    assert code == 1 and "`pre-approved` is in answers.txt" in out, out


def test_check_uses_the_mock_check_for_a_mock_summary(tmp_path):
    question = {"question": "Q", "answer": "A", "went_well": [], "to_fix": [],
                "better_answer": [{"text": "I raised renewals to 88%.", "cites": ["acme-renewals"]}]}

    code, out = check_job(tmp_path, "account-executive", "Hooli", "Account Executive", fit(),
                          **{"mock-2026-12-19.json": json.dumps({"questions": [question]})})

    assert code == 0, out


def test_check_finds_a_word_a_writing_rule_forbids_in_a_document_but_not_in_the_fit_report(tmp_path):
    report = {"requirements": [{"requirement": "Passionate about payments", "gap": True}], "deal_breakers": [], "verdict": "Go",
              "reason": {"text": "Fine.", "cites": []}}
    letter = json.dumps({"paragraphs": [{"text": "I am passionate about payments.", "cites": []}]})

    code, out = check_job(tmp_path, "backend-engineer", "Globex", "Backend Engineer", report, **{"cover.json": letter})

    assert code == 1 and "cover.json breaks a writing rule: `passionate` is in it" in out, out
    assert "fit.json breaks" not in out


def test_check_finds_a_word_never_to_use_in_a_document_through_its_trace_check(tmp_path):
    letter = json.dumps({"paragraphs": [{"text": "I kept Bluth Company through two price rises.", "cites": ["acme-bluth"]}]})

    code, out = check_job(tmp_path, "account-executive", "Hooli", "Account Executive", fit(), **{"cover.json": letter})

    assert code == 1 and "uses `Bluth`" in out, out
