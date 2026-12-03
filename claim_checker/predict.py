"""Run the checker over claims_to_check.csv.

Outputs
  output/predictions.csv   claim_id,status,denial_code   (format requested in README)
  output/review_queue.csv  every claim with predicted outcome, all rule hits,
                           suggested fix, rule sources, uncertainty flags and the
                           action route for the billing team
"""
import csv
from collections import Counter
from engine import load_claims, simulate, DATA, OUT, PAYER_NAMES, RULE_SOURCES

# Who acts on a flagged claim. Mechanical corrections can be pre-filled for a
# biller to approve; anything touching evidence of care, authorizations or
# write-offs goes to a human decision.
ROUTE = {
    None:  "READY - submit",
    "D04": "AUTO-FIX - biller approves corrected modifier",
    "D09": "AUTO-FIX - biller approves reduced units",
    "D10": "HOLD - supervisor confirms Summit amendment 3 before any unit change",
    "D06": "AUTO-FIX - biller approves reduced units",
    "D07": "AUTO-FIX - biller confirms auth number on file",
    "D01": "HOLD - coordinator must resolve EVV first",
    "D02": "HOLD - request new authorization",
    "D08": "HOLD - check authorization with payer",
    "D05": "STOP - duplicate, do not submit",
    "D03": "ESCALATE - past filing limit, supervisor decides appeal or write-off",
}
REVIEW_ROUTE = "REVIEW - predicted paid, but could be denied if earlier undecided claims go the other way"

SEVERITY = ["STOP", "ESCALATE", "HOLD", "AUTO-FIX", "REVIEW", "READY"]

def route_for(violations, flags=()):
    """Route on the most severe rule hit, not just the code the payer would report:
    a duplicate that also has a unit error must be stopped, not auto-fixed.
    A clean claim is READY only if no worst-case scenario for earlier undecided claims
    could flip it; otherwise it goes to REVIEW."""
    if not violations:
        return REVIEW_ROUTE if "OUTCOME_COULD_CHANGE" in flags else ROUTE[None]
    return min((ROUTE[k] for k in violations), key=lambda r: SEVERITY.index(r.split(" ")[0]))

def main():
    hist = load_claims(DATA / "claims_history.csv")
    pending = load_claims(DATA / "claims_to_check.csv")
    res = simulate(hist, pending)

    with open(OUT / "predictions.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["claim_id", "status", "denial_code"])
        for c in pending:
            code = res[c["claim_id"]][0]
            w.writerow([c["claim_id"], "denied" if code else "paid", code or ""])

    with open(OUT / "review_queue.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["claim_id", "agency_id", "payer", "patient_id", "service_code", "date_of_service",
                    "submitted_date", "units", "billed_amount", "predicted_status", "predicted_code",
                    "other_rule_hits", "route", "suggested_fix", "uncertainty_flags", "rule_sources"])
        for c in pending:
            code, v, flags = res[c["claim_id"]]
            w.writerow([c["claim_id"], c["agency_id"], PAYER_NAMES[c["payer"]], c["patient_id"],
                        c["service_code"], c["dos"], c["submitted"], c["units"], c["billed_amount"],
                        "denied" if code else "paid", code or "", "|".join(k for k in v if k != code),
                        route_for(v, flags), " / ".join(f"{k}: {t}" for k, t in v.items()),
                        "|".join(flags), " / ".join(f"{k}: {RULE_SOURCES[k]}" for k in v)])

    codes = Counter(res[c["claim_id"]][0] for c in pending)
    at_risk = sum(float(c["billed_amount"]) for c in pending if res[c["claim_id"]][0])
    total = sum(float(c["billed_amount"]) for c in pending)
    print(f"{len(pending)} claims checked: {codes[None]} predicted paid, {len(pending)-codes[None]} predicted denied")
    print(f"value at risk: ${at_risk:,.2f} of ${total:,.2f}")
    for k, n in sorted(((k, n) for k, n in codes.items() if k), key=lambda x: -x[1]):
        print(f"  predicted {k}: {n:4}")
    routes = Counter(route_for(*res[c["claim_id"]][1:]).split(" ")[0] for c in pending)
    print("work queue:", dict(routes))
    flags = Counter(f for c in pending for f in res[c["claim_id"]][2])
    flagged = sum(bool(res[c["claim_id"]][2]) for c in pending)
    print(f"uncertainty flags: {flagged} claims flagged ->", dict(flags))

if __name__ == "__main__":
    main()
