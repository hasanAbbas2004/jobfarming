"""Whether an employer is on the UK's register of licensed visa sponsors, read from the CSV
the Home Office publishes on gov.uk and kept in the data folder for a week. A name not on it is unconfirmed: the register
lists legal names, which can differ from the name a company hires under."""

import csv
import http.client
import io
import json
import re
import time
from pathlib import Path
from urllib.parse import urlsplit

from jobfarming.basics import write_atomic
from jobfarming.search import fetch

CONTENT_API = "https://www.gov.uk/api/content/government/publications/register-of-licensed-sponsors-workers"
REGISTER_HOSTS = {"assets.publishing.service.gov.uk", "www.gov.uk"}
KEEP_SECONDS = 7 * 24 * 3600
LEGAL = re.compile(r"\b(ltd|limited|plc|llp|llc|inc|incorporated|uk|u\.k\.|group|holdings|the|co|company|gmbh|corp|corporation)\b\.?", re.I)


class SponsorError(Exception):
    """The register can't be read: the message says why, with what to do."""


def _key(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", LEGAL.sub(" ", name.lower())).strip()


def _register(root: Path, opener) -> str:
    kept = Path(root) / "data" / "cache" / "uk-sponsors.csv"
    try:
        if kept.exists() and time.time() - kept.stat().st_mtime < KEEP_SECONDS:
            return kept.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        pass  # a copy that can't be read is read again from gov.uk
    ask = opener or fetch.open_board
    try:
        status, body = ask(CONTENT_API)
        if status != 200:
            raise SponsorError(f"gov.uk answered HTTP {status} for the register's page. Try again later.")
        attachments = json.loads(body).get("details", {}).get("attachments", [])
        link = next((a["url"] for a in attachments if isinstance(a, dict) and isinstance(a.get("url"), str)
                     and (a.get("content_type") == "text/csv" or a["url"].lower().endswith(".csv"))
                     and urlsplit(a["url"]).hostname in REGISTER_HOSTS), None)
        if link is None:
            raise SponsorError("gov.uk's page for the register no longer links a CSV file. Search the register at "
                               "https://www.gov.uk/government/publications/register-of-licensed-sponsors-workers instead.")
        status, body = ask(link)
    except (OSError, http.client.HTTPException) as e:
        raise SponsorError(f"Couldn't reach gov.uk ({e or type(e).__name__}). Check the internet connection, then try again.") from None
    except (ValueError, AttributeError) as e:
        raise SponsorError(f"gov.uk's answer couldn't be read ({e}). Try again later.") from None
    if status != 200:
        raise SponsorError(f"gov.uk answered HTTP {status} for the register. Try again later.")
    text = body.decode("utf-8-sig", errors="replace")
    header = next(csv.reader(io.StringIO(text)), [])
    if "Organisation Name" not in [h.strip() for h in header] or text.count("\n") < 2:
        raise SponsorError("gov.uk's register file isn't the list of sponsors it should be (no Organisation Name column). "
                           "Try again later, or search the register at "
                           "https://www.gov.uk/government/publications/register-of-licensed-sponsors-workers.")
    kept.parent.mkdir(parents=True, exist_ok=True)
    write_atomic(kept, text.encode("utf-8"))
    return text


def find_sponsor(root: Path, company: str, opener=None) -> list[tuple[str, str, list[str]]]:
    """Each licensed organisation whose name, without words like Ltd or Group, is the company's: its name, town and routes."""
    wanted = _key(company)
    found: dict[tuple[str, str], list[str]] = {}
    for row in csv.DictReader(io.StringIO(_register(root, opener))):
        name = (row.get("Organisation Name") or "").strip()
        if wanted and _key(name) == wanted:
            routes = found.setdefault((name, (row.get("Town/City") or "").strip()), [])
            route = (row.get("Route") or "").strip()
            if route and route not in routes:
                routes.append(route)
    return [(name, town, routes) for (name, town), routes in found.items()]
