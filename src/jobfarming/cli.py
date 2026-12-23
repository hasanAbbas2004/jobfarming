"""Command line entry point: `uv run jobfarming <command>`. Each feature owns its commands; this only parses the command
line and hands it to the one named."""

import argparse
import sys
from pathlib import Path

from jobfarming import setup
from jobfarming.basics import NAMES_EXAMPLE


def _repo_root(start: Path) -> Path | None:
    """The jobfarming checkout containing `start`, so data never lands in a subfolder."""
    for folder in (start, *start.parents):
        project = folder / "pyproject.toml"
        if project.is_file() and 'name = "jobfarming"' in project.read_text(encoding="utf-8"):
            return folder
    return None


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
    filters = sub.add_parser("filters", help="Check a saved job against the search filters in preferences.yaml, before judging its fit.")
    filters.add_argument("job", help="The job's name, like globex-backend-engineer, or its folder.")
    sub.add_parser("jobs", help="List every saved job: company, role, verdict, status and the day it last changed.")
    feed = sub.add_parser("add-feed", help="Read a job feed, a site listing postings from many companies, in each scan: "
                          "Remotive, Himalayas, RemoteOK, Jobicy, We Work Remotely or Working Nomads.")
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
    args = parser.parse_args(argv)
    if args.command == "add-job" and args.link is not None and args.url is not None:
        add_job.error("--link goes with --description-file. With --url, the link is already saved.")

    root = _repo_root(Path.cwd())
    if root is None:
        print("[FAIL] Run this from inside your jobfarming folder (the cloned repo).")
        return 1
    return _commands(args.command)[args.command](root, args)


def _commands(command: str) -> dict:
    """The commands, by name, from the features that own them. `setup` and `doctor` must run without the dependencies,
    which every other feature needs, so the others are imported only when one of them runs."""
    if command in setup.COMMANDS:
        return setup.COMMANDS
    from jobfarming import career_ops, job_commands, profile_commands
    from jobfarming.documents import commands as documents
    from jobfarming.search import commands as search

    return {**profile_commands.COMMANDS, **documents.COMMANDS, **job_commands.COMMANDS, **search.COMMANDS, **career_ops.COMMANDS}


if __name__ == "__main__":
    sys.exit(main())
