"""Documents that hold two kinds of text: lines about the user, each citing the profile and checked, and advice, which no
profile entry can back and the page marks as unchecked. The prep document and the mock summary are both of this kind."""

from jobfarming.profile import Profile
from jobfarming.trace import Line, Result, as_line, check_lines


class CoachingCheck:
    """Collects, in `found`, every checked line and every problem in such a document, as (place in the document, result),
    in the same form as `trace.check_document`."""

    def __init__(self, profile: Profile):
        self.profile = profile
        self.found: list[tuple[str, Result]] = []
        self._skills = {s.id: s.name.lower() for s in profile.sections.get("skills", [])}

    def fail(self, where: str, node, why: str):
        self.found.append((where, Result(Line(str(node)), "fail", [why])))

    def plain(self, where: str, node, why: str = "must be plain text: advice, or what the interviewer may ask. Anything about you goes in an "
              "`evidence` line."):
        if not isinstance(node, str) or not node.strip():
            self.fail(where, node, why)

    def several(self, where: str, node, what: str, may_be_empty: bool = False) -> list:
        if isinstance(node, list) and (node or may_be_empty):
            return node
        self.fail(where, node, f"must be a list of {what}{'' if may_be_empty else ', with at least one'}.")
        return []

    def items(self, section: str, node, shape: str, fields: tuple, may_be_empty: bool = False):
        for n, item in enumerate(self.several(section, node, f"{shape} objects", may_be_empty)):
            where = f"{section}[{n}]"
            if not isinstance(item, dict):
                self.fail(where, item, f"must be {shape}.")
                continue
            self.unknown_fields(item, fields, f"{where}.")
            yield where, item

    def unknown_fields(self, node: dict, allowed: tuple, prefix: str = ""):
        for key in node:
            if key not in allowed:
                self.fail(f"{prefix}{key}", node[key], f"would not be shown: the fields here are {', '.join(f'`{a}`' for a in allowed)}.")

    def _names_skills_only(self, line: Line) -> bool:
        """`Jira, ClickUp`: skills the user lists, with no claim of having used them."""
        return {t.strip().lower() for t in line.text.split(",")} <= {self._skills[c] for c in line.cites if c in self._skills}

    def evidence(self, where: str, node, may_list_skills: bool = False):
        line = as_line(node)
        if line is None or not line.text.strip():
            self.fail(where, node, 'must be a line with text: {"text": ..., "cites": [profile entry IDs]}.')
        else:  # it is about work done, so a skill backs it only with an entry in its proof
            work = not (may_list_skills and self._names_skills_only(line))
            self.found.append((where, check_lines([line], self.profile, work=work)[0]))
