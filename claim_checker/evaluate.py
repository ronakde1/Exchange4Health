"""Back-test the rule engine against claims_history.

Two evaluations:

  out-of-time (headline)  Precedence is learned ONLY from claims submitted before
                          VALIDATION_CUTOFF (1 Oct 2026). Claims after the cutoff are
                          scored with their outcomes hidden: their predicted outcomes
                          (not actual ones) feed authorization balances, daily totals
                          and duplicates, exactly as in live use.
  in-sample               All history, real outcomes feed payer state. Easier; reported
                          for completeness.

Usage:
  python evaluate.py            run both evaluations, write output/backtest_summary.txt
  python evaluate.py --learn    re-learn per-payer precedence from the pre-cutoff window
                                and freeze it into engine.py
"""
import argparse
import csv
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

import engine as E
from engine import DATA, OUT, load_claims, simulate


# ---------------------------------------------------------------- data
def load_all():
    return load_claims(DATA / "claims_history.csv"), load_claims(DATA / "claims_to_check.csv")


def _rows(hist, res):
    return [(c, res[c["claim_id"]][0], c["denial_code"].strip() or None, res[c["claim_id"]][1]) for c in hist]


# ---------------------------------------------------------------- learning
def learn_precedence(training_rows, default=E.DEFAULT_PRECEDENCE):
    """Per payer, find the code order that best explains which code the payer reported
    on training claims that broke several rules.

    Start from the default order and accept a move only if it STRICTLY improves the
    number of correctly chosen codes, so codes with no evidence keep the default order.
    Violation sets don't depend on precedence (payer state depends only on paid/denied),
    so this can be learned from a single replay.
    """
    by_payer = defaultdict(list)
    for c, _, actual, v in training_rows:
        if actual and actual in v and len(v) > 1:
            by_payer[c["payer"]].append((set(v), actual))

    def score(order, examples):
        return sum(next(k for k in order if k in v) == a for v, a in examples)

    learned = {}
    for payer in sorted(E.PAYER_NAMES):
        order, ex = list(default), by_payer.get(payer, [])
        best = score(order, ex)
        improved = True
        while improved:
            improved = False
            for i in range(len(order)):
                for j in range(len(order)):
                    if i == j:
                        continue
                    cand = order[:i] + order[i + 1:]
                    cand.insert(j, order[i])
                    s = score(cand, ex)
                    if s > best:
                        order, best, improved = cand, s, True
        learned[payer] = order
    return learned


def training_rows(hist, pending, cutoff=E.VALIDATION_CUTOFF):
    """Replay with real outcomes and return rows for claims submitted before the cutoff."""
    res = simulate(hist, pending)
    return [r for r in _rows(hist, res) if r[0]["submitted"] < cutoff]


def freeze_precedence(learned, path=Path(E.__file__)):
    src = path.read_text()
    body = "\n".join(f'    "{p}": {learned[p]!r},'.replace("'", '"') for p in sorted(learned))
    new = re.sub(r"(# FROZEN-PRECEDENCE-START[^\n]*\n).*?(\n\s*# FROZEN-PRECEDENCE-END)",
                 lambda m: m.group(1) + body + m.group(2), src, flags=re.S)
    path.write_text(new)


# ---------------------------------------------------------------- evaluations
def run(precedence=None):
    """In-sample: all history, real outcomes drive payer state."""
    hist, pending = load_all()
    eng = E.Engine(*E.load_reference(), precedence=precedence)
    return _rows(hist, simulate(hist, pending, eng))


def run_out_of_time(cutoff=E.VALIDATION_CUTOFF, precedence=None):
    """Score claims submitted on/after cutoff with outcomes hidden (predictions drive state)."""
    hist, pending = load_all()
    eng = E.Engine(*E.load_reference(), precedence=precedence)
    res = simulate(hist, pending, eng, known=lambda c: c["submitted"] < cutoff)
    return [r for r in _rows(hist, res) if r[0]["submitted"] >= cutoff]


def metrics(rows):
    n = len(rows)
    tp = sum(bool(p and a) for _, p, a, _ in rows)
    fp = sum(bool(p and not a) for _, p, a, _ in rows)
    fn = sum(bool(a and not p) for _, p, a, _ in rows)
    ex = [r for r in rows if r[2] != "D99"]
    return {
        "n": n,
        "exact": sum(p == a for _, p, a, _ in rows) / n,
        "exact_n": sum(p == a for _, p, a, _ in rows),
        "status": sum((p is None) == (a is None) for _, p, a, _ in rows) / n,
        "exact_ex_d99": sum(p == a for _, p, a, _ in ex) / len(ex),
        "precision": tp / (tp + fp) if tp + fp else 1.0,
        "recall": tp / (tp + fn) if tp + fn else 1.0,
        "false_clear": fn, "false_alarm": fp,
        "always_paid": sum(a is None for _, _, a, _ in rows) / n,
    }


def report(out=sys.stdout):
    pr = lambda *a: print(*a, file=out)  # noqa: E731
    oot = run_out_of_time()
    m = metrics(oot)
    E.LEARNED_RULES_ENABLED = False
    try:
        docs_only = metrics(run_out_of_time())
    finally:
        E.LEARNED_RULES_ENABLED = True
    rows = run()
    ins = metrics(rows)

    pr(f"OUT-OF-TIME (headline): claims submitted on/after {E.VALIDATION_CUTOFF}, outcomes hidden")
    pr("  precedence learned only from earlier claims; predictions drive later payer state")
    pr(f"  claims evaluated:                 {m['n']}")
    pr(f"  exact accuracy (status + code):   {m['exact']:.1%}  ({m['exact_n']}/{m['n']})")
    pr(f"  status accuracy (paid vs denied): {m['status']:.1%}")
    pr(f"  exact accuracy excl. D99:         {m['exact_ex_d99']:.1%}")
    pr(f"  denial precision {m['precision']:.1%}   denial recall {m['recall']:.1%}")
    pr(f"  false clearances {m['false_clear']}   false denial alerts {m['false_alarm']}")
    pr(f"  baselines: always-paid {m['always_paid']:.1%} | documented rules only {docs_only['exact']:.1%}")
    by_payer = defaultdict(list)
    for r in oot:
        by_payer[r[0]["payer"]].append(r)
    pr("  by payer: " + " | ".join(f"{E.PAYER_NAMES[p].split()[0]} {metrics(rs)['exact']:.1%}"
                                   for p, rs in sorted(by_payer.items())))
    pr("  remaining errors (actual -> predicted): "
       + ", ".join(f"{a or 'paid'}->{p or 'paid'} x{n}" for (a, p), n in
                   Counter((a, p) for _, p, a, _ in oot if p != a).most_common()))

    pr(f"\nIN-SAMPLE: all {ins['n']} history claims, real outcomes drive payer state")
    pr(f"  exact {ins['exact']:.1%} | status {ins['status']:.1%} | excl. D99 {ins['exact_ex_d99']:.1%} | "
       f"precision {ins['precision']:.1%} | recall {ins['recall']:.1%}")

    pr("\nper actual outcome (in-sample):")
    pr(f"{'actual':7}{'total':>6}{'correct':>9}  most common misses")
    by = Counter((a or "PAID", p or "PAID") for _, p, a, _ in rows)
    for a in sorted({k[0] for k in by}):
        tot = sum(v for (x, _), v in by.items() if x == a)
        miss = [(p, v) for (x, p), v in by.most_common() if x == a and p != a][:3]
        pr(f"{a:7}{tot:6}{by.get((a, a), 0):9}  {miss}")
    pr("\nfrozen per-payer precedence (learned from pre-cutoff claims only):")
    for p, o in sorted(E.PRECEDENCE_BY_PAYER.items()):
        pr(f"  {p} {E.PAYER_NAMES[p]:22} {' > '.join(o)}")
    return oot, rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--learn", action="store_true", help="re-learn and freeze per-payer precedence")
    a = ap.parse_args()
    if a.learn:
        hist, pending = load_all()
        learned = learn_precedence(training_rows(hist, pending))
        freeze_precedence(learned)
        for p, o in learned.items():
            print(p, " > ".join(o))
        print("frozen into engine.py; re-run without --learn to evaluate")
        return
    oot, rows = report()
    oot_pred = {c["claim_id"]: p for c, p, _, _ in oot}
    with open(OUT / "history_backtest.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["claim_id", "payer", "submitted", "window", "actual", "predicted_in_sample",
                    "predicted_out_of_time", "all_violations", "remark"])
        for c, p, a, v in rows:
            window = "validation" if c["claim_id"] in oot_pred else "training"
            w.writerow([c["claim_id"], c["payer"], c["submitted"], window, a or "paid", p or "paid",
                        (oot_pred[c["claim_id"]] or "paid") if window == "validation" else "",
                        "|".join(v), c["remark"]])
    with open(OUT / "backtest_summary.txt", "w") as f:
        report(f)


if __name__ == "__main__":
    main()
