"""Finding a company's job board from its name: each job system jobfarming reads is asked for
a board under the names a company usually takes there (`acmecorp`, `acme-corp`, `acme`). A board counts only if it lists
at least one posting, since some systems answer for any name. Nothing is saved: the user picks the board to track."""

import re
import time
import unicodedata
from collections.abc import Callable

from jobfarming.search.fetch import Board, Opener, open_board, patient, read_board

PAUSE_SECONDS = 1.0  # between two requests to one job system, as a scan pauses

# A board's link on each system, from the company's name there. Workday's links name a tenant and a site, which can't
# be guessed from a name.
BOARDS = (
    ("Greenhouse", "https://job-boards.greenhouse.io/{}"),
    ("Ashby", "https://jobs.ashbyhq.com/{}"),
    ("Lever", "https://jobs.lever.co/{}"),
    ("Recruitee", "https://{}.recruitee.com"),
    ("Teamtailor", "https://{}.teamtailor.com"),
    ("Workable", "https://apply.workable.com/{}"),
    ("SmartRecruiters", "https://careers.smartrecruiters.com/{}"),
    ("Breezy", "https://{}.breezy.hr"),
    ("Gem", "https://jobs.gem.com/{}"),
    ("BambooHR", "https://{}.bamboohr.com/careers"),
    ("Personio", "https://{}.jobs.personio.com"),
    ("Rippling", "https://ats.rippling.com/{}/jobs"),
    ("Pinpoint", "https://{}.pinpointhq.com"),
)
SUFFIXES = re.compile(r"\b(inc|llc|ltd|gmbh|corp|corporation|co|company|plc|ag|sa|bv|technologies|labs|hq)\b\.?", re.I)


def board_names(company: str) -> list[str]:
    """The names a company's board is usually under: its words run together, joined by hyphens, and without a suffix
    such as Inc or Labs."""
    text = unicodedata.normalize("NFKD", company).encode("ascii", "ignore").decode().lower()
    words = re.findall(r"[a-z0-9]+", text)
    short = re.findall(r"[a-z0-9]+", SUFFIXES.sub(" ", text))
    names = ["".join(words), "-".join(words), "".join(short), "-".join(short)]
    return [n for n in dict.fromkeys(names) if n]


def discover(company: str, opener: Opener | None = None,
             wait: Callable[[float], None] | None = None) -> tuple[list[tuple[str, Board]], list[str]]:
    """Each board found for the company (its system's name and the board, read only as far as its first page), and the
    systems that were too busy to answer. One system is asked one name at a time, a second apart, and again later
    when it says it is asked too often."""
    wait = wait or time.sleep
    statuses: list[int] = []

    def noting(url: str, *data: bytes) -> tuple[int, bytes]:
        answer = (opener or open_board)(url, *data)
        statuses.append(answer[0])
        return answer

    asking = patient(noting, wait)
    found, busy = [], []
    for system, link in BOARDS:
        for i, name in enumerate(board_names(company)):
            if i:
                wait(PAUSE_SECONDS)
            statuses.clear()
            board = read_board(link.format(name), asking, whole=False)
            if isinstance(board, Board) and board.count > 0:
                found.append((system, board))
                break
            if statuses and statuses[-1] == 429:
                busy.append(system)
                break
    return found, busy
