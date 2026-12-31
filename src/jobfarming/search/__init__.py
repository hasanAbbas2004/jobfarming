"""Finding and filtering postings: reading a posting or a company's whole board through its job system's public API
(`job_systems`: what differs between the systems, one class each; `fetch`: what is the same for all), job feeds that list
postings from many companies (`feeds`), scanning every tracked board and feed into the pipeline (`scan`), and the search
filters a posting is checked against (`filters`).

What other features use is exported here. The job store uses it too, so `jobs` imports it inside a function."""

from jobfarming.search.fetch import Fetched, Open, PageText, check_open, fetch_job
from jobfarming.search.filters import FilterHit, company_key, filter_result, passes_filters, title_word
from jobfarming.search.job_systems import Closed, find_posting, greenhouse_key, posting_link, web_address
from jobfarming.search.scan import Found, ScanError, add_to_pipeline, pipeline_names, rule_out

__all__ = [
    "Closed", "Fetched", "FilterHit", "Found", "Open", "PageText", "ScanError", "add_to_pipeline", "check_open", "company_key",
    "fetch_job", "filter_result", "find_posting", "greenhouse_key", "passes_filters", "pipeline_names", "posting_link", "rule_out",
    "title_word", "web_address",
]
