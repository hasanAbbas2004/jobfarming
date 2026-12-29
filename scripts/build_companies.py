"""Rebuild src/jobfarming/search/companies.csv, the companies jobfarming suggests tracking. For maintainers:

    uv run python scripts/build_companies.py

It picks companies from Stapply's public job files (their rights in them are CC0): hiring now, with remote jobs, and with a
real mix of titles, which leaves out boards that post one job in every city. Then it opens each board with jobfarming's own
reader, a second apart on each job system, and keeps only those that can be read and have a job open. About 25 minutes. It leaves the
list as it was if many boards couldn't be opened, as when the connection drops."""

import csv
import io
import re
import sys
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from pathlib import Path

import duckdb

from jobfarming.basics import one_line, write_atomic
from jobfarming.search.companies import FILE, KINDS
from jobfarming.search.fetch import Board, open_board, patient, read_board
from jobfarming.search.find import SOURCE
from jobfarming.search.job_systems import find_board

# Not Workday: a scan waits 20 seconds between two requests to it, so a few dozen would take an hour. Not Gem: its file is empty.
SYSTEMS = ("greenhouse", "ashby", "lever", "recruitee", "teamtailor", "smartrecruiters", "breezy", "bamboohr", "personio", "rippling", "pinpoint")
LEAST_OFFICE, LEAST_REMOTE, LEAST_RECENT, MOST_JOBS = 8, 3, 3, 500
MOST_ON_A_SYSTEM = 450  # those with the most remote jobs: each takes about 3 seconds to open
STAFFING = re.compile(r"\b(?:staffing|recruit(?:ment|ing|ers?)|headhunt\w*|talent (?:pool|network|solutions)|outsourc\w*|clients?|demo|sandbox|test|manpower|staff|recruit"
                      r"|hire hangar|onhires|recruitgo|scale army|smart working solutions|wing assistant)\b", re.I)
REMOTE = re.compile(r"\bremote\b", re.I)
NOT_THE_NAME = re.compile(r"\s*(?:\((?:production|careers)\)|\bcareers?(?: page)?$|,? company no\b.*|,? vat (?:no|number)\b.*)", re.I)
NO_NAME = re.compile(r"(?:jobs?|careers?|\S+\.jobs\.personio\.\w+)?", re.I)  # the job system's words, not a company's


def called(names: Counter, slug: str) -> str:
    """A company's name as its postings give it, without what isn't part of it; else as its board's address does."""
    name = NOT_THE_NAME.sub("", names.most_common(1)[0][0]).strip()
    return " ".join(word.capitalize() for word in re.split(r"[-_]+", slug)) if NO_NAME.fullmatch(name) else name


def candidates() -> list[dict]:
    db = duckdb.connect()
    db.execute("install httpfs; load httpfs")
    query = f"""select url, company, title, location, country_iso, is_remote or workplace_type = 'remote', left(posted_at, 10)
                from read_parquet('{SOURCE}$system/jobs.parquet') where is_stale is not true"""
    with ThreadPoolExecutor(4) as pool:
        answers = pool.map(lambda s: db.cursor().execute(query.replace("$system", s)).fetchall(), SYSTEMS)
    since, boards = (date.today() - timedelta(days=45)).isoformat(), {}
    for url, company, title, location, country, remote, posted in (row for rows in answers for row in rows):
        found = find_board(url or "")
        if not found or not found[1].name or not title:
            continue
        b = boards.setdefault(found[1].link.lower(), {"link": found[1].link, "slug": found[1].name, "system": found[0].name, "names": Counter(), "titles": set(), "jobs": 0,
                                                      "remote": 0, "recent": 0, "kinds": Counter(), "places": {}, "countries": Counter(), "undated": 0})
        if name := one_line(company):
            b["names"][name] += 1
        b["titles"].add(title.casefold())
        b["jobs"] += 1
        b["remote"] += bool(remote or REMOTE.search(location or ""))
        b["recent"] += (posted or "") >= since
        b["undated"] += not posted
        b["countries"][country] += bool(country)
        for kind, pattern in KINDS.items():
            if pattern.search(title):
                b["kinds"][kind] += 1
                b["places"].setdefault(kind, Counter())[country] += bool(country)
    kept = [b for b in boards.values() if b["names"] and b["remote"] >= LEAST_REMOTE and b["jobs"] <= MOST_JOBS and len(b["titles"]) >= 0.6 * b["jobs"]
            and sum(b["kinds"].values()) >= max(LEAST_OFFICE, 0.4 * b["jobs"]) and b["recent"] + b["undated"] >= LEAST_RECENT
            and not STAFFING.search(b["names"].most_common(1)[0][0])]
    return sorted(kept, key=lambda b: -b["remote"])


def opens(boards: list[dict], said: threading.Lock) -> list[dict]:
    good = []
    for n, b in enumerate(boards, 1):
        board = read_board(b["link"], patient(open_board, time.sleep), whole=False)
        if isinstance(board, Board) and board.count:
            good.append(b)
        time.sleep(1)
        if n % 50 == 0:
            with said:
                print(f"{b['system']}: {n} of {len(boards)} opened, {len(good)} good", flush=True)
    return good


def main() -> int:
    found = candidates()
    by_system: dict = {}
    for b in found:
        if len(by_system.setdefault(b["system"], [])) < MOST_ON_A_SYSTEM:
            by_system[b["system"]].append(b)
    tried = sum(map(len, by_system.values()))
    print(f"{len(found)} candidates, {tried} to open: {({s: len(v) for s, v in by_system.items()})}", flush=True)
    said = threading.Lock()
    with ThreadPoolExecutor(len(by_system) or 1) as pool:
        good = {b["link"] for boards in pool.map(lambda v: opens(v, said), by_system.values()) for b in boards}
    if len(good) < 0.8 * tried or not good:
        print(f"Only {len(good)} of {tried} boards opened, so the list was left as it was. Check the connection and run this again.")
        return 1
    text = io.StringIO()
    rows = csv.writer(text, lineterminator="\n")
    rows.writerow(["name", "board", "kinds", "countries"])
    for b in (b for b in found if b["link"] in good):
        kinds = []
        for kind in (kind for kind, n in b["kinds"].most_common() if n >= 2):
            places = ",".join(country for country, n in b["places"][kind].most_common() if n)
            kinds.append(f"{kind}:{places}" if places else kind)
        countries = [country for country, n in b["countries"].most_common() if n]
        rows.writerow([called(b["names"], b["slug"]), b["link"], " ".join(kinds), " ".join(countries)])
    write_atomic(Path(FILE), text.getvalue().encode("utf-8"))
    print(f"{len(good)} companies written to {FILE}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
