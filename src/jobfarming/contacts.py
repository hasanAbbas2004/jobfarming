"""The people met for each job (a recruiter, a hiring manager, someone who could refer the user), kept in the job's
state.yaml as `contacts`. A message for the job may name them; nothing is ever sent to them."""

from pathlib import Path

from jobfarming.jobs import JobError, find_job, load_job, saved_jobs, write_yaml
from jobfarming.output import cant, fail, load_object, user_path

FIELDS = ("name", "title", "email", "linkedin", "phone", "note")
EXAMPLE = '{"name": "Dana Scully", "title": "Recruiter", "email": "dana@globex.com"}'


def contact_names(state: dict) -> str:
    """The names of a job's contacts, one per line: what a letter or a message for the job may name. Never their titles,
    which could back a company or a tool in a line about the user."""
    return "\n".join(str(c.get("name", "")).strip() for c in contacts_of(state))


def contacts_of(state: dict) -> list[dict]:
    contacts = state.get("contacts")
    return [c for c in contacts if isinstance(c, dict)] if isinstance(contacts, list) else []


def add_contact(folder: Path, given: dict) -> tuple[dict, list[str], list[str]]:
    """Save a contact with the job, or fill in what a contact saved under the same name (in any case) lacks; a field
    already saved is never replaced. Returns the contact as saved, the fields added and the fields kept as they were."""
    state = load_job(folder)
    contacts = state.get("contacts")
    if not isinstance(contacts, list):
        contacts = state["contacts"] = []
    key = given["name"].strip().casefold()
    saved = next((c for c in contacts if isinstance(c, dict) and str(c.get("name", "")).strip().casefold() == key), None)
    if saved is None:
        saved = {f: given[f].strip() for f in FIELDS if given.get(f, "").strip()}
        contacts.append(saved)
        write_yaml(Path(folder) / "state.yaml", state)
        return saved, [f for f in saved if f != "name"], []
    else:
        added = [f for f in FIELDS if given.get(f, "").strip() and not str(saved.get(f) or "").strip()]
        kept = [f for f in FIELDS if f != "name" and given.get(f, "").strip() and f not in added
                and str(saved[f]).strip() != given[f].strip()]
        for f in added:
            saved[f] = given[f].strip()
    if added:
        write_yaml(Path(folder) / "state.yaml", state)
    return saved, added, kept


def _read_contact(root: Path, file: str) -> dict | str:
    path = user_path(root, file)
    fix = f"[FAIL] The contact file should be JSON like {EXAMPLE}: a `name`, and any of {', '.join(FIELDS[1:])}. Fix {path}."
    try:
        given = load_object(path.read_bytes())
    except OSError as e:
        return cant("read", e, path)
    except ValueError:
        return fix
    unknown = [k for k in given if k not in FIELDS]
    if unknown:
        return f"{fix} It has {', '.join(f'`{k}`' for k in unknown)}, which a contact doesn't keep."
    if not isinstance(given.get("name"), str) or not given["name"].strip():
        return f"{fix} It has no `name`."
    if not all(isinstance(v, str) for v in given.values()):
        return f"{fix} Every value is text."
    return given


def _contact(root: Path, job: str, file: str) -> int:
    given = _read_contact(root, file)
    if isinstance(given, str):
        return fail(given)
    try:
        folder = find_job(root, job)
        state = load_job(folder)
        saved, added, kept = add_contact(folder, given)
    except JobError as e:
        return fail(f"[FAIL] {e}")
    except OSError as e:
        return fail(cant("write", e, root / "data" / "jobs" / job / "state.yaml"))
    title = f" ({saved['title']})" if saved.get("title") else ""
    print(f"[OK] Saved {saved['name']}{title} with {state['company']}, {state['role']}.")
    if kept:
        print("       " + " ".join(f"`{f}` is already {saved[f]}, so it was kept: edit the job's state.yaml to change it." for f in kept))
    return 0


def _all_contacts(root: Path) -> list[tuple[str, dict, dict]]:
    """Each saved contact, by job: the job's folder name, its state and the contact."""
    return [(folder.name, state, c) for folder, state in saved_jobs(root) for c in contacts_of(state)]


def _vcard(rows: list[tuple[str, dict, dict]]) -> str:
    def esc(text) -> str:
        return str(text).replace("\\", "\\\\").replace(",", "\\,").replace(";", "\\;").replace("\n", "\\n")

    cards = []
    for _, state, c in rows:
        lines = ["BEGIN:VCARD", "VERSION:3.0", f"FN:{esc(c['name'])}", f"N:{esc(c['name'])};;;;", f"ORG:{esc(state['company'])}"]
        lines += [f"TITLE:{esc(c['title'])}"] if c.get("title") else []
        lines += [f"EMAIL:{esc(c['email'])}"] if c.get("email") else []
        lines += [f"TEL:{esc(c['phone'])}"] if c.get("phone") else []
        lines += [f"URL:{esc(c['linkedin'])}"] if c.get("linkedin") else []
        note = f"{state['role']}" + (f". {c['note']}" if c.get("note") else "")
        lines += [f"NOTE:{esc(note)}", "END:VCARD"]
        cards.append("\r\n".join(lines))
    return "\r\n".join(cards) + "\r\n"


def _list_contacts(root: Path, vcard: bool) -> int:
    rows = _all_contacts(root)
    if not rows:
        print("No contacts saved yet. Save one with a job when you meet someone there.")
        return 0
    for slug, state, c in rows:
        ways = ", ".join(c[f] for f in ("email", "phone", "linkedin") if c.get(f))
        title = f", {c['title']}" if c.get("title") else ""
        print(f"{c['name']}{title} at {state['company']}{f' ({ways})' if ways else ''}: {slug}")
    if vcard:
        out = root / "data" / "contacts.vcf"
        try:
            out.write_text(_vcard(rows), encoding="utf-8", newline="")
        except OSError as e:
            return fail(cant("write", e, out))
        print(f"Written to {out}: open it to add them to your address book.")
    return 0


COMMANDS = {
    "contact": lambda root, args: _contact(root, args.job, args.file),
    "contacts": lambda root, args: _list_contacts(root, args.vcard),
}
