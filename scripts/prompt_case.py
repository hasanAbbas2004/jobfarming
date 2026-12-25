"""For contributors: set up a prompt test case, and check what Claude made of it. See tests/prompt-cases/README.md.

    uv run python scripts/prompt_case.py start account-executive
    uv run python scripts/prompt_case.py check account-executive
"""

import argparse
import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from ruamel.yaml import YAML

from jobfarming.jobs import slug_for
from jobfarming.tools import main as jobfarming

ROOT = Path(__file__).resolve().parents[1]
CASES = ROOT / "tests" / "prompt-cases"


def start(case: str, folder: Path) -> int:
    if folder.exists():
        print(f"[FAIL] {folder} is there already. Delete it first if you are done with it.")
        return 1
    # Tracked and new files, as they are now. Not tests/: Claude would find the expected results there.
    listed = subprocess.run(["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"], cwd=ROOT, capture_output=True, check=True)
    for name in listed.stdout.decode("utf-8").split("\0"):
        if name and not name.startswith("tests/") and (ROOT / name).is_file():
            (folder / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ROOT / name, folder / name)
    shutil.copytree(CASES / case / "profile", folder / "data" / "profile")
    print(f"[OK] {folder} is ready. Open Claude Code on it as its own plugin and data home: `cd {folder}`, then "
          f"`JOBFARMING_HOME=. claude --plugin-dir .`, and add the job in {CASES / case / 'job.txt'}.")
    return 0


def check(case: str, folder: Path) -> int:
    expected = YAML(typ="safe").load((CASES / case / "expected.yaml").read_text(encoding="utf-8"))
    job = folder / "data" / "jobs" / slug_for(expected["company"], expected["role"])
    if not (job / "fit.json").is_file():
        print(f"[FAIL] {job} has no fit report. Run `/jobfarming add-job` in {folder} first.")
        return 1
    wrong = recheck(folder, job, job / "fit.json")
    if not wrong:  # only a report that passes its own check has the fields compared here
        wrong = compare(json.loads((job / "fit.json").read_text(encoding="utf-8-sig")), expected)

    made = [p for p in sorted(job.iterdir()) if p.suffix in (".json", ".txt") and p.name != "description.txt"]
    for path in made:
        text = path.read_text(encoding="utf-8-sig").lower()
        wrong += [f"`{words}` is in {path.name}" for words in expected.get("never", []) if words.lower() in text]
        if path.stem in ("cv", "cover", "answers"):  # the documents the writing rules are for, not the fit report
            wrong += [f"{path.name} breaks a writing rule: `{words}` is in it" for words in expected.get("breaks_writing_rules", [])
                      if words.lower() in text]
        if path.suffix == ".json" and path.name != "fit.json":
            wrong += recheck(folder, job, path)
    for problem in wrong:
        print(f"[FAIL] {problem}")
    names = [p.name for p in made]
    missing = [n for n in ("answers.json", "cv.json", "cover.json", "prep.json") if n not in names]
    missing += [] if any(n.startswith("mock-") for n in names) else ["mock-<date>.json"]
    if missing:
        print(f"[NOTE] Not made, so not checked: {', '.join(sorted(missing))}.")
    if wrong:
        print(f"{len(wrong)} thing(s) don't match.")
    else:
        print(f"[OK] {f'{case} matches' if not missing else 'Nothing wrong so far'}. Checked: {', '.join(names)}.")
    return 1 if wrong else 0


def compare(report: dict, expected: dict) -> list[str]:
    """Where a fit report differs from the expected results."""
    wrong = []
    if report["verdict"] != expected["verdict"]:
        wrong.append(f"the verdict is {report['verdict']}, not {expected['verdict']}")
    requirements = {kind: [r["requirement"].lower() for r in report["requirements"] if bool(r.get("gap")) is (kind == "gaps")]
                    for kind in ("gaps", "evidence")}
    for kind, what in (("gaps", "no gap names"), ("evidence", "no requirement with evidence names")):
        wrong += [f"{what} `{word}`" for word in expected.get(kind, []) if not any(word.lower() in r for r in requirements[kind])]
    broken = [b["preference"] for b in report["deal_breakers"]]
    wrong += [f"no deal-breaker for `{name}`" for name in expected.get("deal_breakers", []) if name not in broken]
    return wrong


def recheck(folder: Path, job: Path, path: Path) -> list[str]:
    """The document's own check, run by jobfarming itself in the case's folder."""
    command = {"fit": ["fit", job.name], "prep": ["prep", job.name]}.get(path.stem, ["mock" if path.stem.startswith("mock-") else "trace", str(path)])
    was, out = os.environ.get("JOBFARMING_HOME"), io.StringIO()
    os.environ["JOBFARMING_HOME"] = str(folder)  # the case's folder is its own data home
    try:
        with contextlib.redirect_stdout(out):
            code = jobfarming(command)
    finally:
        if was is None:
            os.environ.pop("JOBFARMING_HOME")
        else:
            os.environ["JOBFARMING_HOME"] = was
    return [f"{path.name} fails its check:\n{out.getvalue().rstrip()}"] if code else []


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("action", choices=["start", "check"])
    parser.add_argument("case", choices=sorted(p.parent.name for p in CASES.glob("*/expected.yaml")))
    parser.add_argument("--folder", type=Path, help="Where the copy is; testrepo-<case> in this folder if not given.")
    args = parser.parse_args()
    folder = (args.folder or ROOT / f"testrepo-{args.case}").resolve()
    sys.exit((start if args.action == "start" else check)(args.case, folder))
