"""Finding and filtering postings: reading a posting or a company's whole board through its job system's public API
(`job_systems`: what differs between the systems, one class each; `fetch`: what is the same for all), job feeds that list
postings from many companies (`feeds`), scanning every tracked board and feed into the pipeline (`scan`), and the search
filters a posting is checked against (`filters`).

What other features use is exported here. The job store uses it too, so `jobs` imports it inside a function."""

from jobfarming.search.feeds import FEEDS, FeedError, add_feed, feed_id
from jobfarming.search.fetch import Fetched, Open, PageText, check_open, fetch_job
from jobfarming.search.filters import FilterHit, company_key, filter_result, passes_filters, title_word
from jobfarming.search.job_systems import Closed, board_key, find_board, find_posting, greenhouse_key, posting_link, web_address
from jobfarming.search.scan import (
    Found,
    ScanError,
    add_seen,
    add_to_pipeline,
    pipeline_names,
    rule_out,
    same_job,
    track_companies,
)

__all__ = [
    "FEEDS", "Closed", "FeedError", "Fetched", "FilterHit", "Found", "Open", "PageText", "ScanError", "add_feed", "add_seen", "add_to_pipeline", "board_key",
    "check_open", "company_key", "feed_id", "fetch_job", "filter_result", "find_board", "find_posting", "greenhouse_key",
    "passes_filters", "pipeline_names", "posting_link", "rule_out", "same_job", "title_word", "track_companies", "web_address",
]
