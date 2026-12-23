"""The search's commands: filters, add-company, add-feed and scan."""

import json
from pathlib import Path

from jobfarming.jobs import load_job
from jobfarming.output import (
    cant,
    fail,
    open_job,
    passed_and_skipped,
    plural,
    read_description,
    verb,
)
from jobfarming.profile import ProfileInvalid, load_profile
from jobfarming.search.feeds import FEEDS, FeedError, add_feed
from jobfarming.search.filters import passes_filters
from jobfarming.search.scan import CLOSED_KEPT_DAYS, BoardFailure, ScanError, add_company, remove_company, scan


def _filters(root: Path, job: str) -> int:
    opened = open_job(root, job, lambda folder: (load_job(folder), read_description(folder), load_profile(root)))
    if opened is None:
        return 1
    _, state, description, profile = opened
    _, hits = passes_filters({**state, "description": description}, profile.preferences)
    for hit in hits:
        if hit.forces_skip:
            print(f"[SKIP] {hit.reason} Deal-breaker: {json.dumps(hit.deal_breaker, ensure_ascii=False)}")
        else:
            print(f"[WARN] {hit.reason}")
    if not hits:
        print("[OK] The job passes your search filters. Deal-breakers such as location and pay are judged in the fit report.")
    return 0


def _add_company(root: Path, link: str, name: str | None) -> int:
    try:
        tracked = add_company(root, link, name)
    except ScanError as e:
        return fail(f"[FAIL] {e}")
    except OSError as e:
        return fail(cant("write", e, "data/companies.yaml"))
    if isinstance(tracked, BoardFailure):
        return fail(f"[FAIL] {tracked.message} Nothing was saved.")
    if tracked.postings is None:
        print(f"[OK] {tracked.name} is already tracked ({tracked.link}); nothing was changed.")
        return 0
    count = plural(tracked.postings, "open posting")
    then = ("If the company is hiring, its jobs may have moved to another job system: check its careers page, and track that "
            "board instead." if tracked.postings == 0 else "Run `uv run jobfarming scan` to add the new ones to your pipeline.")
    print(f"[OK] Tracking {tracked.name} ({tracked.link}): {count} right now. {then}")
    return 0


def _add_feed(root: Path, name: str) -> int:
    try:
        fid, added = add_feed(root, name)
    except FeedError as e:
        return fail(f"[FAIL] {e}")
    except OSError as e:
        return fail(cant("write", e, "data/feeds.yaml"))
    feed = FEEDS[fid]
    if not added:
        print(f"[OK] {feed.name} is already read in each scan; nothing was changed.")
        return 0
    print(f"[OK] Reading {feed.name} ({feed.home}) in each scan. Its postings say where they came from: a feed's location is "
          "often broader than the employer's.")
    return 0


def _scan(root: Path) -> int:
    try:
        report = scan(root, reading=lambda what: print(f"Reading {what}...", flush=True),
                      progress=lambda how: print(f"  {how}", flush=True))
    except (ScanError, ProfileInvalid) as e:
        return fail(f"[FAIL] {e}")
    except OSError as e:
        return fail(cant("read or write", e, "the data folder"))
    for label, postings in (("NEW", report.added), ("PASSES NOW", report.rechecked)):
        for found in postings:  # the skipped ones only as a count: their reasons are in the pipeline
            if found.filter == "passed":
                says = f"says {found.via}" if found.via else ""
                where = f" ({', '.join(part for part in (found.location, says) if part)})" if found.location or says else ""
                print(f"[{label}] {found.company}: {found.role}{where} {found.url}")
    for company, message in report.partial:
        print(f"[NOTE] {company}: {message}")
    if report.added:
        passed, skipped = passed_and_skipped(report.added)
        print(f"{plural(len(report.added), 'new posting')}: {passed} passed your search filters, and "
              f"{skipped} {verb(skipped, 'was', 'were')} skipped by them (each with its reason in data/pipeline.yaml).")
    elif report.failed and not report.read:
        print("No board or feed could be read, so nothing was added.")
    else:
        print("No new postings since your last scan.")
    if report.rechecked:
        passed, skipped = passed_and_skipped(report.rechecked)
        print(f"Postings found earlier, checked again with your search filters: {passed} {verb(passed, 'passes', 'pass')} now, and "
              f"{skipped} {verb(skipped, 'is', 'are')} skipped now (each with its reason in data/pipeline.yaml).")
    if report.saved_roles:
        n = report.saved_roles
        print(f"{plural(n, 'posting')} for {verb(n, 'a role', 'roles')} you've already saved {verb(n, 'was', 'were')} left out: a saved "
              "job has the same company and role (`uv run jobfarming jobs`).")
    if report.closed:
        print(f"{plural(report.closed, 'posting')} in your pipeline {verb(report.closed, 'was', 'were')} taken down from "
              f"{verb(report.closed, 'its board', 'their boards')}: {verb(report.closed, 'it is', 'each is')} marked `closed:` in "
              "data/pipeline.yaml.")
    if report.dropped:
        print(f"{plural(report.dropped, 'posting')} closed {CLOSED_KEPT_DAYS} or more days ago {verb(report.dropped, 'was', 'were')} "
              "removed from data/pipeline.yaml.")
    for company, message in report.failed:  # together at the end, each with its fix
        print(f"[FAIL] {company}: {message}")
    return 1 if report.failed else 0


def _remove_company(root: Path, which: str) -> int:
    try:
        removed = remove_company(root, which)
    except ScanError as e:
        return fail(f"[FAIL] {e}")
    except OSError as e:
        return fail(cant("write", e, "data/companies.yaml"))
    print(f"[OK] Stopped tracking {removed.name} ({removed.link}). Its postings stay in data/pipeline.yaml.")
    return 0


COMMANDS = {
    "filters": lambda root, args: _filters(root, args.job),
    "add-company": lambda root, args: _add_company(root, args.link, args.name),
    "remove-company": lambda root, args: _remove_company(root, args.company),
    "add-feed": lambda root, args: _add_feed(root, args.name),
    "scan": lambda root, args: _scan(root),
}
