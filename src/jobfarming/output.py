"""What the commands share: reading the files the user names, and saying what went wrong, with its fix."""

import json
from pathlib import Path

from jobfarming.jobs import JobError, find_job
from jobfarming.profile import ProfileInvalid


def fail(message: str) -> int:
    """Print why the command stops, with its fix, and return the exit code that says it failed."""
    print(message)
    return 1


def plural(n: int, one: str, many: str | None = None) -> str:
    """A count with its noun: `1 company`, `2 companies`."""
    return f"{n} {one if n == 1 else many or one + 's'}"


def verb(n: int, one: str, many: str) -> str:
    """The word that goes with a count: `was` for one, `were` for any other."""
    return one if n == 1 else many


def cant_write(e: OSError, default) -> str:
    return f"[FAIL] Can't write {e.filename or default} ({e.strerror}). Close it if it's open in another program, then run this again."


def read_only(what: str) -> str:
    """A file that can't be read or written, with the fix: `what` is what couldn't be done, and why."""
    return f"[FAIL] Can't {what}. It may be read-only, or open in another program: make it writable or close it, then run this again."


def print_problems(problems) -> None:
    for p in problems:
        where = f"{p.file} > {p.entry}" if p.entry else p.file
        print(f"[FAIL] {where}: {p.message}")


def profile_invalid(e) -> str:
    return f"[FAIL] The profile has {len(e.problems)} problem(s). Run `uv run jobfarming validate` to see them."


def user_path(root: Path, file: str) -> Path:
    """A path as the user gave it; a relative one that isn't there from here is read from the repo root."""
    path = Path(file)
    if not path.is_absolute() and not path.exists() and (root / path).exists():
        return root / path
    return path


def parse_json(text: str):
    """What the JSON text holds. Raises ValueError if it isn't JSON, or holds half an emoji, which no file can be written with."""
    value = json.loads(text)
    try:
        json.dumps(value, ensure_ascii=False).encode("utf-8")
    except UnicodeEncodeError as e:
        raise ValueError(f"it holds a broken character, {ascii(e.object[e.start:e.end])}, such as half an emoji") from None
    return value


def json_object(content: bytes | None) -> dict | None:
    """The JSON object in a file's content, or None if it holds anything else."""
    try:
        value = parse_json((content or b"").decode("utf-8-sig"))
    except ValueError:
        return None
    return value if isinstance(value, dict) else None


def open_job(root: Path, job: str, read, missing: str, unreadable: str):
    """The job's folder followed by what `read(folder)` returns, or None after printing what's wrong and its fix:
    `missing` for a file that isn't there, `unreadable` (with `{folder}` and `{e}`) for one that can't be read."""
    folder = None
    try:
        folder = find_job(root, job)
        return folder, *read(folder)
    except FileNotFoundError as e:
        print(f"[FAIL] {e.filename} doesn't exist. {missing}")
    except JobError as e:
        print(f"[FAIL] {e}")
    except ProfileInvalid as e:
        print(profile_invalid(e))
    except (OSError, UnicodeDecodeError) as e:
        print(f"[FAIL] Can't read the job's {unreadable.format(folder=folder, e=e)}")
    return None


def read_description(folder: Path) -> str:
    return (folder / "description.txt").read_text(encoding="utf-8")


def bytes_if_there(path: Path) -> bytes | None:
    return path.read_bytes() if path.exists() else None


JOB_FILES_UNREADABLE = ("files in {folder} ({e}). Close them if they're open in another program, and keep description.txt as "
                        "UTF-8 text.")


def passed_and_skipped(found: list) -> tuple[int, int]:
    """How many of the postings passed the search filters, and how many were skipped."""
    passed = sum(f.filter == "passed" for f in found)
    return passed, len(found) - passed
