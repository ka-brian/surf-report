"""Compare logged sessions with what the report said, and list the mismatches.

    python review_sessions.py

Your rating 4-5 = good, 3 = okay, 1-2 = poor. The report said good (a ★ window),
okay (a window) or no. A mismatch is a hint that a rule in spots.json may need changing.
"""
import json
from pathlib import Path

HERE = Path(__file__).parent


def grade(rating):
    return "good" if rating >= 4 else "okay" if rating == 3 else "poor"


def said(rep):
    return "good" if rep["star"] else "okay" if rep["window"] else "no"


def check(entry):
    """None if the report and the rating agree, otherwise a short explanation."""
    rep = entry.get("report") or {}
    if "statuses" not in rep:
        return None
    you, it = grade(entry["rating"]), said(rep)
    if it == "no" and you in ("good", "okay"):
        why = ", ".join(rep["fails"]) or "?"
        return f"report said no ({why}) but you rated it {you}: a rule may be too strict"
    if it == "good" and you == "poor":
        why = ", ".join(rep["misses"]) or "nothing flagged"
        return f"report gave it a ★ but you rated it poor (it noted: {why}): a rule may be too loose"
    if it == "okay" and you == "good":
        why = ", ".join(rep["misses"]) or "nothing flagged"
        return f"report said only workable ({why}) but you rated it good: a minor rule may be too strict"
    return None


def main():
    log = json.loads((HERE / "sessions.json").read_text())
    n_ok = n_bad = n_skip = 0
    for e in log:
        rep = e.get("report") or {}
        head = f"{e['date']} {e['spot']} {e['start']} rated {e['rating']}/5"
        if "statuses" not in rep:
            n_skip += 1
            print(f"–  {head}: no report data to compare")
            continue
        msg = check(e)
        if msg:
            n_bad += 1
            print(f"✗  {head}: {msg}\n   report: {rep['verdict']}\n   you: {e['notes']}")
        else:
            n_ok += 1
            print(f"✓  {head}: report said {said(rep)}, you said {grade(e['rating'])}")
    print(f"\n{n_ok} agree, {n_bad} mismatch, {n_skip} without report data")


if __name__ == "__main__":
    main()
