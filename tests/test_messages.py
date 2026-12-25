"""Contacts kept with a job, and messages written for it (outreach, an application email, a follow-up, a thank-you note,
a reply), checked like a cover letter and written as plain text to paste. Through the CLI."""

import json

from test_cli import PYTHON, add_globex, repo

from jobfarming.jobs import load_job
from jobfarming.tools import main

PROFILE = {"skills": PYTHON, "contact": "name: Maya Lin\nemail: maya@example.com\n"}


def write(root, name, data):
    path = root / name
    path.write_text(json.dumps(data), encoding="utf-8")
    return name


def test_a_contact_is_kept_with_its_job_and_listed_with_the_others(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, **PROFILE)
    folder = add_globex(root)
    capsys.readouterr()

    assert main(["contact", "globex", "--file", write(root, "c.json", {"name": "Dana Scully", "title": "Recruiter",
                                                                        "email": "dana@globex.com"})]) == 0
    assert capsys.readouterr().out == "[OK] Saved Dana Scully (Recruiter) with Globex, Backend Engineer.\n"
    assert load_job(folder)["contacts"] == [{"name": "Dana Scully", "title": "Recruiter", "email": "dana@globex.com"}]

    assert main(["contacts"]) == 0
    out = capsys.readouterr().out
    assert "Dana Scully" in out and "Recruiter" in out and "dana@globex.com" in out and "globex-backend-engineer" in out


def test_saving_a_contact_again_only_fills_in_what_was_missing(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, **PROFILE)
    folder = add_globex(root)
    main(["contact", "globex", "--file", write(root, "c.json", {"name": "Dana Scully", "title": "Recruiter"})])
    capsys.readouterr()

    assert main(["contact", "globex", "--file", write(root, "c.json", {"name": "dana scully", "title": "CTO",
                                                                        "linkedin": "https://linkedin.com/in/dana"})]) == 0
    out = capsys.readouterr().out
    assert load_job(folder)["contacts"] == [{"name": "Dana Scully", "title": "Recruiter", "linkedin": "https://linkedin.com/in/dana"}]
    assert "`title` is already Recruiter" in out


def test_a_contact_needs_a_name_and_only_the_known_fields(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, **PROFILE)
    folder = add_globex(root)
    capsys.readouterr()

    assert main(["contact", "globex", "--file", write(root, "c.json", {"title": "Recruiter"})]) == 1
    assert main(["contact", "globex", "--file", write(root, "c.json", {"name": "Dana", "phone_number": "1"})]) == 1
    out = capsys.readouterr().out
    assert out.count("[FAIL]") == 2 and "name" in out and "phone_number" in out
    assert "contacts" not in load_job(folder)


def test_the_contacts_export_as_a_vcard_file(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, **PROFILE)
    add_globex(root)
    main(["contact", "globex", "--file", write(root, "c.json", {"name": "Dana Scully", "title": "Recruiter", "email": "dana@globex.com"})])
    capsys.readouterr()

    assert main(["contacts", "--vcard"]) == 0
    card = (root / "data" / "contacts.vcf").read_text(encoding="utf-8")
    assert "BEGIN:VCARD" in card and "FN:Dana Scully" in card and "ORG:Globex" in card and "EMAIL:dana@globex.com" in card
    assert str(root / "data" / "contacts.vcf") in capsys.readouterr().out


MESSAGE = {
    "subject": {"text": "Backend Engineer at Globex", "cites": ["job"]},
    "paragraphs": [
        {"text": "Hi Dana,", "cites": ["job"]},
        {"text": "I'm applying for the Backend Engineer role at Globex, where I'd bring my Python.", "cites": ["job", "python"]},
        {"text": "Would you have time for a short call?", "cites": []},
        {"text": "Thanks,", "cites": []},
    ],
}


def test_a_message_names_only_people_saved_as_the_jobs_contacts(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, **PROFILE)
    folder = add_globex(root)
    (folder / "message-recruiter.json").write_text(json.dumps(MESSAGE), encoding="utf-8")
    capsys.readouterr()

    assert main(["trace", str(folder / "message-recruiter.json")]) == 1
    assert "Dana" in capsys.readouterr().out

    main(["contact", "globex", "--file", write(root, "c.json", {"name": "Dana Scully", "title": "Recruiter"})])
    assert main(["trace", str(folder / "message-recruiter.json")]) == 0


def test_a_message_renders_as_text_to_paste_with_its_subject_and_length(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, **PROFILE)
    folder = add_globex(root)
    main(["contact", "globex", "--file", write(root, "c.json", {"name": "Dana Scully"})])
    (folder / "message-recruiter.json").write_text(json.dumps(MESSAGE), encoding="utf-8")
    capsys.readouterr()

    assert main(["render", str(folder / "message-recruiter.json")]) == 0
    text = (folder / "message-recruiter.txt").read_text(encoding="utf-8")
    assert text.startswith("Subject: Backend Engineer at Globex\n\nHi Dana,\n\nI'm applying")
    assert text.rstrip().endswith("Thanks,\n\nMaya Lin")
    out = capsys.readouterr().out
    assert f"Written to {folder / 'message-recruiter.txt'}" in out and "words" in out
    assert "message-recruiter" in load_job(folder)["outputs"]


def test_a_message_without_a_subject_has_none_and_a_failing_one_leaves_no_old_text(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, **PROFILE)
    folder = add_globex(root)
    note = {"paragraphs": [{"text": "Thank you for your time today.", "cites": []}]}
    (folder / "message-thank-you.json").write_text(json.dumps(note), encoding="utf-8")

    assert main(["render", str(folder / "message-thank-you.json")]) == 0
    assert (folder / "message-thank-you.txt").read_text(encoding="utf-8").startswith("Thank you for your time today.")

    note["paragraphs"].append({"text": "I led 12 engineers.", "cites": ["python"]})
    (folder / "message-thank-you.json").write_text(json.dumps(note), encoding="utf-8")
    assert main(["render", str(folder / "message-thank-you.json")]) == 1
    assert not (folder / "message-thank-you.txt").exists()
    assert "message-thank-you" not in load_job(folder)["outputs"]


def test_a_message_belongs_in_a_jobs_folder_and_holds_only_a_subject_and_paragraphs(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, **PROFILE)
    folder = add_globex(root)
    (root / "data" / "master-cv").mkdir()
    (root / "data" / "master-cv" / "message-hello.json").write_text(json.dumps({"paragraphs": [{"text": "Hi.", "cites": []}]}), encoding="utf-8")
    (folder / "message-x.json").write_text(json.dumps({"to": "Dana", "paragraphs": [{"text": "Hi.", "cites": []}]}), encoding="utf-8")
    (folder / "message-y.json").write_text(json.dumps({"subject": "Hello", "paragraphs": [{"text": "Hi.", "cites": []}]}), encoding="utf-8")
    capsys.readouterr()

    assert main(["trace", "data/master-cv/message-hello.json"]) == 1
    assert "belongs in a job's folder" in capsys.readouterr().out
    assert main(["trace", str(folder / "message-x.json")]) == 1
    assert "`subject` and `paragraphs`" in capsys.readouterr().out
    assert main(["trace", str(folder / "message-y.json")]) == 1
    assert "subject" in capsys.readouterr().out


def test_jobs_notes_a_message_that_no_longer_passes(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, **PROFILE)
    folder = add_globex(root)
    note = {"paragraphs": [{"text": "I write Python.", "cites": ["python"]}]}
    (folder / "message-hello.json").write_text(json.dumps(note), encoding="utf-8")
    (root / "data" / "profile" / "skills.yaml").write_text("- {id: go, name: Go}\n", encoding="utf-8")
    capsys.readouterr()

    main(["jobs"])
    assert "globex-backend-engineer: its message message-hello.json no longer passes the trace check" in capsys.readouterr().out


def test_a_contacts_title_backs_nothing_and_their_name_only_a_letter_or_a_message(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, **PROFILE)
    folder = add_globex(root)
    main(["contact", "globex", "--file", write(root, "c.json", {"name": "Dana Scully", "title": "Recruiter, ex-Stripe"})])
    (folder / "message-hello.json").write_text(json.dumps({"paragraphs": [{"text": "At Stripe I wrote Python.", "cites": ["job", "python"]}]}),
                                               encoding="utf-8")
    (folder / "answers.json").write_text(json.dumps({"answers": [{"question": "Who referred you?", "answer": [
        {"text": "Dana Scully referred me.", "cites": ["job"]}]}]}), encoding="utf-8")
    capsys.readouterr()

    assert main(["trace", str(folder / "message-hello.json")]) == 1
    assert "Stripe" in capsys.readouterr().out
    assert main(["trace", str(folder / "answers.json")]) == 1


def test_a_cover_letter_may_name_a_saved_contact(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, **PROFILE)
    folder = add_globex(root)
    (folder / "cover.json").write_text(json.dumps({"paragraphs": [{"text": "I apply after a talk with Dana.", "cites": ["job"]}]}), encoding="utf-8")
    capsys.readouterr()

    assert main(["trace", str(folder / "cover.json")]) == 1
    main(["contact", "globex", "--file", write(root, "c.json", {"name": "Dana Scully"})])
    assert main(["trace", str(folder / "cover.json")]) == 0


def test_a_message_may_state_work_authorization_from_preferences_but_not_mix_it_with_the_profile(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, **PROFILE, preferences="work_authorization: Pakistani citizen, needs UK sponsorship\n")
    folder = add_globex(root)
    note = {"paragraphs": [{"text": "I would need UK sponsorship.", "cites": ["preferences"]}]}
    (folder / "message-recruiter.json").write_text(json.dumps(note), encoding="utf-8")
    capsys.readouterr()

    assert main(["trace", str(folder / "message-recruiter.json")]) == 0
    note["paragraphs"][0]["cites"] = ["preferences", "python"]
    (folder / "message-recruiter.json").write_text(json.dumps(note), encoding="utf-8")
    assert main(["trace", str(folder / "message-recruiter.json")]) == 1
    assert "Split it into two lines" in capsys.readouterr().out
