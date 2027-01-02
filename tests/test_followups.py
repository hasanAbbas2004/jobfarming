"""What was sent is kept when an application goes out, the follow-up timing of every application still going, and the
interviews booked. Through the CLI."""

import json
from datetime import date, timedelta

import pytest
from test_cli import PYTHON, add_globex, repo

from jobfarming.jobs import load_job, set_status
from jobfarming.tools import main

TODAY = date.today()


def days_ago(n):
    return TODAY - timedelta(days=n)


def rendered_globex(root):
    folder = add_globex(root)
    (folder / "cover.json").write_text(json.dumps({"paragraphs": [{"text": "I write Python.", "cites": ["python"]}]}), encoding="utf-8")
    assert main(["render", str(folder / "cover.json")]) == 0
    return folder


def test_recording_applied_keeps_a_copy_of_what_was_sent(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, skills=PYTHON, contact="name: Maya Lin\n")
    folder = rendered_globex(root)
    capsys.readouterr()

    assert main(["status", "globex", "Applied"]) == 0
    sent = folder / "sent" / TODAY.isoformat()
    assert (sent / "cover.pdf").read_bytes() == (folder / "cover.pdf").read_bytes()
    assert not (sent / "cover.html").exists()  # the PDF is what was sent
    assert f"[KEPT] A copy of what you sent is in {sent}: cover.pdf." in capsys.readouterr().out


def test_a_copy_already_kept_is_never_replaced(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, skills=PYTHON, contact="name: Maya Lin\n")
    folder = rendered_globex(root)
    sent = folder / "sent" / TODAY.isoformat()
    sent.mkdir(parents=True)
    (sent / "cover.pdf").write_bytes(b"what I really sent")
    capsys.readouterr()

    assert main(["status", "globex", "Applied"]) == 0
    assert (sent / "cover.pdf").read_bytes() == b"what I really sent"
    assert "[KEPT]" not in capsys.readouterr().out


def test_follow_ups_come_due_on_their_timing(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, skills=PYTHON)
    jobs = root / "data" / "jobs"
    for company, status, ago in [("Globex", "Applied", 9), ("Acme", "Applied", 3), ("Initech", "Responded", 1),
                                 ("Hooli", "Rejected", 30), ("Umbrella", "Evaluated", 20)]:
        (root / "p.txt").write_text("text\n", encoding="utf-8")
        assert main(["add-job", "--company", company, "--role", "Engineer", "--description-file", "p.txt"]) == 0
        set_status(jobs / f"{company.lower()}-engineer", status, today=days_ago(ago))
    capsys.readouterr()

    assert main(["followups"]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert any(line.startswith("[OVERDUE] globex-engineer: Applied 9 days ago, no follow-up yet.") for line in lines)
    assert any(line.startswith("[WAITING] acme-engineer: Applied 3 days ago, no follow-up yet.") and (days_ago(3) + timedelta(days=7)).isoformat() in line
               for line in lines)
    assert any(line.startswith("[REPLY] initech-engineer: Responded 1 day ago") for line in lines)
    assert not any("hooli" in line or "umbrella" in line for line in lines)
    assert lines.index(next(x for x in lines if "initech" in x)) < lines.index(next(x for x in lines if "globex" in x))


def test_a_follow_up_sent_restarts_the_wait_and_two_unanswered_make_it_cold(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, skills=PYTHON)
    folder = add_globex(root)
    set_status(folder, "Applied", today=days_ago(30))
    main(["contact", "globex", "--file", str(_contact(root))])
    capsys.readouterr()

    assert main(["followed-up", "globex"]) == 0
    assert load_job(folder)["follow_ups"] == [{"date": TODAY.isoformat()}]
    assert "[OK] Noted a follow-up to Globex, Backend Engineer today" in capsys.readouterr().out
    main(["followups"])
    out = capsys.readouterr().out
    assert "[WAITING] globex-backend-engineer: Applied 30 days ago, 1 follow-up, the last today." in out
    assert "Dana Scully (Recruiter)" in out

    (folder / "state.yaml").write_text(f"company: Globex\nrole: Backend Engineer\nadded: '{days_ago(31)}'\noutputs: []\n"
                                       f"status: Applied\nhistory:\n- {{date: '{days_ago(30)}', status: Applied}}\n"
                                       f"follow_ups:\n- {{date: '{days_ago(20)}'}}\n- {{date: '{days_ago(10)}'}}\n", encoding="utf-8")
    main(["followups"])
    assert "[COLD] globex-backend-engineer: Applied 30 days ago, 2 follow-ups with no answer." in capsys.readouterr().out


def _contact(root):
    path = root / "dana.json"
    path.write_text(json.dumps({"name": "Dana Scully", "title": "Recruiter"}), encoding="utf-8")
    return path


INVITE = """BEGIN:VCALENDAR\r
VERSION:2.0\r
BEGIN:VEVENT\r
SUMMARY:Globex technical interview\r
DTSTART;TZID=Europe/Berlin:{day}T150000\r
DTEND;TZID=Europe/Berlin:{day}T160000\r
LOCATION:https://meet.example.com/abc-def\r
DESCRIPTION:Join here: https://meet.example.com/abc-def\\n Bring a lapt\r
 op.\r
END:VEVENT\r
END:VCALENDAR\r
"""


def test_an_invite_records_the_interview_and_moves_the_application_to_interview(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, skills=PYTHON)
    folder = add_globex(root)
    set_status(folder, "Applied", today=days_ago(10))
    day = TODAY + timedelta(days=5)
    (root / "invite.ics").write_text(INVITE.format(day=day.strftime("%Y%m%d")), encoding="utf-8", newline="")
    capsys.readouterr()

    assert main(["interview", "globex", "--file", "invite.ics"]) == 0
    out = capsys.readouterr().out
    assert f"[OK] Interview with Globex on {day.isoformat()} 15:00-16:00 (Europe/Berlin)" in out
    state = load_job(folder)
    assert state["status"] == "Interview"
    assert state["interviews"] == [{"start": f"{day.isoformat()}T15:00", "end": f"{day.isoformat()}T16:00", "zone": "Europe/Berlin",
                                    "title": "Globex technical interview", "link": "https://meet.example.com/abc-def"}]

    assert main(["interview", "globex", "--file", "invite.ics"]) == 0  # the same invite again
    assert len(load_job(folder)["interviews"]) == 1
    capsys.readouterr()
    main(["followups"])
    assert f"[INTERVIEW] globex-backend-engineer: {day.isoformat()} 15:00 (Europe/Berlin), in 5 days." in capsys.readouterr().out


def test_an_interview_can_be_given_without_an_invite_and_a_past_one_asks_for_a_thank_you(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, skills=PYTHON)
    folder = add_globex(root)
    yesterday = days_ago(1).isoformat()
    capsys.readouterr()

    assert main(["interview", "globex", "--when", f"{yesterday}T10:30"]) == 0
    assert load_job(folder)["interviews"] == [{"start": f"{yesterday}T10:30"}]
    capsys.readouterr()
    main(["followups"])
    assert "[THANK] globex-backend-engineer: interviewed 1 day ago" in capsys.readouterr().out

    assert main(["interview", "globex", "--when", "next tuesday"]) == 1
    assert "2026-12-30T15:00" in capsys.readouterr().out


def test_an_invite_with_no_event_is_refused_with_its_fix(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, skills=PYTHON)
    folder = add_globex(root)
    (root / "invite.ics").write_text("BEGIN:VCALENDAR\r\nEND:VCALENDAR\r\n", encoding="utf-8")
    capsys.readouterr()

    assert main(["interview", "globex", "--file", "invite.ics"]) == 1
    assert "no event" in capsys.readouterr().out
    assert "interviews" not in load_job(folder)


def test_a_posting_that_states_its_closing_date_is_listed_until_the_user_applies(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, skills=PYTHON)
    soon = TODAY + timedelta(days=4)
    for company, text in [("Globex", f"Backend Engineer. Apply by {soon.day} {soon.strftime('%B')} {soon.year}."),
                          ("Acme", f"Closing date: {soon.isoformat()}"), ("Initech", "No date here."),
                          ("Hooli", f"Deadline {(TODAY - timedelta(days=2)).isoformat()}")]:
        (root / "p.txt").write_text(text, encoding="utf-8")
        assert main(["add-job", "--company", company, "--role", "Engineer", "--description-file", "p.txt"]) == 0
    set_status(root / "data" / "jobs" / "acme-engineer", "Applied")
    capsys.readouterr()

    main(["followups"])
    out = capsys.readouterr().out
    assert f"[CLOSING] globex-engineer: the posting says it closes {soon.isoformat()}, in 4 days, and you haven't applied yet." in out
    assert "acme-engineer: the posting" not in out and "initech" not in out and "hooli-engineer: the posting" not in out


@pytest.mark.parametrize("wording", [
    "Applications close on {weekday} {date}",
    "Apply before {date}",
    "Last day to apply: {date}",
])
def test_a_posting_with_another_closing_date_wording_is_listed(tmp_path, monkeypatch, capsys, wording):
    root = repo(tmp_path, monkeypatch, skills=PYTHON)
    soon = TODAY + timedelta(days=4)
    text = wording.format(weekday=soon.strftime("%A"), date=f"{soon.day} {soon.strftime('%B')} {soon.year}")
    (root / "p.txt").write_text(text, encoding="utf-8")
    assert main(["add-job", "--company", "Globex", "--role", "Engineer", "--description-file", "p.txt"]) == 0
    capsys.readouterr()

    assert main(["followups"]) == 0
    assert f"[CLOSING] globex-engineer: the posting says it closes {soon.isoformat()}, in 4 days, and you haven't applied yet." in capsys.readouterr().out


@pytest.mark.parametrize("day, unambiguous", [
    (date(2026, 4, 6), "11 April 2026"),
    (date(2026, 10, 30), "4 November 2026"),
])
def test_a_posting_with_an_ambiguous_numeric_closing_date_is_not_listed(tmp_path, monkeypatch, capsys, day, unambiguous):
    # Exercise both interpretations of 04/11/2026, five days before each possible deadline.
    class FixedDate(date):
        @classmethod
        def today(cls):
            return cls(day.year, day.month, day.day)

    monkeypatch.setattr("jobfarming.followups.date", FixedDate)
    root = repo(tmp_path, monkeypatch, skills=PYTHON)
    for company, text in [("Globex", "Closing date: 04/11/2026"), ("Acme", f"Closing date: {unambiguous}")]:
        (root / "p.txt").write_text(text, encoding="utf-8")
        assert main(["add-job", "--company", company, "--role", "Engineer", "--description-file", "p.txt"]) == 0
    capsys.readouterr()

    assert main(["followups"]) == 0
    out = capsys.readouterr().out
    assert "globex-engineer" not in out
    assert f"[CLOSING] acme-engineer: the posting says it closes {(day + timedelta(days=5)).isoformat()}, in 5 days" in out


def test_an_interview_day_written_by_hand_is_read_as_a_day(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, skills=PYTHON)
    folder = add_globex(root)
    day = TODAY + timedelta(days=3)
    with (folder / "state.yaml").open("a", encoding="utf-8") as f:
        f.write(f"status: Interview\ninterviews:\n- start: {day.isoformat()}\n")
    capsys.readouterr()

    assert main(["followups"]) == 0
    assert f"[INTERVIEW] globex-backend-engineer: {day.isoformat()}, in 3 days." in capsys.readouterr().out


def test_an_interview_with_no_day_recorded_still_comes_due(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, skills=PYTHON)
    folder = add_globex(root)
    set_status(folder, "Interview", today=days_ago(9))
    capsys.readouterr()

    main(["followups"])
    assert "[OVERDUE] globex-backend-engineer: Interview 9 days ago, no follow-up yet, no interview day saved" in capsys.readouterr().out


def test_the_thank_you_follows_the_latest_interview_whatever_order_they_were_recorded_in(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, skills=PYTHON)
    folder = add_globex(root)
    (folder / "state.yaml").write_text(f"company: Globex\nrole: Backend Engineer\nadded: '{days_ago(20)}'\noutputs: []\n"
                                       f"status: Interview\nhistory:\n- {{date: '{days_ago(15)}', status: Interview}}\n"
                                       f"interviews:\n- {{start: '{days_ago(1)}T15:00'}}\n- {{start: '{days_ago(10)}T15:00'}}\n"
                                       f"follow_ups:\n- {{date: '{days_ago(5)}'}}\n", encoding="utf-8")
    capsys.readouterr()

    main(["followups"])
    assert "[THANK] globex-backend-engineer: interviewed 1 day ago" in capsys.readouterr().out


def test_an_interview_for_a_job_past_the_interview_stage_keeps_its_status(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, skills=PYTHON)
    folder = add_globex(root)
    set_status(folder, "Offer", today=days_ago(2))

    assert main(["interview", "globex", "--when", f"{(TODAY + timedelta(days=3)).isoformat()}T15:00"]) == 0
    assert load_job(folder)["status"] == "Offer"


def test_a_thank_you_sent_after_the_interview_stops_asking_for_one(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, skills=PYTHON)
    folder = add_globex(root)
    set_status(folder, "Applied", today=days_ago(10))
    assert main(["interview", "globex", "--when", f"{days_ago(1).isoformat()}T15:00"]) == 0
    assert main(["followed-up", "globex"]) == 0
    capsys.readouterr()

    main(["followups"])
    out = capsys.readouterr().out
    assert "[THANK]" not in out
    assert "[WAITING] globex-backend-engineer: Interview" in out and (TODAY + timedelta(days=7)).isoformat() in out


def test_an_answered_reply_waits_three_days_from_the_answer(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, skills=PYTHON)
    folder = add_globex(root)
    set_status(folder, "Responded", today=days_ago(2))
    assert main(["followed-up", "globex"]) == 0
    capsys.readouterr()

    main(["followups"])
    out = capsys.readouterr().out
    assert "[REPLY]" not in out
    assert "[WAITING] globex-backend-engineer: Responded 2 days ago, 1 follow-up, the last today." in out
    assert (TODAY + timedelta(days=3)).isoformat() in out


def test_a_follow_up_is_due_on_the_seventh_day_after_applying(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, skills=PYTHON)
    set_status(add_globex(root), "Applied", today=days_ago(7))
    capsys.readouterr()

    main(["followups"])
    assert "[DUE] globex-backend-engineer: Applied 7 days ago, no follow-up yet. Follow up today." in capsys.readouterr().out


def test_an_interview_time_that_isnt_one_is_refused(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, skills=PYTHON)
    folder = add_globex(root)
    capsys.readouterr()

    assert main(["interview", "globex", "--when", f"{TODAY.isoformat()}T25:99"]) == 1
    assert "isn't a day and time" in capsys.readouterr().out
    assert "interviews" not in load_job(folder)


def test_an_interview_given_by_hand_keeps_its_time_zone_and_stage(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, skills=PYTHON)
    folder = add_globex(root)
    day = (TODAY + timedelta(days=12)).isoformat()
    capsys.readouterr()

    assert main(["interview", "globex", "--when", f"{day}T15:00", "--zone", "Europe/London", "--stage", "hiring-manager"]) == 0
    assert f"[OK] Interview with Globex on {day} 15:00 (Europe/London), the hiring manager stage." in capsys.readouterr().out
    assert load_job(folder)["interviews"] == [{"start": f"{day}T15:00", "zone": "Europe/London", "stage": "hiring-manager"}]

    assert main(["interview", "globex", "--when", f"{day}T17:00+01:00"]) == 0
    assert load_job(folder)["interviews"][-1] == {"start": f"{day}T17:00", "zone": "UTC+01:00"}
    assert main(["interview", "globex", "--when", f"{day}T18:00", "--stage", "lunch"]) == 1


def test_an_interview_long_past_is_noted_and_asks_for_no_thank_you(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, skills=PYTHON)
    add_globex(root)
    capsys.readouterr()

    assert main(["interview", "globex", "--when", "2020-01-06T15:00"]) == 0
    assert "[NOTE] 2020-01-06 has passed: it is saved as an interview already held." in capsys.readouterr().out
    main(["followups"])
    out = capsys.readouterr().out
    assert "[THANK]" not in out and "globex-backend-engineer" in out


def test_a_second_follow_up_noted_the_same_day_counts_once(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, skills=PYTHON)
    folder = add_globex(root)
    set_status(folder, "Applied", today=days_ago(10))
    assert main(["followed-up", "globex"]) == 0
    capsys.readouterr()

    assert main(["followed-up", "globex"]) == 0
    assert "A follow-up to Globex today was already noted; nothing was changed." in capsys.readouterr().out
    assert len(load_job(folder)["follow_ups"]) == 1


def test_only_the_application_email_is_kept_with_what_was_sent_not_other_drafts(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, skills=PYTHON, contact="name: Maya Lin\n")
    folder = rendered_globex(root)
    for purpose in ("application", "recruiter"):
        (folder / f"message-{purpose}.json").write_text(json.dumps({"paragraphs": [{"text": "I write Python.", "cites": ["python"]}]}),
                                                         encoding="utf-8")
        assert main(["render", str(folder / f"message-{purpose}.json")]) == 0

    assert main(["status", "globex", "Applied"]) == 0
    sent = folder / "sent" / TODAY.isoformat()
    assert (sent / "message-application.txt").is_file()
    assert not (sent / "message-recruiter.txt").exists()


def test_moving_an_application_back_to_an_earlier_stage_says_so(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, skills=PYTHON)
    folder = add_globex(root)
    set_status(folder, "Interview")
    capsys.readouterr()

    assert main(["status", "globex", "Applied"]) == 0
    assert "[NOTE] It was at Interview, a later stage than Applied. If that was a slip, run `status globex-backend-engineer Interview`." \
        in capsys.readouterr().out
    assert main(["status", "globex", "Rejected"]) == 0
    assert "[NOTE]" not in capsys.readouterr().out


def test_an_interview_with_no_day_asks_for_it_and_an_offer_lists_no_old_interviews_as_coming(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, skills=PYTHON)
    folder = add_globex(root)
    set_status(folder, "Interview", today=days_ago(1))
    capsys.readouterr()

    main(["followups"])
    assert "no interview day saved: give it with `interview globex-backend-engineer --when`" in capsys.readouterr().out

    assert main(["interview", "globex", "--when", f"{(TODAY + timedelta(days=4)).isoformat()}T10:00"]) == 0
    set_status(folder, "Offer")
    capsys.readouterr()
    main(["followups"])
    assert "[INTERVIEW]" not in capsys.readouterr().out
