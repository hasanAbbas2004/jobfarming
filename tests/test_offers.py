"""An offer recorded with its job and set against the user's minimum pay.
Through the CLI."""

import json

from test_cli import add_globex, repo

from jobfarming.jobs import load_job
from jobfarming.tools import main

PREFS = "min_salary: {amount: 60000, currency: EUR, period: year}\n"


def offer(root, data):
    (root / "offer.json").write_text(json.dumps(data), encoding="utf-8")
    return main(["offer", "globex", "--file", "offer.json"])


def test_an_offer_is_saved_moves_the_job_to_offer_and_is_set_against_the_minimum(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, preferences=PREFS)
    folder = add_globex(root)
    capsys.readouterr()

    assert offer(root, {"amount": 66000, "currency": "EUR", "period": "year", "bonus": "10% target", "start": "2027-02-01"}) == 0
    state = load_job(folder)
    assert state["status"] == "Offer"
    assert state["offer"] == {"amount": 66000, "currency": "EUR", "period": "year", "bonus": "10% target", "start": "2027-02-01"}
    out = capsys.readouterr().out
    assert "[OK] 66000 EUR a year is 10% above your minimum of 60000 EUR a year." in out


def test_an_offer_below_the_minimum_says_so_a_monthly_one_is_set_per_year_and_another_currency_isnt_compared(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, preferences=PREFS)
    add_globex(root)
    capsys.readouterr()

    assert offer(root, {"amount": 4500, "currency": "EUR", "period": "month"}) == 0
    assert "[BELOW] 4500 EUR a month is 54000 EUR a year, 10% below your minimum of 60000 EUR a year." in capsys.readouterr().out
    assert offer(root, {"amount": 70000, "currency": "USD", "period": "year"}) == 0
    assert "[NOTE] It is in USD and your minimum in EUR" in capsys.readouterr().out


def test_an_offer_needs_an_amount_a_currency_and_a_period(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, preferences=PREFS)
    folder = add_globex(root)
    capsys.readouterr()

    assert offer(root, {"amount": "lots", "currency": "EUR", "period": "year"}) == 1
    assert '"amount": 66000' in capsys.readouterr().out
    assert "offer" not in load_job(folder)


def test_a_revised_offer_keeps_the_earlier_one(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, preferences=PREFS)
    folder = add_globex(root)
    assert offer(root, {"amount": 58000, "currency": "EUR", "period": "year", "notes": "first call"}) == 0
    capsys.readouterr()

    assert offer(root, {"amount": 63000, "currency": "EUR", "period": "year"}) == 0
    state = load_job(folder)
    assert state["offer"] == {"amount": 63000, "currency": "EUR", "period": "year"}
    assert state["earlier_offers"] == [{"amount": 58000, "currency": "EUR", "period": "year", "notes": "first call"}]
    assert "The earlier offer (58000 EUR a year) is kept in its state.yaml under earlier_offers." in capsys.readouterr().out


def test_an_offer_at_the_minimum_meets_it(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, preferences=PREFS)
    add_globex(root)
    capsys.readouterr()

    assert offer(root, {"amount": 60000, "currency": "eur", "period": "year"}) == 0
    assert "[OK] 60000 EUR a year meets your minimum of 60000 EUR a year." in capsys.readouterr().out


def test_an_offer_with_no_real_amount_or_an_unknown_field_is_refused(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, preferences=PREFS)
    folder = add_globex(root)
    for given in ({"amount": 0, "currency": "EUR", "period": "year"}, {"amount": True, "currency": "EUR", "period": "year"},
                  {"amount": 60000, "currency": "EUR", "period": "year", "salary": "60k"}):
        assert offer(root, given) == 1, given
    assert "offer" not in load_job(folder)


def test_with_no_minimum_in_preferences_the_offer_is_saved_and_not_compared(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch)
    add_globex(root)
    capsys.readouterr()

    assert offer(root, {"amount": 60000, "currency": "EUR", "period": "year"}) == 0
    assert "[NOTE] Your preferences have no minimum pay to set it against." in capsys.readouterr().out


def test_the_same_offer_twice_changes_nothing_and_a_revision_names_what_it_leaves_out(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, preferences=PREFS)
    folder = add_globex(root)
    first = {"amount": 58000, "currency": "EUR", "period": "year", "bonus": "10%", "start": "2027-02-01"}
    assert offer(root, first) == 0
    assert offer(root, first) == 0
    assert "earlier_offers" not in load_job(folder)
    capsys.readouterr()

    assert offer(root, {"amount": 63000, "currency": "EUR", "period": "year"}) == 0
    assert "[NOTE] The new offer doesn't give the bonus or start of the earlier one" in capsys.readouterr().out


def test_a_wrong_offer_file_names_the_field_to_fix(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, monkeypatch, preferences=PREFS)
    add_globex(root)
    capsys.readouterr()

    assert offer(root, {"currency": "gbp", "period": "annual"}) == 1
    out = capsys.readouterr().out
    assert "`amount` is missing" in out and "`period` is `annual`" in out
