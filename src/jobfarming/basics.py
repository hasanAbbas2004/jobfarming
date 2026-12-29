"""Small helpers several modules share. It imports nothing from jobfarming, so any module may use it."""

import errno
import os
import re
import unicodedata
from datetime import date
from pathlib import Path

NAMES_EXAMPLE = '{"company": "Globex", "role": "Data Engineer", "location": "Remote, Portugal"}'  # a names file, as add-job's help and its errors show it
NO_JOBS = "No job is saved yet: add one with add-job."


def is_number(value) -> bool:
    """Whether a value read from YAML or JSON is a number: True and False are not."""
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def iso_day(text) -> date | None:
    """The day a text such as `2026-12-01` names, or None."""
    try:
        return date.fromisoformat(text) if isinstance(text, str) else None
    except ValueError:
        return None


def whole_words(phrase: str, between: str = r"\s+", suffix: str = "", whole: bool = True) -> str:
    """A pattern for the words of a phrase however they are spaced (`between` splits the phrase, and matches what may
    separate them on the page), never starting inside a word, and with `whole`, never ending inside one either. `suffix`
    may follow the last word, such as a plural's `s`. '' for a phrase with no words."""
    words = [re.escape(w) for w in re.split(between, phrase) if w]
    return rf"(?<!\w){between.join(words)}{suffix}" + (r"(?!\w)" if whole else "") if words else ""


def at_line(error) -> str:
    """Where a YAML error is, ` at line 3`, or '' when the parser doesn't say."""
    mark = getattr(error, "problem_mark", None)
    return f" at line {mark.line + 1}" if mark else ""


_ESCAPE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]|[\x00-\x1f\x7f-\x9f]")


def one_line(text) -> str:
    """Board text as one plain line: no line breaks, terminal escapes or other control characters, so a title can't pass for
    a line of jobfarming's own output or be shown in another order."""
    if not isinstance(text, str):
        return ""
    visible = "".join(c for c in text if unicodedata.category(c) != "Cf")  # zero-width and text-direction characters
    return " ".join(_ESCAPE.sub(" ", visible).split())


def not_utf8(path) -> str:
    """A text file saved in another encoding, with the fix."""
    return f"{path} isn't saved as UTF-8. Open it in your editor and save it with UTF-8 encoding, then run this again."


def file_trouble(doing: str, path, error: OSError | UnicodeDecodeError) -> str:
    """Why a file can't be used, with the fix: the one wording for every command and module. `doing` is what failed, such as
    `read`, `write` or `remove`; `path` names the file when the error doesn't."""
    if isinstance(error, UnicodeDecodeError):
        return not_utf8(path)
    where = error.filename or path
    if isinstance(error, FileNotFoundError) and doing == "read":
        return f"{where} doesn't exist. Check the path."
    why = f"Can't {doing} {where} ({error.strerror or error})."
    if doing == "read":
        return f"{why} Close it if it's open in another program, then run this again."
    return f"{why} It may be read-only, or open in another program: make it writable or close it, then run this again."


def write_atomic(path: Path, content: bytes) -> None:
    """Write a file whole or not at all, through a temporary file: a crash or a full disk mid-write leaves the old file as it was.
    A read-only file is refused (PermissionError), since replacing it would get round its being read-only."""
    if path.exists() and not os.access(path, os.W_OK):
        raise PermissionError(errno.EACCES, "the file is read-only", str(path))
    temp = path.with_name(f".{path.name}.tmp")
    try:
        temp.write_bytes(content)
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)  # only still there if the write or the rename failed
