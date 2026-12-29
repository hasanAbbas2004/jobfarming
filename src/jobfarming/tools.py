"""The tools the /jobfarming skill runs, as `python -m jobfarming <tool>`: nobody types them. Each feature owns its tools;
this only parses the arguments and hands them to the one named."""

import argparse
import os
import sys
from pathlib import Path

from jobfarming import setup
from jobfarming.basics import NAMES_EXAMPLE


def data_home() -> Path:
    """Where the user's files live: JOBFARMING_HOME, or a jobfarming folder in their home folder. Never the plugin's own
    folder, which each update replaces, nor the folder Claude happens to run in."""
    return Path(os.environ.get("JOBFARMING_HOME") or Path.home() / "jobfarming").expanduser()


def main(argv: list[str] | None = None) -> int:
    # Windows consoles default to a legacy codepage: profile text in any script must print, never crash.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure") and (stream.encoding or "").lower().replace("-", "") != "utf8":
            stream.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(prog="jobfarming")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("setup", help="Create the data area, download Chromium (it prints the PDFs), then run the health check.")
    sub.add_parser("doctor", help="Check that everything is ready to use.")
    sub.add_parser("validate", help="Check the profile and list every problem with its file and entry.")
    log = sub.add_parser("log", help="Add one entry to the profile, or one bullet to a role, project or education entry. Refuses if it would break the profile.")
    log.add_argument("file", help="A JSON file holding the entry and where it goes.")
    sub.add_parser("thin", help="List the parts of the profile that lack detail: bullets with no number, skills with no proof, no stories, missing preferences.")
    trace = sub.add_parser("trace", help="Check that every line in a generated JSON document is backed by the entries it cites.")
    trace.add_argument("file")
    render = sub.add_parser("render", help="Render a document (JSON) next to it: a CV or cover letter as PDF and HTML, application answers as text. Refuses if any line fails the trace check.")
    render.add_argument("file")
    sub.add_parser("check-import", help="List every fact in the profile that isn't in the CV it was imported from.")
    add_job = sub.add_parser("add-job", help="Save a job description in its own folder, data/jobs/<company-role>/. Reuses the folder if the job is already there.")
    add_job.add_argument("--company", help="Needed with --description-file (or in --names-file). With --url, overrides the posting's company.")
    add_job.add_argument("--role", help="Needed with --description-file (or in --names-file). With --url, overrides the posting's title.")
    given = add_job.add_mutually_exclusive_group(required=True)
    given.add_argument("--description-file", help="A text file holding the job description exactly as given.")
    given.add_argument("--url", help="A posting link on a job system jobfarming reads, such as Greenhouse, Lever or Workday: the description is read from the job system's API.")
    add_job.add_argument("--link", help="With --description-file: the posting's link, saved with the job (not fetched).")
    add_job.add_argument("--names-file", help=f"A JSON file such as {NAMES_EXAMPLE.replace('%', '%%')}: the company and role, "
                         "kept off the command line. --company and --role win over it.")
    fit = sub.add_parser("fit", help="Check a job's fit.json and render it to fit.html. Refuses if anything in it fails.")
    fit.add_argument("job", help="The job's name, like globex-backend-engineer, or its folder.")
    prep = sub.add_parser("prep", help="Check a job's prep.json and render it to prep.html. Refuses if anything in it fails.")
    prep.add_argument("job", help="The job's name, such as globex-backend-engineer, or its folder.")
    prep.add_argument("--stage", default="technical", help="technical (prep.json), or hr, hiring-manager, behavioural or final (prep-<stage>.json).")
    mock = sub.add_parser("mock", help="Check the notes of a mock interview and render them to HTML next to them. Refuses if a better answer isn't backed by the profile.")
    mock.add_argument("file", help="The session's file, like data/jobs/globex-backend-engineer/mock-2026-12-19.json.")
    check = sub.add_parser("check-open", help="Check whether a saved job's posting is still open, and note it in its state.yaml.")
    check.add_argument("job", help="The job's name, like globex-backend-engineer, or its folder.")
    status = sub.add_parser("status", help="Record where an application stands, with the day, in the job's state.yaml.")
    status.add_argument("job", help="The job's folder name, like globex-backend-engineer, or its folder.")
    status.add_argument("status", help="One of: Evaluated, Applied, Responded, Assessment, Interview, Offer, Hired, Rejected, Discarded.")
    noted = status.add_mutually_exclusive_group()
    noted.add_argument("--note", help="A short note kept with this change, such as who you spoke to.")
    noted.add_argument("--note-file", help="A UTF-8 text file holding the note, kept off the command line.")
    suggest = sub.add_parser("companies", help="Find companies to track: by the kinds of job and the countries they hire for, by name, or by the titles they hire for now.")
    suggest.add_argument("--file", help='A JSON file such as {"kinds": ["product"], "countries": ["GB"]}, each part optional; "skip": 50 for the next ones. Or {"name": "Globex"}, or {"titles": ["Product Manager"], "remote": true}.')
    several = sub.add_parser("add-companies", help="Track several companies from that list at once.")
    several.add_argument("--file", required=True, help='A JSON list of their board links, like ["https://jobs.lever.co/acme"].')
    batch = sub.add_parser("add-jobs", help="Save up to 10 postings by their links in one go, leaving out those closed or ruled out by the search filters.")
    batch.add_argument("--file", required=True, help='A JSON list of links, like ["https://jobs.lever.co/acme/1"].')
    sub.add_parser("matches", help="List the postings waiting in the pipeline that pass the search filters as they are now, the last found first.")
    filters = sub.add_parser("filters", help="Check a saved job against the search filters in preferences.yaml, before judging its fit.")
    filters.add_argument("job", help="The job's name, like globex-backend-engineer, or its folder.")
    sub.add_parser("jobs", help="List every saved job: company, role, verdict, status and the day it last changed.")
    feed = sub.add_parser("add-feed", help="Read a job feed, a site listing postings from many companies, in each scan: "
                          "Remotive, Himalayas, RemoteOK, Jobicy, We Work Remotely, Working Nomads or Hacker News.")
    feed.add_argument("name", help="The feed's name, such as Remotive or \"We Work Remotely\".")
    company = sub.add_parser("add-company", help="Track a company's job board on a job system jobfarming reads, such as Greenhouse, Lever or Workday, after checking its jobs can be read.")
    company.add_argument("link", help="The board's link, like https://jobs.lever.co/acme (a posting's link works too).")
    company.add_argument("--name", help="The company's name, if the board doesn't give it.")
    removing = sub.add_parser("remove-company", help="Stop tracking a company's board, by its name or board link, keeping the rest of data/companies.yaml.")
    removing.add_argument("company", help="The company's name as tracked, or its board link.")
    sub.add_parser("scan", help="Read every tracked company's board and add the postings not seen before to data/pipeline.yaml.")
    importer = sub.add_parser("import-career-ops", help="Import a job search kept in career-ops: one job for each application "
                              "in its tracker, with its status and history. Jobs already saved are left as they are.")
    importer.add_argument("path", help="The folder career-ops is installed in.")
    contact = sub.add_parser("contact", help="Save someone met for a job (a recruiter, a hiring manager, a referral) with the job.")
    contact.add_argument("job", help="The job's name, like globex-backend-engineer, or its folder.")
    contact.add_argument("--file", required=True, help='A JSON file such as {"name": "Dana Scully", "title": "Recruiter"}, kept off the command line.')
    contacts = sub.add_parser("contacts", help="List every contact saved with a job.")
    contacts.add_argument("--vcard", action="store_true", help="Also write them all to data/contacts.vcf, for an address book.")
    sub.add_parser("followups", help="List each application still going that needs a follow-up, a reply or a thank-you note, and the interviews booked.")
    followed = sub.add_parser("followed-up", help="Note that the user followed up on a job today.")
    followed.add_argument("job", help="The job's name, like globex-backend-engineer, or its folder.")
    followed.add_argument("--note-file", help="A UTF-8 text file holding a note, such as who was written to.")
    interview = sub.add_parser("interview", help="Save an interview booked for a job, from the invite's .ics file or its day and time.")
    interview.add_argument("job", help="The job's name, like globex-backend-engineer, or its folder.")
    when = interview.add_mutually_exclusive_group(required=True)
    when.add_argument("--file", help="The invite's .ics file.")
    when.add_argument("--when", help="The day and time, such as 2026-12-30T15:00 (or 2026-12-30T15:00+01:00).")
    interview.add_argument("--zone", help="The time zone the time is in, such as Europe/London.")
    interview.add_argument("--stage", help="The interview's stage: technical, hr, hiring-manager, behavioural or final.")
    sub.add_parser("insights", help="Read across every saved job: how far applications get, whether the verdicts predict the answers, the top gaps.")
    discovering = sub.add_parser("discover", help="Look for a company's job board, by its name, on the job systems jobfarming reads. Saves nothing.")
    discovering.add_argument("company", nargs="?", help="The company's name, such as \"Globex Corp\".")
    discovering.add_argument("--company-file", help="A text file whose first line is the company's name (for a name taken from a posting).")
    form = sub.add_parser("form", help="Read a saved job's application form for its questions (Greenhouse publishes them), into form.json.")
    form.add_argument("job", help="The job's name, like globex-backend-engineer, or its folder.")
    ats = sub.add_parser("ats", help="Check that an applicant tracking system will read a job's rendered CV, and which backed requirements it misses.")
    ats.add_argument("target", help="The job's name, like globex-backend-engineer, or a CV page (.html).")
    postings = sub.add_parser("add-postings", help="Add postings found anywhere else (a LinkedIn alert, a link a friend sent) to the pipeline, checked by the search filters.")
    postings.add_argument("--file", required=True, help="A JSON list of postings, each its url, company and role, and maybe location and via.")
    finding = sub.add_parser("find", help="Search a public list of open jobs, at companies not tracked too, by title, and add the newest that pass the search filters to the pipeline.")
    finding.add_argument("--file", help='A JSON file such as {"titles": ["Product Manager"], "remote": true, "countries": ["GB"], "days": 30}, each part optional. Without titles, the title_keywords in preferences.')
    offer = sub.add_parser("offer", help="Save an offer with its job, set the job to Offer, and set the pay against the minimum in preferences.")
    offer.add_argument("job", help="The job's name, like globex-backend-engineer, or its folder.")
    offer.add_argument("--file", required=True, help='A JSON file such as {"amount": 66000, "currency": "EUR", "period": "year"}.')
    sponsor = sub.add_parser("sponsor", help="Look a company up on the UK's register of licensed visa sponsors.")
    sponsor.add_argument("company", nargs="?", help="The company's name, ideally its legal name, such as \"Globex Ltd\".")
    sponsor.add_argument("--company-file", help="A text file whose first line is the company's name (for a name taken from a posting).")
    args = parser.parse_args(argv)
    if args.command == "add-job" and args.link is not None and args.url is not None:
        add_job.error("--link goes with --description-file. With --url, the link is already saved.")

    root = data_home()
    return _commands(args.command)[args.command](root, args)


def _commands(command: str) -> dict:
    """The commands, by name, from the features that own them. `setup` and `doctor` must run without the dependencies,
    which every other feature needs, so the others are imported only when one of them runs."""
    if command in setup.COMMANDS:
        return setup.COMMANDS
    from jobfarming import career_ops, contacts, followups, insights, job_commands, offers, profile_commands
    from jobfarming.documents import commands as documents
    from jobfarming.search import commands as search

    return {**profile_commands.COMMANDS, **documents.COMMANDS, **job_commands.COMMANDS, **search.COMMANDS, **career_ops.COMMANDS, **contacts.COMMANDS, **followups.COMMANDS, **insights.COMMANDS, **offers.COMMANDS}

