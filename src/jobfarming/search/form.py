"""A saved job's application form, read for its questions from its job system's public API, so the answers can be
written to the form's own words (read only, without a browser: nothing is ever filled in or sent).
Greenhouse is the only system that publishes its forms; for the others the user pastes the questions."""

import http.client
import json
from html import unescape

from jobfarming.search import fetch
from jobfarming.search.job_systems import Greenhouse, find_posting

KINDS = {"input_text": "text", "input_file": "file", "textarea": "long text", "input_hidden": None,
         "multi_value_single_select": "choice", "multi_value_multi_select": "choices"}


def read_form(url: str, opener=None) -> list[dict] | str:
    """The form's questions, each its wording, whether it is required, its kind and its options, or why they can't be read."""
    found = find_posting(url)
    if found is None:
        return "The job's link isn't on a job system jobfarming reads. Open the form and paste its questions."
    system, at = found
    if not isinstance(system, Greenhouse):
        return f"{system.name} doesn't publish its application forms. Open the form and paste its questions."
    address = at.api_url.split("?", 1)[0] + "?questions=true"
    try:
        status, body = (opener or fetch._urlopen)(address)
    except (OSError, http.client.HTTPException) as e:
        return f"Couldn't reach Greenhouse ({e or type(e).__name__}). Check the internet connection, then try again."
    if status == 404:
        return "Greenhouse no longer lists this job, so it has no form to read: the posting has likely closed."
    try:
        data = json.loads(body)
        questions = data["questions"]
    except (ValueError, KeyError, TypeError):
        return "Greenhouse's answer had no questions in it. Open the form and paste its questions."
    form = []
    for q in questions if isinstance(questions, list) else []:
        fields = [f for f in q.get("fields") or [] if isinstance(f, dict)] if isinstance(q, dict) else []
        kinds = [KINDS.get(f.get("type"), "text") for f in fields]
        if not isinstance(q, dict) or not isinstance(q.get("label"), str) or not any(kinds):
            continue
        kind = next(k for k in kinds if k)
        item = {"question": unescape(q["label"]).strip(), "required": bool(q.get("required")), "kind": kind}
        options = [unescape(str(v.get("label"))) for f in fields for v in f.get("values") or [] if isinstance(v, dict) and v.get("label")]
        if options:
            item["options"] = options
        form.append(item)
    return form
