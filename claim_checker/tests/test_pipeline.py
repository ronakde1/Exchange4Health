"""End-to-end on the real data pack: output contract + accuracy regression gates."""
import csv
import subprocess
import sys

import engine as E
import evaluate
from conftest import ROOT

CODES = {f"D{i:02d}" for i in range(1, 11)}


def test_every_pending_claim_gets_exactly_one_prediction(real_run):
    hist, pending, res = real_run
    ids = [c["claim_id"] for c in pending]
    assert len(ids) == len(set(ids)) == 546
    assert all(i in res for i in ids)
    for i in ids:
        code, v, flags = res[i]
        assert code is None or code in CODES
        assert (code is None) == (not v)


def test_simulation_is_deterministic(real_run):
    hist, pending, res = real_run
    again = E.simulate(E.load_claims(E.DATA / "claims_history.csv"),
                       E.load_claims(E.DATA / "claims_to_check.csv"))
    assert {k: v[0] for k, v in again.items()} == {k: v[0] for k, v in res.items()}


def test_predict_script_writes_valid_files(tmp_path, monkeypatch):
    import predict
    monkeypatch.setattr(predict, "OUT", tmp_path)
    predict.main()
    rows = list(csv.DictReader(open(tmp_path / "predictions.csv")))
    assert list(rows[0]) == ["claim_id", "status", "denial_code"]
    assert len(rows) == 546
    for r in rows:
        assert r["status"] in ("paid", "denied")
        assert (r["status"] == "paid") == (r["denial_code"] == "")
        assert r["denial_code"] in CODES | {""}
    queue = list(csv.DictReader(open(tmp_path / "review_queue.csv")))
    assert len(queue) == 546
    for q in queue:
        if q["predicted_status"] == "denied":
            assert q["suggested_fix"] and not q["route"].startswith("READY")
        else:
            # predicted paid: READY, or REVIEW if earlier undecided claims could flip it
            assert q["route"].startswith(("READY", "REVIEW"))
            assert q["route"].startswith("REVIEW") == ("OUTCOME_COULD_CHANGE" in q["uncertainty_flags"])


def test_backtest_accuracy_gates():
    """Regression gate: fail the build if a rule change makes the back-test worse."""
    rows = evaluate.run()
    n = len(rows)
    status = sum((p is None) == (a is None) for _, p, a, _ in rows) / n
    tp = sum(bool(p and a) for _, p, a, _ in rows)
    fp = sum(bool(p and not a) for _, p, a, _ in rows)
    ex = [r for r in rows if r[2] != "D99"]
    exact_ex_d99 = sum(p == a for _, p, a, _ in ex) / len(ex)
    assert n == 3830
    assert status >= 0.98
    assert tp / (tp + fp) >= 0.99          # don't block good claims
    assert exact_ex_d99 >= 0.99


def test_every_rule_code_is_exercised_by_history():
    seen = {p for _, p, _, _ in evaluate.run() if p}
    assert seen == CODES


def test_learned_rule_adds_value():
    """Documented-rules-only must score lower than with the AI-discovered rule."""
    def exact():
        r = evaluate.run()
        return sum(p == a for _, p, a, _ in r) / len(r)
    with_rule = exact()
    E.LEARNED_RULES_ENABLED = False
    try:
        docs_only = exact()
    finally:
        E.LEARNED_RULES_ENABLED = True
    assert with_rule > docs_only


def test_scripts_run_from_any_directory(tmp_path):
    r = subprocess.run([sys.executable, str(ROOT / "evaluate.py")], cwd=tmp_path,
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    assert "status accuracy" in r.stdout
