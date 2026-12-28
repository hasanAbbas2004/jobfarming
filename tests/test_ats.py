"""The ATS check: will an applicant tracking system read a rendered CV, and does it carry
the job's words for what the profile backs. Through the CLI."""

import json

from test_cli import add_globex, repo

from jobfarming.documents.ats import check_page
from jobfarming.tools import main

PROFILE = {"skills": "- {id: python, name: Python}\n- {id: sql, name: SQL}\n",
           "contact": "name: Maya Lin\nemail: maya@example.com\n"}
REPORT = {"requirements": [{"requirement": "Python", "evidence": {"text": "Python", "cites": ["python"]}},
                           {"requirement": "SQL", "evidence": {"text": "SQL", "cites": ["sql"]}},
                           {"requirement": "Terraform", "gap": True}],
          "deal_breakers": [], "verdict": "Maybe", "reason": {"text": "Fine.", "cites": []}}


def cv(sections):
    return {"sections": [{"heading": h, "items": [{"text": {"text": t, "cites": ["python"]}}]} for h, t in sections]}


def test_a_rendered_cv_is_scored_and_a_backed_requirement_missing_from_it_is_named(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, **PROFILE)
    folder = add_globex(root, REPORT)
    long = "I build services in Python for payments and reporting, " * 8
    (folder / "cv.json").write_text(json.dumps(cv([("Experience", long), ("Education", "Python course"), ("Skills", "Python")])), encoding="utf-8")
    assert main(["render", str(folder / "cv.json")]) == 0
    capsys.readouterr()

    assert main(["ats", "globex"]) == 0
    out = capsys.readouterr().out
    assert "ATS score: 100/100 (A)" in out
    assert "[ADD] SQL: the job asks for it and your profile backs it, but the CV never says it." in out
    assert "Terraform" not in out  # a gap can't be added


def test_a_cv_missing_standard_headings_and_text_loses_points_with_the_fix(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, **PROFILE)
    folder = add_globex(root, REPORT)
    (folder / "cv.json").write_text(json.dumps(cv([("Skills", "Python")])), encoding="utf-8")
    assert main(["render", str(folder / "cv.json")]) == 0
    capsys.readouterr()

    assert main(["ats", "globex"]) == 1
    out = capsys.readouterr().out
    assert "[FAIL] Too little text" in out and "Experience" in out and "Education" in out
    assert "ATS score:" in out and "(A)" not in out


def test_a_page_edited_by_hand_with_a_table_an_image_and_hidden_text_is_flagged(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, **PROFILE)
    page = root / "mine.html"
    body = "Experience Education Skills maya@example.com " + "Python work. " * 40
    page.write_text(f'<html><head><meta charset="utf-8"></head><body><table><tr><td>{body}</td></tr></table>'
                    '<img src="x.png"><span style="display:none">kubernetes</span></body></html>', encoding="utf-8")
    capsys.readouterr()

    assert main(["ats", str(page)]) == 1
    out = capsys.readouterr().out
    assert "table" in out and "image" in out and "hidden" in out


def test_ats_on_a_job_with_no_rendered_cv_says_to_render_one(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, **PROFILE)
    add_globex(root, REPORT)
    capsys.readouterr()

    assert main(["ats", "globex"]) == 1
    assert "has no rendered CV" in capsys.readouterr().out



def test_two_roles_each_with_its_dates_are_not_two_date_ranges_in_one_line(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, **PROFILE)
    long = "I build services in Python and SQL for payments and reporting, " * 8
    page = ("<html><head><meta charset='utf-8'></head><body><h2>Experience</h2><h3>Engineer <span>2019 - 2021</span></h3>"
            "<h3>Engineer <span>2021 - present</span></h3><h2>Education</h2><h2>Skills</h2>"
            f"<p>maya@example.com {long}</p></body></html>")
    (root / "two-roles.html").write_text(page, encoding="utf-8")
    (root / "one-line.html").write_text(page.replace("<h3>Engineer <span>2019 - 2021</span></h3>",
                                                     "<h3>Engineer 2017 - 2018, 2019 - 2021</h3>"), encoding="utf-8")
    capsys.readouterr()

    assert main(["ats", str(root / "two-roles.html")]) == 0
    assert "[OK] An ATS will read it as it is meant." in capsys.readouterr().out
    main(["ats", str(root / "one-line.html")])
    assert "[WARN] A title line has two date ranges" in capsys.readouterr().out


def test_a_backed_requirement_counts_as_on_the_cv_when_its_tools_are_there_in_any_order(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, **{**PROFILE, "skills": PROFILE["skills"] + "- {id: kafka, name: Kafka}\n"})
    report = {**REPORT, "requirements": [
        {"requirement": "Experience with Python and SQL", "evidence": {"text": "Python and SQL", "cites": ["python", "sql"]}},
        {"requirement": "Strong knowledge of Kafka", "evidence": {"text": "Kafka", "cites": ["kafka"]}},
        {"requirement": "Excellent communication skills", "evidence": {"text": "Python", "cites": ["python"]}},
        {"requirement": "Terraform", "gap": True}]}
    (root / "pasted.txt").write_text("Python and SQL. Kafka. Excellent communication skills. Terraform.\n", encoding="utf-8")
    folder = add_globex(root, report)
    document = cv([("Experience", "Built services in Python on SQL. " * 12), ("Education", "Python"), ("Skills", "Python")])
    document["sections"][0]["items"][0]["text"]["cites"] = ["python", "sql"]
    (folder / "cv.json").write_text(json.dumps(document), encoding="utf-8")
    assert main(["render", str(folder / "cv.json")]) == 0
    capsys.readouterr()

    main(["ats", "globex"])
    added = [line for line in capsys.readouterr().out.splitlines() if line.startswith("[ADD]")]
    assert [line.split(":")[0] for line in added] == ["[ADD] Kafka"]


def test_a_term_the_cited_entries_never_name_is_not_offered_as_backed(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, **PROFILE)
    report = {**REPORT, "requirements": [
        {"requirement": "Python and Kubernetes", "evidence": {"text": "Python", "cites": ["python"]}},
        {"requirement": "SQL", "evidence": {"text": "SQL", "cites": ["sql"]}}]}
    (root / "pasted.txt").write_text("Python and Kubernetes. SQL.\n", encoding="utf-8")
    folder = add_globex(root, report)
    (folder / "cv.json").write_text(json.dumps(cv([("Experience", "Built services in Python. " * 12), ("Education", "Python"), ("Skills", "Python")])), encoding="utf-8")
    assert main(["render", str(folder / "cv.json")]) == 0
    capsys.readouterr()

    main(["ats", "globex"])
    added = [line.split(":")[0] for line in capsys.readouterr().out.splitlines() if line.startswith("[ADD]")]
    assert added == ["[ADD] SQL"]  # Kubernetes is the job's word, and nothing the evidence cites names it


def test_an_email_only_in_a_header_fails_and_a_rendered_cv_never_puts_it_there(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, **PROFILE)
    page = root / "mine.html"
    page.write_text('<html><head><meta charset="utf-8"></head><body><header>Maya Lin, maya@example.com</header>'
                    "<h2>Experience</h2><p>" + "Python work. " * 40 + "</p><h2>Education</h2><p>BSc</p><h2>Skills</h2><p>Python</p>"
                    "</body></html>", encoding="utf-8")
    capsys.readouterr()

    assert main(["ats", str(page)]) == 1
    assert "only in a <header> or <footer>" in capsys.readouterr().out

    folder = add_globex(root, REPORT)
    (folder / "cv.json").write_text(json.dumps(cv([("Experience", "Python work. " * 40), ("Education", "Python"), ("Skills", "Python")])),
                                    encoding="utf-8")
    assert main(["render", str(folder / "cv.json")]) == 0
    page = (folder / "cv.html").read_text(encoding="utf-8")
    assert "<header>" not in page.split("</style>")[-1] and "<header " not in page


def test_two_date_ranges_on_a_job_title_under_its_employer_are_warned_about():
    page = "<h3>Acme</h3><h4>Engineer 2019 – 2020, 2022 – 2023</h4>"

    assert any("two date ranges" in why for _, why in check_page(page).issues)
