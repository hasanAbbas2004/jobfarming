"""The companies jobfarming suggests tracking: a list shipped with it, each with a job board jobfarming reads, the kinds of job it
hires for and the countries it hires in. scripts/build_companies.py rebuilds it, opening every board. Nothing is tracked
until the user agrees, and the list is only a start: any other board can be tracked by its link."""

import csv
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

FILE = Path(__file__).with_name("companies.csv")


def _titles(words: str) -> re.Pattern:
    return re.compile(rf"\b(?:{words})s?\b", re.I)


# The kinds of job a company is listed under, and the title words that say so.
KINDS = {
    "product": _titles(r"product (?:manager|owner|lead|director|management)|(?:head|director|vp|vice president),?(?: of)? product"),
    "engineering": _titles(r"engineer|developer|devops|sre|site reliability|engineering manager|(?:head|director|vp),?(?: of)? engineering|architect"),
    "data": _titles(r"data (?:scientist|analyst|engineer|science|architect)|analytics|business intelligence"),
    "ai": _titles(r"machine learning|ml|ai|artificial intelligence|llm|research (?:scientist|engineer)"),
    "design": _titles(r"designer|ux|ui|user research(?:er)?|creative director"),
    "marketing": _titles(r"marketing|growth|content|seo|communications|brand|social media"),
    "sales": _titles(r"sales|account executive|account manager|business development|partnerships?|solutions? (?:engineer|consultant)"),
    "support": _titles(r"customer (?:success|support|service|experience)|technical support|support (?:engineer|specialist)|implementation"),
    "projects": _titles(r"(?:project|program(?:me)?|delivery) (?:manager|lead|coordinator|director)|scrum master|operations|chief of staff"),
    "finance": _titles(r"finance|financial|account(?:ant|ing)|accounts (?:payable|receivable)|controller|fp&a|payroll|tax"),
    "people": _titles(r"recruiter|talent|human resources|hr|people (?:partner|operations|ops)"),
    "legal": _titles(r"legal|counsel|compliance|privacy|paralegal"),
}


@dataclass(frozen=True)
class Suggested:
    name: str
    board: str
    kinds: dict[str, tuple[str, ...]]  # each kind of job, the commonest first, with the countries it has such jobs in
    countries: tuple[str, ...]  # two-letter codes, the commonest first


@lru_cache(maxsize=1)
def suggested() -> tuple[Suggested, ...]:
    """Every company on the list, those with the most remote jobs first."""
    with FILE.open(encoding="utf-8", newline="") as file:
        return tuple(Suggested(row["name"], row["board"], _kinds(row["kinds"]), tuple(row["countries"].split())) for row in csv.DictReader(file))


def _kinds(text: str) -> dict[str, tuple[str, ...]]:
    """`product:US,GB sales` as each kind with its countries: none when the postings didn't say."""
    pairs = (kind.partition(":") for kind in text.split())
    return {kind: tuple(countries.split(",")) if countries else () for kind, _, countries in pairs}
