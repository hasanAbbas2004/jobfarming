"""The skill's own rules that a prompt edit could drop without anyone noticing."""

import re
from pathlib import Path

import pytest

SKILL = Path(__file__).parents[1] / ".claude" / "skills" / "jobfarming"
PROMPTS = sorted((SKILL / "prompts").glob("*.md"))
JOB_TEXT = re.compile(r"description\.txt|job description|pipeline\.yaml", re.IGNORECASE)


def test_the_skill_lists_every_prompt_and_no_other():
    named = set(re.findall(r"prompts/([\w-]+\.md)", (SKILL / "SKILL.md").read_text(encoding="utf-8")))

    assert named == {p.name for p in PROMPTS}


@pytest.mark.parametrize("prompt", [p for p in PROMPTS if JOB_TEXT.search(p.read_text(encoding="utf-8"))], ids=lambda p: p.stem)
def test_a_prompt_that_reads_job_text_calls_it_untrusted_before_its_first_step(prompt):
    before_steps = prompt.read_text(encoding="utf-8").split("\n## ")[0]

    assert "tell the user" in before_steps
    assert re.search(r"\*\*[^*]*untrusted data", before_steps) and re.search(r"reads like an instruction|follow an instruction", before_steps)


def test_the_skill_says_job_text_is_untrusted_and_nothing_is_ever_sent():
    rules = (SKILL / "SKILL.md").read_text(encoding="utf-8").split("## Rules that always apply")[1]

    assert "untrusted data" in rules
    assert "never submits an application or sends a message" in rules
