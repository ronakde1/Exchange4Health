"""AI layer. Claude never decides whether a claim is paid; the rule engine does.

  discover  - Find denials in claims_history that the documented payer rules can't
              explain, profile them, and ask Claude (Sonnet 5.5) to propose candidate
              rules. Output is a proposal file for a human to approve before any rule
              is added to engine.py.
  (removed) notes - an earlier version had Claude write per-claim explanations. Free text
              next to a claim kept reading as guidance despite filters, so claim
              guidance is now 100% deterministic engine text.

Usage:  python ai_assist.py discover
Needs ANTHROPIC_API_KEY in the environment.
"""
import argparse
import json
from collections import Counter, defaultdict
from typing import Literal

import anthropic
from pydantic import BaseModel

import engine
from engine import DATA, OUT, load_claims, simulate

DISCOVERY_MODEL = "claude-sonnet-5-5"   # one call per run: reasoning over evidence


# ---------------------------------------------------------------- discover
class CandidateRule(BaseModel):
    payer_id: str
    denial_code: str
    rule_statement: str
    machine_check: str
    effective_from: str
    evidence: str
    counter_evidence: str
    confidence: Literal["high", "medium", "low"]
    recommendation: Literal["encode_rule", "investigate", "not_a_rule"]

class Discovery(BaseModel):
    candidates: list[CandidateRule]
    summary: str

def residual_profile(before=engine.VALIDATION_CUTOFF):
    """Denials the documented rules miss, grouped by payer + remark with simple stats.

    By default only claims submitted BEFORE the validation cutoff are examined, so rules
    found here are never derived from the claims the out-of-time test scores.
    before=None uses the whole history."""
    engine.LEARNED_RULES_ENABLED = False
    try:
        hist = load_claims(DATA / "claims_history.csv")
        res = simulate(hist, load_claims(DATA / "claims_to_check.csv"))
    finally:
        engine.LEARNED_RULES_ENABLED = True   # never leave the engine in docs-only mode

    if before is not None:
        hist = [c for c in hist if c["submitted"] < before]
    groups = defaultdict(list)
    for c in hist:
        if c["status"] == "denied" and res[c["claim_id"]][0] is None:
            groups[(c["payer"], c["denial_code"].strip(), c["remark"].strip())].append(c)

    paid_by_payer = defaultdict(list)
    for c in hist:
        if c["status"] == "paid":
            paid_by_payer[c["payer"]].append(c)

    profile = []
    for (payer, code, remark), cs in sorted(groups.items(), key=lambda kv: -len(kv[1])):
        paid = paid_by_payer[payer]
        profile.append({
            "payer_id": payer, "reported_code": code, "remark": remark, "n_unexplained": len(cs),
            "date_of_service_range": [str(min(c["dos"] for c in cs)), str(max(c["dos"] for c in cs))],
            "services": dict(Counter(c["service_code"] for c in cs)),
            "agencies": len({c["agency_id"] for c in cs}),
            "units_mod_4": dict(Counter(c["units"] % 4 for c in cs)),
            "units_sample": sorted(c["units"] for c in cs)[:15],
            "same_payer_paid_claims_units_mod_4_by_month": {
                m: dict(Counter(c["units"] % 4 for c in paid if c["dos"].month == m))
                for m in sorted({c["dos"].month for c in paid})},
        })
    return profile

def discover(before=engine.VALIDATION_CUTOFF):
    profile = residual_profile(before)
    manuals = "\n\n".join(f"### {p.name}\n{p.read_text()}" for p in sorted((DATA / "payers").glob("*.md")))
    prompt = f"""You are helping a home-care billing team keep a claims rule engine up to date.

The engine encodes the payer manuals and bulletins below. When replayed over six months of
adjudicated claims, these denials were NOT explained by any encoded rule. They are grouped
by payer, reported denial code and payer remark, with summary statistics.

<payer_documents>
{manuals}
</payer_documents>

<denial_codes>
{(DATA / "denial_codes.md").read_text()}
</denial_codes>

<unexplained_denials>
{json.dumps(profile, indent=1)}
</unexplained_denials>

For each group decide whether it reveals a deterministic payer rule that the engine is
missing. If it does, state the rule, a precise machine check over claim fields (payer_id,
service_code, date_of_service, units, modifier, auth_id), the effective date suggested by
the data, and the evidence and counter-evidence (e.g. paid claims that would break the
rule). Groups that look like payer-side manual review with no pattern in the claim data
should be marked not_a_rule. Note any groups that look like the same rule reported under
an inconsistent code. A human will review every candidate before it is encoded, so be
explicit about uncertainty rather than overstating confidence."""

    client = anthropic.Anthropic()
    resp = client.messages.parse(
        model=DISCOVERY_MODEL,
        max_tokens=16000,
        output_config={"effort": "medium"},
        messages=[{"role": "user", "content": prompt}],
        output_format=Discovery,
    )
    if resp.stop_reason == "refusal":
        raise SystemExit("Model declined the request; no candidates written.")
    out = resp.parsed_output.model_dump()
    out["model"] = DISCOVERY_MODEL
    out["status"] = "PENDING HUMAN REVIEW - not applied to engine"
    out["discovery_window"] = f"claims submitted before {before}" if before else "whole history"
    out["input_groups"] = profile
    with open(OUT / "rule_candidates.json", "w") as f:
        json.dump(out, f, indent=2)
    print(out["summary"], "\n")
    for c in out["candidates"]:
        print(f"[{c['recommendation']:>11} | {c['confidence']:6}] {c['payer_id']} {c['denial_code']}: {c['rule_statement']}")
    print(f"\ntokens: in {resp.usage.input_tokens}, out {resp.usage.output_tokens}  -> output/rule_candidates.json")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["discover"])
    ap.add_argument("--all-history", action="store_true",
                    help="discover from the whole history (default: only pre-cutoff claims)")
    a = ap.parse_args()
    discover(None if a.all_history else engine.VALIDATION_CUTOFF)
