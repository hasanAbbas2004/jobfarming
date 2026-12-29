"""Finding jobs at companies nobody tracks yet: a search by title of a public list of open jobs, which Stapply publishes each
day (one Parquet file for each job system). DuckDB reads only the parts of each file the search needs, over HTTPS. Nothing about
the user is sent: the files are plain downloads, and the search itself runs here. A scan never needs this list, so jobfarming
keeps working if it goes away."""

import re
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, replace
from datetime import date, timedelta

from jobfarming.basics import one_line
from jobfarming.search.countries import COUNTRIES
from jobfarming.search.filters import names_place, places_in
from jobfarming.search.job_systems import web_address
from jobfarming.search.scan import PUBLIC_LIST, same_job

NAME = PUBLIC_LIST
SOURCE = "https://storage.stapply.ai/jobs/v1/"

# The job systems searched, by their name in the list. All but Paylocity and JazzHR jobfarming also reads by link.
SYSTEMS = {
    "greenhouse": "Greenhouse", "ashby": "Ashby", "lever": "Lever", "recruitee": "Recruitee", "teamtailor": "Teamtailor",
    "workable": "Workable", "smartrecruiters": "SmartRecruiters", "workday": "Workday", "breezy": "Breezy HR", "gem": "Gem",
    "bamboohr": "BambooHR", "personio": "Personio", "rippling": "Rippling", "pinpoint": "Pinpoint", "paylocity": "Paylocity",
    "jazzhr": "JazzHR",
}
AT_ONCE = 5  # files read at the same time
LONGEST_SECONDS = 240  # for the whole search: about 75 on an ordinary connection, most of them for Workday's file
MOST_DAYS = 365
UNREADABLE = ("The public job list couldn't be read, so nothing was added. Check your connection and try again in a few minutes. "
              "If it keeps failing, track companies you like and run `jobfarming scan`, which doesn't use this list.")


class FindError(Exception):
    """The public list can't be searched: the message says so, with what to do."""


@dataclass(frozen=True)
class Listed:
    """One open job on the public list. Every value is the employer's or the list's own words: data, never instructions."""
    url: str
    company: str
    role: str
    location: str | None
    posted: str | None  # the day, 2026-12-01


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
    if not isinstance(given, dict) or not given.keys() <= {"titles", "remote", "countries", "days"}:
        raise ValueError("not a request")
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


def find_jobs(wanted: Wanted, today: date, done: Callable[[str, int], None] | None = None) -> tuple[list[Listed], list[str]]:
    """Every open job on the public list that is wanted, newest first, and the job systems that couldn't
    be searched. `done` is told each system as it is searched, and how many matched. FindError when none could be."""
    import duckdb

    asked = {"titles": "|".join(rf"(?:^|\W){re.escape(t)}" for t in wanted.titles), "remote": wanted.remote,
             "countries": list(wanted.countries), "open_to_all": _OPEN_TO_ALL, "since": (today - timedelta(days=wanted.days)).isoformat()}
    found, unread, cursors = [], set(SYSTEMS), {}
    try:
        db = duckdb.connect()
        if SOURCE.startswith("https://"):
            db.execute("install httpfs; load httpfs")
        cursors = {system: db.cursor() for system in SYSTEMS}
    except duckdb.Error as e:
        raise FindError(UNREADABLE) from e

    def search(system: str) -> list[Listed]:
        rows = cursors[system].execute(QUERY, {"file": f"{SOURCE}{system}/jobs.parquet", **asked}).fetchall()
        return [job for job in (_listed(*row) for row in rows) if job]

    pool = ThreadPoolExecutor(AT_ONCE)
    searches = {pool.submit(search, system): system for system in SYSTEMS}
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
    if len(unread) == len(SYSTEMS):
        raise FindError(UNREADABLE)
    return sorted(found, key=lambda job: job.posted or "", reverse=True), [SYSTEMS[s] for s in SYSTEMS if s in unread]


def _listed(url, company, role, location, country, posted) -> Listed | None:
    """A row of the list as a job, its text on one line; None without a web address, a company or a title."""
    link = web_address(url) if isinstance(url, str) else None
    company, role = one_line(company), one_line(role)
    return Listed(link, company, role, _place(one_line(location), COUNTRIES.get(country)), posted) if link and company and role else None


_WORLDWIDE = re.compile(r"\b(?:worldwide|anywhere|global(?:ly)?|everywhere)\b", re.I)


def _place(location: str, country: str | None) -> str | None:
    """Where a job is, naming its country, which the list knows even when the posting says only "Remote" or a city: the
    search filters read it. Several places are left as they are, since the list has the country of only one of them, and so is
    a job open worldwide, which the list often gives the employer's country."""
    if not country or _WORLDWIDE.search(location) or places_in(location) > 1 or names_place(country, location):
        return location or None
    return f"{location}, {country}" if location else country


def one_per_role(jobs: list[Listed]) -> list[Listed]:
    """A role posted for several places as one job: the first, naming every place."""
    roles: dict = {}
    for job in jobs:
        roles.setdefault(same_job(job.company, job.role) or job.url, []).append(job)
    return [replace(same[0], location="; ".join(dict.fromkeys(job.location for job in same if job.location)) or None)
            for same in roles.values()]
