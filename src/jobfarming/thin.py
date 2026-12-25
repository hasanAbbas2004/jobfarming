"""Thin entries: the parts of a profile that lack detail worth having. Suggestions, not problems: the profile is valid."""

from dataclasses import dataclass, field

from jobfarming.documents import has_count
from jobfarming.profile import Entry, Preferences, Profile

JUDGED_BY = ("target_roles", "locations", "min_salary", "work_authorization")  # what a job is compared with
# The search filters a scan applies on its own: title_keywords and blocked_companies are for some users only.
SCAN_FILTERS = ("max_years_required", "blocked_title_words", "blocked_locations", "blocked_location_phrases", "max_posting_age_days")


@dataclass(frozen=True)
class Thin:
    """One thing worth adding: which file, the IDs of the entries it is about (none for a whole section) and what."""

    file: str
    entries: list[str] = field(default_factory=list)
    message: str = ""


def thin_entries(profile: Profile) -> list[Thin]:
    found: list[Thin] = []

    def flag(section: str, entries: list[Entry], message: str):
        found.append(Thin(f"{section}.yaml", [e.id for e in entries], message))

    def entries(section: str) -> list[Entry]:
        return profile.sections.get(section, [])

    if not entries("experience"):
        flag("experience", [], "No roles yet.")
    for section in ("experience", "projects"):
        for entry in entries(section):
            no_number = [b for b in entry.bullets if not has_count(b.text)]
            if not entry.bullets:
                flag(section, [entry], "No bullets. What did you do there?")
            elif no_number:
                flag(section, no_number, f"`{entry.id}`: {len(no_number)} of {len(entry.bullets)} bullets without a number. What changed, and by how much?")

    no_proof = [s for s in entries("skills") if not s.proof]
    if not entries("skills"):
        flag("skills", [], "No skills yet.")
    elif no_proof:
        flag("skills", no_proof, "No proof. Which role, bullet or project shows each one?")

    no_result = [s for s in entries("stories") if not has_count(s.result)]
    if not entries("stories"):
        flag("stories", [], "No stories yet. Interviews and application forms ask for them: what went well, went wrong, or was a hard choice?")
    elif no_result:
        flag("stories", no_result, "The result has no number. How did it end, and by how much?")

    preferences = profile.preferences or Preferences()
    unset = [name for name in JUDGED_BY if not getattr(preferences, name)]
    if unset:
        flag("preferences", [], f"Not set: {', '.join(unset)}. Jobs can't be judged against them.")
    no_filter = [name for name in SCAN_FILTERS if getattr(preferences, name) in (None, [])]
    if no_filter:
        flag("preferences", [], f"Search filters not set: {', '.join(no_filter)}. A scan lets through every posting they would rule out.")
    if preferences.blocked_locations and not preferences.remote_regions:
        flag("preferences", [], "Blocked locations but no remote_regions: a posting open both to a blocked place and to where you can "
             "work from, such as `Remote - US or EMEA`, is skipped unless remote_regions names yours.")
    return found
