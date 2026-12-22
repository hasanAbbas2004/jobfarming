"""The profile's commands: validate, log, thin and check-import."""

from pathlib import Path

from jobfarming.basics import one_line
from jobfarming.documents import check_source
from jobfarming.output import cant_write, fail, json_object, print_problems, profile_invalid, user_path
from jobfarming.profile import (
    LOGGED_PREFERENCES,
    NO_PROFILE,
    AlreadyThere,
    ProfileInvalid,
    add_bullet,
    add_entry,
    entry_yaml,
    has_profile,
    load_profile,
    profile_folder,
    validate,
)
from jobfarming.thin import thin_entries


def _validate(root: Path) -> int:
    if not has_profile(root):
        print(NO_PROFILE)
        return 0
    try:
        profile = load_profile(root)
    except ProfileInvalid as e:
        print_problems(e.problems)
        return fail(f"{len(e.problems)} problem(s) in {profile_folder(root)}.")
    count = sum(len(entries) for entries in profile.sections.values())
    print(f"Profile is valid ({count} entries).")
    return 0


def _check_import(root: Path) -> int:
    if not has_profile(root):
        print(NO_PROFILE)
        return 0
    source = profile_folder(root) / "source"
    files = sorted(source.glob("*.txt"))  # every imported CV: cv.txt, cv-2.txt, ...
    if not files:
        return fail(f"[FAIL] No saved CV text in {source}. Run `/jobfarming import` again, or save your CV's text there as cv.txt.")
    try:
        profile = load_profile(root)
        text = "\n".join(f.read_text(encoding="utf-8-sig") for f in files)  # -sig: Windows tools often add a BOM
    except ProfileInvalid as e:
        return fail(profile_invalid(e))
    except (OSError, UnicodeDecodeError) as e:
        return fail(f"[FAIL] A file in {source} can't be read ({e}). Save it again as UTF-8 text.")
    if not text.strip():
        return fail(f"[FAIL] The saved CV text in {source} is empty. Run `/jobfarming import` again, or paste your CV's text into cv.txt.")
    unsupported = check_source(profile, text)
    for u in unsupported:
        where = f"{u.file} > {u.entry}" if u.entry else u.file
        print(f"[??]   {where}: `{u.fact}` is not in your CV.")
    if unsupported:
        return fail(f"{len(unsupported)} fact(s) not found in your imported CV text ({source}). Fix any the import got wrong; ones you added yourself are fine.")
    print("Every fact in the profile is in your CV.")
    return 0


LOG_SHAPE = ('a JSON object: {"under": the ID of a role, project or education entry, "entry": {"id": ..., "text": ...}} for a bullet, or '
             '{"section": "stories", "entry": {...}} for an entry of its own, with its fields as docs/profile-format.md shows, '
             'or {"writing_rule": "one line"} for a rule every CV, cover letter and answer follows, '
             'or {"never_use": "a word or phrase"} for one no CV, cover letter or answer may use')


def _log(root: Path, file: str) -> int:
    path = user_path(root, file)
    try:
        logged = json_object(path.read_bytes())
    except OSError as e:
        return fail(f"[FAIL] Can't read {file} ({e.strerror}). Write the entry to a file first, as {LOG_SHAPE}.")
    if logged and any(key in logged for key in LOGGED_PREFERENCES):
        return _log_preference(root, file, logged)
    place = [logged.get(key) for key in ("under", "section") if key in logged] if logged else []
    if len(place) != 1 or not isinstance(place[0], str) or not isinstance(logged.get("entry"), dict):
        return fail(f"[FAIL] {file} should hold {LOG_SHAPE}.")
    under = "under" in logged
    try:
        section = (add_bullet if under else add_entry)(root, place[0], logged["entry"])
    except ProfileInvalid as e:
        print_problems(e.problems)
        return fail("Nothing was saved.")
    except ValueError as e:
        return fail(f"[FAIL] {e} Nothing was saved.")
    except OSError as e:
        return fail(cant_write(e, "the profile"))
    where = f"{section}.yaml, under `{place[0]}`" if under else f"{section}.yaml"
    print(f"[OK] Saved in {where}:\n{entry_yaml(logged['entry'])}", end="")
    if problems := validate(root):
        print(f"[NOTE] The profile has {len(problems)} problem(s) that were there before. Run `uv run jobfarming validate` to see them.")
    return 0


def _log_preference(root: Path, file: str, logged: dict) -> int:
    key = next(k for k in LOGGED_PREFERENCES if k in logged)
    value = logged[key]
    if len(logged) != 1 or not isinstance(value, str):
        return fail(f"[FAIL] {file} should hold {LOG_SHAPE}.")
    field, add, effect = LOGGED_PREFERENCES[key]
    try:
        saved = add(root, value)
    except ProfileInvalid as e:
        for p in e.problems:
            print(f"[FAIL] {p.file}: {p.message}")
        return fail("Nothing was saved.")
    except AlreadyThere as e:
        print(f"[OK] {e} Nothing was added.")
        return 0
    except ValueError as e:
        return fail(f"[FAIL] {e} Nothing was saved.")
    except OSError as e:
        return fail(cant_write(e, "the profile"))
    print(f"[OK] Saved in preferences.yaml, under `{field}`: {one_line(saved)}\n{effect}")
    return 0


def _thin(root: Path) -> int:
    if not has_profile(root):
        print(NO_PROFILE)
        return 0
    try:
        found = thin_entries(load_profile(root))
    except ProfileInvalid as e:
        return fail(profile_invalid(e))
    for thin in found:
        about = f" ({', '.join(thin.entries)})" if thin.entries else ""
        print(f"[THIN] {thin.file}: {thin.message}{about}")
    print(f"{len(found)} thing(s) worth adding. None of them is an error." if found else "[OK] No thin entries.")
    return 0


COMMANDS = {
    "validate": lambda root, args: _validate(root),
    "log": lambda root, args: _log(root, args.file),
    "thin": lambda root, args: _thin(root),
    "check-import": lambda root, args: _check_import(root),
}
