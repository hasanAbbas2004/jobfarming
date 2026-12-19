"""Mock summary: what was asked in one practice session for a job's technical stage, and how to answer better.

The user's answers are kept in their own words and the feedback is advice, so neither is checked. A better answer is
something the user may say about themselves, so each of its lines cites the profile and is checked."""

from jobfarming.coaching import CoachingCheck
from jobfarming.profile import Profile
from jobfarming.trace import Result

FIELDS = ("question", "answer", "went_well", "to_fix", "better_answer")


def check_mock(document: dict, profile: Profile) -> list[tuple[str, Result]]:
    """Every checked line and every problem in a mock summary, as (place in the document, result). A session still
    going has no overall `went_well` and `to_fix` yet. A document that passes is safe to render."""
    check = CoachingCheck(profile)

    def notes(where: str, node):
        for n, text in enumerate(check.several(where, node, "plain texts", may_be_empty=True)):
            check.plain(f"{where}[{n}]", text, "must be plain text: feedback. Anything the user could say about themselves goes in `better_answer`.")

    check.unknown_fields(document, ("questions", "went_well", "to_fix"))
    shape = '{"question": ..., "answer": ..., "went_well": [...], "to_fix": [...], "better_answer": [...]}'
    for where, item in check.items("questions", document.get("questions"), shape, FIELDS):
        check.plain(f"{where}.question", item.get("question"), "must be the question as it was asked.")
        check.plain(f"{where}.answer", item.get("answer"), "must be the user's answer in their own words, or `Skipped`.")
        notes(f"{where}.went_well", item.get("went_well"))
        notes(f"{where}.to_fix", item.get("to_fix"))
        for n, line in enumerate(check.several(f"{where}.better_answer", item.get("better_answer", []), "lines", may_be_empty=True)):
            check.evidence(f"{where}.better_answer[{n}]", line)
    for section in ("went_well", "to_fix"):
        notes(section, document.get(section, []))
    return check.found
