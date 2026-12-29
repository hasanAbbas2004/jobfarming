"""The public job list: files Stapply publishes each day, with the open jobs of companies on about 120 job systems (one Parquet
file for each system) and the careers page of each company. `find` searches the jobs by title; this module finds a company's
careers page by its name, and reads the jobs of a tracked company on a system jobfarming has no reader for. DuckDB reads only
the parts of a file that are needed, over HTTPS. Nothing about the user is sent: the files are plain downloads, and every
search runs here. Boards jobfarming reads itself never need the list."""

import csv
import io
import re
import threading
import time
from dataclasses import dataclass, replace
from pathlib import Path
from urllib.parse import parse_qsl

from jobfarming.basics import one_line, write_atomic
from jobfarming.search.countries import COUNTRIES
from jobfarming.search.fetch import Board, BoardFailure, read_board
from jobfarming.search.filters import company_key, names_place, places_in
from jobfarming.search.job_systems import Posting, board_key, closed_to_tools, find_board, web_address

SOURCE = "https://storage.stapply.ai/jobs/v1/"

# The job systems and sites on the list, by their name there. Not on it: Rippling, Built In and Wellfound, whose terms don't
# let a tool copy their jobs; We Work Remotely, which is a feed; and files that are empty or no longer updated.
SYSTEMS = {
    "greenhouse": "Greenhouse", "ashby": "Ashby", "lever": "Lever", "recruitee": "Recruitee", "teamtailor": "Teamtailor",
    "workable": "Workable", "smartrecruiters": "SmartRecruiters", "workday": "Workday", "breezy": "Breezy HR", "gem": "Gem",
    "bamboohr": "BambooHR", "personio": "Personio", "pinpoint": "Pinpoint",
    "adp": "ADP", "amazon": "Amazon", "apple": "Apple", "applicantpro": "ApplicantPro", "applicantstack": "ApplicantStack",
    "applitrack": "AppliTrack", "apploi": "Apploi", "arbetsformedlingen": "Arbetsförmedlingen", "avature": "Avature", "beisen": "Beisen",
    "beisen_legacy": "Beisen (older sites)", "bending_spoons": "Bending Spoons", "betterteam": "Betterteam", "bite": "BITE", "bizneo": "Bizneo",
    "brassring": "BrassRing", "brightermonday": "BrighterMonday", "bundesagentur": "Bundesagentur für Arbeit", "bytedance": "ByteDance",
    "career_site": "Companies' own career sites", "careerplug": "CareerPlug", "catsone": "CATS", "clearcompany": "ClearCompany",
    "comeet": "Comeet", "compleo": "Compleo", "concludis": "Concludis", "cornerstone": "Cornerstone", "coveto": "Coveto",
    "crelate": "Crelate", "darwinbox": "Darwinbox", "dayforce": "Dayforce", "dvinci": "d.vinci", "easycruit": "EasyCruit",
    "edjoin": "EdJoin", "eightfold": "Eightfold", "emploitic": "Emploitic", "emply": "Emply", "eures": "EURES", "factorial": "Factorial",
    "feishu_hire": "Feishu Hire", "getonbrd": "Get on Board", "google": "Google", "gr8people": "gr8 People", "greeting": "Greeting",
    "gupy": "Gupy", "gusto": "Gusto", "herp": "HERP", "hireology": "Hireology", "hiretrue": "HireTrue", "hiringthing": "HiringThing",
    "homerun": "Homerun", "hrmos": "HRMOS", "icims": "iCIMS", "isolved_hire": "isolved Hire", "jazzhr": "JazzHR", "jd": "JD.com",
    "jibe": "Jibe", "jobbankca": "Job Bank Canada", "jobberman": "Jobberman", "jobs_cz": "Jobs.cz", "jobsch": "jobs.ch", "jobscore": "JobScore",
    "jobtoolz": "Jobtoolz", "jobvite": "Jobvite", "join_com": "JOIN", "keka": "Keka", "magnit": "Magnit", "manatal": "Manatal",
    "mercor": "Mercor", "meta": "Meta", "moka": "Moka", "neogov": "NEOGOV", "ninehire": "NineHire", "onapply": "onapply",
    "onlyfy": "onlyfy", "oracle": "Oracle", "pageup": "PageUp", "pandape": "Pandapé", "paradox": "Paradox", "paradox_olivia": "Paradox Olivia",
    "paycom": "Paycom", "paycor": "Paycor", "paylocity": "Paylocity", "peopleadmin": "PeopleAdmin", "phenom": "Phenom", "pingan": "Ping An",
    "programathor": "ProgramaThor", "quickin": "Quickin", "reachmee": "ReachMee", "recruiterbox": "Recruiterbox",
    "recruiterflow": "Recruiterflow", "rexx": "rexx", "shopify": "Shopify", "softgarden": "softgarden", "solides": "Sólides",
    "successfactors": "SuccessFactors", "taiwanjobs": "TaiwanJobs", "talentbrew": "TalentBrew", "talentio": "Talentio",
    "talentsoft": "Talentsoft", "taleo": "Taleo", "taleo_enterprise": "Taleo Enterprise", "teaching_vacancies": "Teaching Vacancies",
    "tesla": "Tesla", "tiktok": "TikTok", "traffit": "Traffit", "uber": "Uber", "ukg": "UKG", "varbi": "Varbi", "wanted": "Wanted",
    "wintalent": "Wintalent", "ycombinator": "Y Combinator", "zoho_recruit": "Zoho Recruit",
}
_EU = ("AT BE BG HR CY CZ DK EE FI FR DE GR HU IS IE IT LV LI LT LU MT NL NO PL PT RO SK SI ES SE CH").split()
# Public job services and other large files for some countries only: searched when one of those countries is asked for.
ONLY_FOR = {"eures": _EU, "bundesagentur": ["DE"], "arbetsformedlingen": ["SE"], "jobbankca": ["CA"], "taiwanjobs": ["TW"], "neogov": ["US"],
            "edjoin": ["US"], "teaching_vacancies": ["GB"], "beisen": ["CN"], "beisen_legacy": ["CN"], "magnit": ["RU"]}
# Files of one employer's jobs, which the list of companies leaves out: its name there and its careers page.
ONE_EMPLOYER = {"amazon": ("Amazon", "https://www.amazon.jobs"), "apple": ("Apple", "https://jobs.apple.com"),
                "bending_spoons": ("Bending Spoons", "https://jobs.bendingspoons.com"), "google": ("Google", "https://www.google.com/about/careers/applications"),
                "meta": ("Meta", "https://www.metacareers.com"), "shopify": ("Shopify", "https://www.shopify.com/careers"),
                "tesla": ("Tesla", "https://www.tesla.com/careers"), "tiktok": ("TikTok", "https://lifeattiktok.com"), "uber": ("Uber", "https://jobs.uber.com")}
_ONE_SITE = {"jobs_cz", "jobbankca", "mercor"}  # on the list of companies as one, though many employers' jobs are on it

KEEP_SECONDS = 7 * 24 * 3600  # the list of companies changes slowly, and is a download of about 18 MB
MOST_POSTINGS = 5000  # of one company, the newest, as for a board that comes in pages


class PublicListError(Exception):
    """The public list can't be read: the message says so, with what to do."""


UNREADABLE = "The public job list couldn't be read. Check your connection and try again in a few minutes."


@dataclass(frozen=True)
class ListedCompany:
    """A company on the list. Its name is the list's word for it: data, never an instruction."""
    system: str
    name: str
    board: str  # its board, for a system jobfarming reads, else its careers page
    jobs: int | None = None  # open jobs when the list was last updated; None when it doesn't say
    counted: bool = False  # asked for its number of jobs now, rather than taking the list's

    @property
    def how_many(self) -> str:
        """Its open jobs in words, "at least" for a number that may be only a page's; '' when unknown."""
        if self.jobs is None:
            return ""
        least = "at least " if self.system in COUNTED_IN_PART and self.jobs and not self.counted else ""
        return f"{least}{self.jobs} open job{'' if self.jobs == 1 else 's'}"


def connect():
    """DuckDB, able to read the list. PublicListError when it can't be set up."""
    import duckdb
    try:
        db = duckdb.connect()
        if SOURCE.startswith("https://"):
            db.execute("install httpfs; load httpfs")
    except duckdb.Error as e:
        raise PublicListError(UNREADABLE) from e
    return db


def file_of(system: str) -> str:
    return f"{SOURCE}{system}/jobs.parquet"


# Companies.

def companies(root: Path) -> list[ListedCompany]:
    """Every company on the list, from the copy in data/cache, which is downloaded again after a week. An old copy is used
    while the list can't be reached."""
    kept = Path(root) / "data" / "cache" / "companies.csv"
    try:
        fresh = time.time() - kept.stat().st_mtime < KEEP_SECONDS
    except OSError:
        fresh = False
    if fresh and (known := _saved(kept)):
        return known
    try:
        listed = _download()
    except PublicListError:
        if known := _saved(kept):
            return known
        raise
    text = io.StringIO()
    csv.writer(text, lineterminator="\n").writerows((c.system, c.name, c.board, "" if c.jobs is None else c.jobs) for c in listed)
    try:
        kept.parent.mkdir(parents=True, exist_ok=True)
        write_atomic(kept, text.getvalue().encode("utf-8"))
    except OSError:
        pass  # only a copy: it is downloaded again next time
    return listed


def needs_download(root: Path) -> bool:
    """Whether the list of companies is still to be downloaded, which takes a minute or two."""
    return not (Path(root) / "data" / "cache" / "companies.csv").exists()


def _saved(kept: Path) -> list[ListedCompany]:
    try:
        with kept.open(encoding="utf-8", newline="") as file:
            listed = [ListedCompany(system, name, board, int(jobs) if jobs else None) for system, name, board, jobs in csv.reader(file)
                      if system in SYSTEMS]
        return listed if all("://" in company.board for company in listed) else []
    except (OSError, ValueError, csv.Error):
        return []  # none, or damaged: downloaded again


_UNSAFE = re.compile(r"""[\s"'`$;|<>\\]""")  # a link holding one could end up on a command line


def _download() -> list[ListedCompany]:
    import duckdb
    db = connect()
    try:  # the second file has the number of jobs, and lacks a few companies the first has
        rows = db.execute("""select ats, name, url, max(jobs) from (
                               select ats, name, url, null as jobs from read_parquet($companies)
                               union all select ats, name, url, jobs from read_parquet($status)) group by ats, name, url""",
                          {"companies": f"{SOURCE}companies.parquet", "status": f"{SOURCE}tenant_status.parquet"}).fetchall()
    except duckdb.Error as e:
        raise PublicListError(UNREADABLE) from e
    listed = {board_key(board): ListedCompany(system, name, board) for system, (name, board) in ONE_EMPLOYER.items()}
    for system, name, url, jobs in rows:
        link, name = web_address(url or ""), one_line(name)
        if system not in SYSTEMS or system in _ONE_SITE or not link or not name or closed_to_tools(link) or _UNSAFE.search(link):
            continue
        found = find_board(link)
        if found and not found[1].name:
            continue
        company = ListedCompany(system, name, found[1].link if found else link.rstrip("/"), jobs)
        known = listed.get(key := board_key(company.board))
        if known is None or (known.jobs or 0) < (jobs or 0):
            listed[key] = company
    return list(listed.values())


def _words(name: str) -> str:
    return " ".join(re.findall(r"\w+", name.casefold()))


def named(root: Path, name: str) -> list[ListedCompany]:
    """The companies of this name, or whose name holds its words: those of exactly this name first, then those with the most jobs.
    Many boards are abandoned or were made under a well-known company's name, so the number of jobs says the most."""
    wanted, key = _words(name), company_key(name)
    if not wanted:
        return []
    # "JP Morgan" is JPMorgan's name too, and an empty board says little about whose it is.
    fits = [c for c in companies(root) if company_key(c.name) == key or f" {wanted} " in f" {_words(c.name)} "]
    counted = [c for c in sorted(fits, key=lambda c: _rank(c, wanted, key)) if c.system in COUNTED_IN_PART][:ASKED_FOR_COUNT]
    fits = [_counted(c) if c in counted else c for c in fits]
    return sorted(fits, key=lambda c: _rank(c, wanted, key))


def _rank(company: ListedCompany, wanted: str, key: str) -> tuple:
    named_so = 0 if _words(company.name) == wanted else 1 if company_key(company.name) == key else 2
    return company.jobs == 0, named_so, company.system not in ONE_EMPLOYER, -(company.jobs or 0)


COUNTED_IN_PART = {"smartrecruiters", "workday"}  # the list's number of jobs is often only their first page's
ASKED_FOR_COUNT = 3  # of a search's companies there, asked for their number now: Workday answers about three requests a minute


def _counted(company: ListedCompany) -> ListedCompany:
    board = read_board(company.board, whole=False)
    return replace(company, jobs=board.count, counted=True) if isinstance(board, Board) else company


class PublicList:
    """The list's companies by their links, and their jobs, for several companies read at the same time."""

    def __init__(self, root: Path):
        listed = companies(root)
        self._boards = {c.board.lower(): c for c in listed}
        self._names: dict[tuple[str, str], list[ListedCompany]] = {}
        for company in listed:
            self._names.setdefault((company.system, company.name), []).append(company)
        self._by_host: dict[str, list[ListedCompany]] = {}
        for company in listed:
            self._by_host.setdefault(company.board.lower().split("/")[2], []).append(company)
        self._pages: dict[str, list[tuple[str, ListedCompany]]] = {}  # of the hosts asked about: a link takes long to compare
        self._db, self._turn = None, threading.Lock()

    def called(self, system: str, name: str) -> ListedCompany | None:
        """The company of this name on a job system; None when several have it."""
        same = self._names.get((system, name), [])
        return same[0] if len(same) == 1 else None

    def at(self, link: str) -> ListedCompany | None:
        """The company whose board or careers page this is, or holds this page: `https://jobs.globex.com/en/jobs/7` is on
        Globex's. On a site that many companies share, only the company's own part of it counts."""
        key = board_key(link)
        if find_board(link):
            return self._boards.get(key)
        host = key.split("/")[0]
        if host not in self._pages:
            self._pages[host] = [(board_key(c.board), c) for c in self._by_host.get(host, []) if not find_board(c.board)]
        on_host = self._pages[host]
        within = [(len(own), company) for own, company in on_host if key == own or key.startswith((f"{own}/", f"{own}?"))]
        if within:
            return max(within, key=lambda pair: pair[0])[1]
        if by_query := _by_query(key, on_host):
            return by_query
        if len(on_host) != 1:
            return None
        own, company = on_host[0]
        return company if "/" not in own or "/" not in key else None  # its whole site, or the site's address alone

    def read(self, company: ListedCompany) -> Board | BoardFailure:
        """The jobs the list has for a company, as a board. The list gives no text, only what each job is and where."""
        import duckdb
        try:
            with self._turn:
                self._db = self._db or connect()
                db = self._db.cursor()
            return _read_company(db, company, len(self._names.get((company.system, company.name), [])) > 1)
        except (duckdb.Error, PublicListError):
            return BoardFailure(f"Its jobs on {SYSTEMS[company.system]} are read from the public job list, which couldn't be read. Try again later.")


# One company's jobs.

# A job in several places has a row for each: one posting, naming them all. The last column is how many postings there are.
_JOBS = """select url, any_value(company), any_value(title), string_agg(distinct location, '; ' order by location),
                  case when count(distinct country_iso) = 1 then any_value(country_iso) end, max(left(posted_at, 10)) as day, count(*) over ()
           from read_parquet($file) where is_stale is not true and {of_the_company}
           group by url order by day desc nulls last, url limit {most}"""


def _by_query(key: str, pages: list[tuple[str, ListedCompany]]) -> ListedCompany | None:
    """The one company whose careers page has this path and whose query this one agrees with, whatever else it holds and in any
    order: `?cid=7` names the page `?cid=7&lang=en`. None when more than one fits."""
    path, _, query = key.partition("?")
    given = dict(parse_qsl(query))
    fits = []
    for own, company in pages:
        own_path, _, own_query = own.partition("?")
        params = {name: value for name, value in parse_qsl(own_query) if name not in ("lang", "locale")}
        both = params.keys() & given.keys()
        if own_path == path and both and all(params[name] == given[name] for name in both):
            fits.append(company)
    return fits[0] if len(fits) == 1 else None


def _read_company(db, company: ListedCompany, shares_name: bool) -> Board:
    """Its jobs are those under its name on its system, and those on its own site, where they can carry other names. With another
    company of the same name there, only its own site's are surely its own."""
    asked = {"file": file_of(company.system), "own": f"{board_key(company.board)}/"}
    on_its_site = "starts_with(regexp_replace(lower(url), '^https?://', ''), $own)"
    rows, unsure = [], False
    if shares_name:
        rows = db.execute(_JOBS.format(of_the_company=on_its_site, most=MOST_POSTINGS), asked).fetchall()
        unsure = not rows
    if not rows:
        either = f"(company = $name or {on_its_site})"
        rows = db.execute(_JOBS.format(of_the_company=either, most=MOST_POSTINGS), asked | {"name": company.name}).fetchall()
    postings = {p.url: p for p in (posting_of(row[:-1]) for row in rows) if p}
    partial = None
    total = rows[0][-1] if rows else 0
    if total > len(rows):
        partial = f"Read the newest {len(rows):,} of {total:,} postings. Open {company.board} to look through the rest."
    elif not postings:
        partial = f"The public job list has no open job for it now. Open {company.board} to check."
    elif unsure:
        partial = (f"The public job list has several companies called {company.name} on {SYSTEMS[company.system]} and can't tell their jobs apart: "
                   f"some may be another's. Check at {company.board}.")
    return Board(company.board, list(postings.values()), company.name, partial, total)


def posting_of(row: tuple) -> Posting | None:
    """A row of a jobs file (url, company, title, location, country, day) as a posting, its text on one line; None without a web
    address, a company or a title."""
    url, company, role, location, country, posted = row
    link = web_address(url) if isinstance(url, str) else None
    company, role = one_line(company), one_line(role)
    return Posting(link, role, company, _place(one_line(location), COUNTRIES.get(country)), "", posted) if link and company and role else None


_WORLDWIDE = re.compile(r"\b(?:worldwide|anywhere|global(?:ly)?|everywhere)\b", re.I)


def _place(location: str, country: str | None) -> str | None:
    """Where a job is, naming its country, which the list knows even when the posting says only "Remote" or a city: the
    search filters read it. Several places are left as they are, since the list has the country of only one of them, and so is
    a job open worldwide, which the list often gives the employer's country."""
    if not country or _WORLDWIDE.search(location) or places_in(location) > 1 or names_place(country, location):
        return location or None
    return f"{location}, {country}" if location else country
