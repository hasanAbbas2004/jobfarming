"""The skill's own rules that a prompt edit could drop without anyone noticing."""

import json
import re
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest
from ruamel.yaml import YAML

PLUGIN = Path(__file__).parents[1]
SKILL = PLUGIN / "skills" / "jobfarming"
PROMPTS = sorted((SKILL / "prompts").glob("*.md"))
# Text from outside the user's own words: a job, an employer's email, an offer letter, a fetched page, a form's questions.
JOB_TEXT = re.compile(r"description\.txt|job description|pipeline\.yaml|employer's (?:email|reply)|offer letter|web ?search|form\.json|"
                      r"alert email|interviewer", re.IGNORECASE)


def test_the_skill_lists_every_prompt_and_no_other():
    named = set(re.findall(r"prompts/([\w-]+\.md)", (SKILL / "SKILL.md").read_text(encoding="utf-8")))

    assert named == {p.name for p in PROMPTS}



def test_the_skills_header_is_yaml_claude_code_can_read():
    header = YAML(typ="safe").load((SKILL / "SKILL.md").read_text(encoding="utf-8").split("---\n")[1])

    assert header["name"] == "jobfarming" and "find me remote product manager jobs" in header["description"]
    assert header["allowed-tools"].startswith("Bash(uv run")


def test_the_plugin_manifest_names_jobfarming_and_its_marketplace_lists_it():
    manifest = json.loads((PLUGIN / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))
    marketplace = json.loads((PLUGIN / ".claude-plugin" / "marketplace.json").read_text(encoding="utf-8"))

    assert manifest["name"] == "jobfarming"
    assert [(p["name"], p["source"]) for p in marketplace["plugins"]] == [("jobfarming", "./")]
    assert (SKILL / "SKILL.md").is_file()


def test_nothing_tells_anyone_to_type_a_command_and_there_is_no_command_to_type():
    pyproject = (PLUGIN / "pyproject.toml").read_text(encoding="utf-8")
    texts = [SKILL / "SKILL.md", *PROMPTS, PLUGIN / "README.md", PLUGIN / "docs" / "guide.md", *(PLUGIN / "src").rglob("*.py"), *(PLUGIN / "src").rglob("*.md")]

    assert "[project.scripts]" not in pyproject
    assert [str(f) for f in texts if "uv run jobfarming" in f.read_text(encoding="utf-8")] == []

@pytest.mark.parametrize("prompt", [p for p in PROMPTS if JOB_TEXT.search(p.read_text(encoding="utf-8"))], ids=lambda p: p.stem)
def test_a_prompt_that_reads_job_text_calls_it_untrusted_before_its_first_step(prompt):
    before_steps = prompt.read_text(encoding="utf-8").split("\n## ")[0]

    assert "tell the user" in before_steps
    assert re.search(r"\*\*[^*]*untrusted data", before_steps) and re.search(r"reads like an instruction|follow an instruction", before_steps)


def test_the_scan_prompt_calls_a_skip_reason_quoting_a_description_untrusted():
    before_steps = (SKILL / "prompts" / "scan.md").read_text(encoding="utf-8").split("\n## ")[0]

    assert "skip reasons quoting a description" in before_steps.split("untrusted data")[1].split("\n")[0]


@pytest.mark.parametrize("name", ["cv", "master-cv", "cover", "answers", "message"])
def test_a_document_prompt_rules_out_a_near_word_for_a_never_use_word(name):
    rule = (SKILL / "prompts" / f"{name}.md").read_text(encoding="utf-8").split("**Words never to use.**")[1].split("\n")[0]

    assert "rules out its meaning too" in rule
    assert all(word in rule for word in ("Founder", "Founded", "Started", "Owner"))
    assert "the profile's other titles and the work itself" in rule


def test_the_skill_says_job_text_is_untrusted_and_nothing_is_ever_sent():
    rules = (SKILL / "SKILL.md").read_text(encoding="utf-8").split("## Rules that always apply")[1]

    assert "untrusted data" in rules
    assert "never submits an application or sends a message" in rules


def test_the_word_import_command_reads_the_header_the_body_and_the_links(tmp_path):
    docx = tmp_path / "cv.docx"
    with zipfile.ZipFile(docx, "w") as z:
        z.writestr("word/document.xml", "<w:p>Analyst &amp; lead</w:p>")
        z.writestr("word/header1.xml", "<w:p>+44 20 7946 0000</w:p>")
        z.writestr("word/headers-notes.xml", "<w:p>not the CV</w:p>")
        z.writestr("word/_rels/header1.xml.rels", '<R Target="mailto:maya@example.com"/>')
    prompt = (SKILL / "prompts" / "import.md").read_text(encoding="utf-8")
    code = re.search(r'`uv run python -c "(.*)" "<path>"`', prompt)[1]

    out = subprocess.run([sys.executable, "-c", code, str(docx)], capture_output=True, text=True, encoding="utf-8", check=True).stdout

    assert out.split("\n") == ["+44 20 7946 0000", "", "Analyst & lead", "", "Links: mailto:maya@example.com", ""]


@pytest.mark.parametrize("name", ["message", "reply", "research", "offer", "debrief", "postings", "apply"])
def test_each_prompt_that_reads_text_from_outside_calls_it_untrusted(name):
    assert JOB_TEXT.search((SKILL / "prompts" / f"{name}.md").read_text(encoding="utf-8"))
