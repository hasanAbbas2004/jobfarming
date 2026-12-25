"""An offer, saved with its job and set against the user's minimum pay. The
contract, the clauses and what to ask for are Claude's to read with the user; nothing here is advice."""

from pathlib import Path

from jobfarming.jobs import JobError, find_job, load_job, set_status, write_yaml
from jobfarming.output import cant, fail, load_object, user_path
from jobfarming.profile import ProfileInvalid, load_profile

EXAMPLE = '{"amount": 66000, "currency": "EUR", "period": "year", "bonus": "10% target", "equity": "...", "start": "2027-02-01"}'
PER_YEAR = {"year": 1, "month": 12, "hour": 2080}  # a full-time year of 40-hour weeks
EXTRA = ("bonus", "equity", "benefits", "start", "deadline", "notes")


def _read(root: Path, file: str) -> dict | str:
    path = user_path(root, file)
    fix = f"[FAIL] The offer should be JSON like {EXAMPLE}: a whole amount, its currency, and year, month or hour. Fix {path}."
    try:
        given = load_object(path.read_bytes())
    except OSError as e:
        return cant("read", e, path)
    except ValueError:
        return fix
    problems = []
    amount = given.get("amount")
    if "amount" not in given:
        problems.append("`amount` is missing")
    elif not (isinstance(amount, int) and not isinstance(amount, bool) and amount > 0):
        problems.append(f"`amount` is `{amount}`, not a whole number above 0")
    if not (isinstance(given.get("currency"), str) and given["currency"].strip()):
        problems.append("`currency` is missing")
    if given.get("period") not in PER_YEAR:
        problems.append(f"`period` is `{given.get('period')}`, not year, month or hour" if "period" in given else "`period` is missing")
    unknown = [k for k in given if k not in ("amount", "currency", "period", *EXTRA)]
    if unknown:
        problems.append(f"{', '.join(f'`{k}`' for k in unknown)} isn't a field an offer has (use notes)")
    problems += [f"`{k}` should be text" for k, v in given.items() if k in EXTRA and not isinstance(v, str)]
    if problems:
        return f"[FAIL] In {path}, {'; '.join(problems)}. The offer should be JSON like {EXAMPLE}."
    return {**given, "currency": given["currency"].strip().upper()}


def _compare(given: dict, minimum) -> str:
    said = f"{given['amount']} {given['currency']} a {given['period']}"
    if minimum is None:
        return "[NOTE] Your preferences have no minimum pay to set it against."
    least = f"{minimum.amount} {minimum.currency.upper()} a {minimum.period}"
    if given["currency"] != minimum.currency.upper():
        return f"[NOTE] It is in {given['currency']} and your minimum in {minimum.currency.upper()}, so they weren't compared."
    yearly = given["amount"] * PER_YEAR[given["period"]]
    floor = minimum.amount * PER_YEAR[minimum.period]
    as_year = f" is {yearly} {given['currency']} a year," if given["period"] != "year" else " is"
    least_year = f"{floor} {given['currency']} a year" if minimum.period != "year" else least
    gap = round(100 * abs(yearly - floor) / floor)
    if yearly >= floor:
        return f"[OK] {said}{as_year} {gap}% above your minimum of {least_year}." if gap else f"[OK] {said} meets your minimum of {least_year}."
    return f"[BELOW] {said}{as_year} {gap}% below your minimum of {least_year}."


def _offer(root: Path, job: str, file: str) -> int:
    given = _read(root, file)
    if isinstance(given, str):
        return fail(given)
    try:
        folder = find_job(root, job)
        preferences = load_profile(root).preferences
        state = load_job(folder)
        earlier = state.get("offer")
        if earlier == given:
            print(f"[OK] That offer from {state['company']} is already saved; nothing was changed.")
            print(_compare(given, preferences.min_salary if preferences else None))
            return 0
        if earlier is not None:
            state.setdefault("earlier_offers", []).append(earlier)
        state["offer"] = given
        write_yaml(folder / "state.yaml", state)
        set_status(folder, "Offer")
    except (JobError, ProfileInvalid) as e:
        return fail(f"[FAIL] {e}")
    except OSError as e:
        return fail(cant("write", e, job))
    print(f"[OK] Saved the offer from {state['company']} for {state['role']}, and set the job to Offer.")
    if isinstance(earlier, dict):
        print(f"The earlier offer ({earlier.get('amount')} {earlier.get('currency')} a {earlier.get('period')}) is kept in its "
              "state.yaml under earlier_offers.")
    elif earlier is not None:
        print("The earlier offer is kept in its state.yaml under earlier_offers.")
    left_out = [k for k in EXTRA if isinstance(earlier, dict) and earlier.get(k) and not given.get(k)]
    if left_out:
        named = ", ".join(left_out[:-1]) + f" or {left_out[-1]}" if len(left_out) > 1 else left_out[0]
        print(f"[NOTE] The new offer doesn't give the {named} of the earlier one. If they still hold, add them to the file "
              "and record it again.")
    print(_compare(given, preferences.min_salary if preferences else None))
    return 0


COMMANDS = {"offer": lambda root, args: _offer(root, args.job, args.file)}
