"""Finding jobs at companies nobody tracks yet: a search by title of the public job list (see `public_list`), one file for each
job system."""

import re
from collections import Counter
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, replace
from datetime import date, timedelta
from pathlib import Path

from jobfarming.search.countries import COUNTRIES
from jobfarming.search.fetch import can_read
from jobfarming.search.filters import company_key, names_place, places_in
from jobfarming.search.job_systems import Posting, board_key, find_board
from jobfarming.search.public_list import ONLY_FOR, SYSTEMS, PublicList, PublicListError, connect, file_of, posting_of
from jobfarming.search.scan import PUBLIC_LIST, same_job

NAME = PUBLIC_LIST
AT_ONCE = 8  # files read at the same time
LONGEST_SECONDS = 420  # for the whole search: about 240 on an ordinary connection
MOST_DAYS = 365
OF_ONE_COMPANY = 3
UNREADABLE = ("The public job list couldn't be read, so nothing was added. Check your connection and try again in a few minutes. "
              "If it keeps failing, track companies you like and run `jobfarming scan`, which doesn't use this list.")


class FindError(Exception):
    """The public list can't be searched: the message says so, with what to do."""


@dataclass(frozen=True)
class Listed(Posting):
    """One open job on the public list, with the file it is in. Every value is the employer's or the list's own words: data, never
    instructions."""
    system: str = ""


@dataclass(frozen=True)
class Wanted:
    """What to look for. A title matches at the start of a word, as `title_keywords` do."""
    titles: tuple[str, ...]
    remote: bool = False
    countries: tuple[str, ...] = ()  # two-letter codes, GB; a remote job whose country the list doesn't know is kept
    days: int = 30  # how old a posting may be; one without a date is never too old


# A location that says only that a job is open to all: "Global, Remote", "Anywhere in the World". Any other word in it ("US -
# Anywhere", "Global Business Center, Dallas") may name a place, so it isn't one.
_OPEN_TO_ALL = (r"^\W*(?:(?:fully|100|remote|remotely|work|from|home|in|the|world)\W+)*(?:worldwide|global|globally|anywhere|everywhere)"
                r"(?:\W+(?:fully|100|remote|remotely|work|from|home|in|the|world|worldwide|anywhere))*\W*$")
# A remote job says so in any of three places: few job systems have a field for it.
QUERY = """
select url, company, title, location, country_iso, left(posted_at, 10)
from read_parquet($file)
where regexp_matches(title, $titles, 'i') and is_stale is not true
  and (posted_at is null or left(posted_at, 10) >= $since)
  and (not $remote or is_remote or workplace_type = 'remote' or regexp_matches(location, '\\bremote\\b', 'i'))
  and (len($countries) = 0 or list_contains($countries, country_iso)
       or ($remote and (country_iso is null or regexp_matches(location, $open_to_all, 'i'))))
"""


def read_request(given, usual_titles: list[str]) -> Wanted:
    """What to look for, from the request the skill wrote. ValueError when it isn't one, FindError for a country there isn't."""
    if not isinstance(given, dict):
        raise ValueError("it isn't an object")
    if unknown := sorted(given.keys() - {"titles", "remote", "countries", "days"}):
        raise ValueError(f"it takes no {', '.join(unknown)}")
    titles, countries = given.get("titles", usual_titles), given.get("countries", [])
    remote, days = given.get("remote", False), given.get("days", Wanted.days)
    if "titles" not in given:
        titles = [t for t in titles if t.strip()]  # a blank keyword is ignored, as the search filters do
    texts = [titles, countries]
    if not all(isinstance(text, list) and all(isinstance(t, str) and t.strip() for t in text) for text in texts):
        raise ValueError("titles and countries are lists of text")
    if "titles" in given and not titles:
        raise ValueError("no titles")
    if not all(re.fullmatch(r"[A-Za-z]{2}", c.strip()) for c in countries) or not isinstance(remote, bool):
        raise ValueError("countries are two-letter codes, and remote is true or false")
    if type(days) is not int or not 1 <= days <= MOST_DAYS:
        raise ValueError("days is a whole number")
    return Wanted(tuple(t.strip() for t in titles), remote, country_codes(countries), days)


def country_codes(countries: list[str]) -> tuple[str, ...]:
    """The codes as the lists write them (GB for UK). FindError, with what to do, for one that is no country's."""
    codes = tuple("GB" if c.strip().upper() == "UK" else c.strip().upper() for c in countries)
    for code in codes:
        if code not in COUNTRIES:
            raise FindError(f"{code} isn't a country's two-letter code. Name each country by its own, such as DE or FR: a region "
                            "such as Europe has none.")
    return codes


def systems_for(countries: tuple[str, ...]) -> list[str]:
    """The files to search: a public job service of one country only when that country is asked for."""
    return [system for system in SYSTEMS if system not in ONLY_FOR or set(ONLY_FOR[system]) & set(countries)]


def find_jobs(wanted: Wanted, today: date, done: Callable[[str, int], None] | None = None) -> tuple[list[Listed], list[str]]:
    """Every open job on the public list that is wanted, newest first, and the job systems that couldn't
    be searched. `done` is told each system as it is searched, and how many matched. FindError when none could be."""
    import duckdb

    asked = {"titles": "|".join(rf"(?:^|\W){re.escape(t)}" for t in wanted.titles), "remote": wanted.remote,
             "countries": list(wanted.countries), "open_to_all": _OPEN_TO_ALL, "since": (today - timedelta(days=wanted.days)).isoformat()}
    searched = systems_for(wanted.countries)
    found, unread = [], set(searched)
    try:
        db = connect()
        cursors = {system: db.cursor() for system in searched}
    except (duckdb.Error, PublicListError) as e:
        raise FindError(UNREADABLE) from e

    def search(system: str) -> list[Listed]:
        rows = cursors[system].execute(QUERY, {"file": file_of(system), **asked}).fetchall()
        return [job for row in rows if (job := _listed(system, row))]

    pool = ThreadPoolExecutor(AT_ONCE)
    searches = {pool.submit(search, system): system for system in searched}
    try:
        for finished in as_completed(searches, timeout=LONGEST_SECONDS):
            system = searches[finished]
            try:
                jobs = finished.result()
            except duckdb.Error:
                continue  # named with the others that couldn't be searched
            unread.discard(system)
            found += jobs
            if done:
                done(SYSTEMS[system], len(jobs))
    except TimeoutError:
        pass  # what was found by then is still worth having
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
        if unread:  # out of time, or stopped with Ctrl+C: end the searches still going
            for cursor in cursors.values():
                cursor.interrupt()
    if len(unread) == len(searched):
        raise FindError(UNREADABLE)
    return sorted(found, key=lambda job: job.posted or "", reverse=True), [SYSTEMS[s] for s in searched if s in unread]


def _listed(system: str, row: tuple) -> Listed | None:
    job = posting_of(row)
    return Listed(**vars(job), system=system) if job else None


def one_per_role(jobs: list[Listed]) -> list[Listed]:
    """A role posted for several places, or on several sites, as one job, naming every place: the first jobfarming can read by its
    link, else the first."""
    roles: dict = {}
    for job in jobs:
        roles.setdefault(same_job(job.company, job.role) or job.url, []).append(job)
    return [replace(next((job for job in same if can_read(job.url)), same[0]), location="; ".join(dict.fromkeys(job.location for job in same if job.location)) or None)
            for same in roles.values()]


def nearest_first(jobs: list[Listed], places: list[str]) -> list[Listed]:
    """The jobs in the order given, but those whose location names one of these places (or says worldwide) before the others, and
    those that say nothing of where, or only "Remote", last: most of those are open to one country, which only their text says. Of
    jobs equally near, each company's first few come before any company's others, so one with dozens doesn't fill the answer."""
    places = [place for place in places if place.strip() and place.strip().casefold() != "remote"]

    def distance(job: Listed) -> int:
        if not job.location:
            return 2
        if any(names_place(place, job.location) for place in places) or re.search(_OPEN_TO_ALL, job.location, re.I):
            return 0
        return 1 if places_in(job.location) else 2

    taken = Counter()

    def order(job: Listed) -> tuple[int, int]:
        near, name = distance(job), company_key(job.company)
        taken[near, name] += 1
        return near, (taken[near, name] - 1) // OF_ONE_COMPANY

    return sorted(jobs, key=order)


@dataclass(frozen=True)
class Hiring:
    """A company with open jobs that are wanted: the name its jobs give it, its board or careers page, and their roles."""
    name: str
    board: str
    roles: tuple[str, ...]


def companies_hiring(root: Path, wanted: Wanted, today: date) -> tuple[list[Hiring], list[str]]:
    """The companies with an open job that is wanted, those with the most first, and the job systems that couldn't be searched. A
    company the list of companies lacks is left out: it couldn't be tracked from there. FindError when nothing could be read."""
    try:
        public = PublicList(root)
    except PublicListError as e:
        raise FindError(str(e)) from e
    jobs, unread = find_jobs(wanted, today)
    by_board: dict[str, list[tuple[Listed, str]]] = {}
    for job in one_per_role(jobs):
        found = find_board(job.url)
        company = public.at(found[1].link) if found and found[1].name else public.called(job.system, job.company) or public.at(job.url)
        if company:
            by_board.setdefault(board_key(company.board), []).append((job, company.board))
    hiring = [Hiring(same[0][0].company, same[0][1], tuple(job.role for job, _ in same)) for same in by_board.values()]
    return sorted(hiring, key=lambda company: (-len(company.roles), company.name.casefold(), company.board)), unread
