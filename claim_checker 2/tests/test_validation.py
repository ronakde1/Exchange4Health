"""Out-of-time validation and per-payer precedence: the honest-measurement guarantees."""
import evaluate
import engine as E

CODES = {f"D{i:02d}" for i in range(1, 11)}


def test_frozen_precedence_matches_learning_on_pre_cutoff_data():
    """engine.py must hold exactly what --learn produces; nobody hand-tuned it on test labels."""
    hist, pending = evaluate.load_all()
    assert evaluate.learn_precedence(evaluate.training_rows(hist, pending)) == E.PRECEDENCE_BY_PAYER


def test_training_rows_are_strictly_before_cutoff():
    hist, pending = evaluate.load_all()
    rows = evaluate.training_rows(hist, pending)
    assert rows and all(c["submitted"] < E.VALIDATION_CUTOFF for c, *_ in rows)


def test_each_payer_order_is_a_full_permutation():
    for order in E.PRECEDENCE_BY_PAYER.values():
        assert len(order) == len(set(order)) and set(order) == CODES


def test_summit_reports_missing_auth_before_whole_hours():
    """Learned from history: Summit reported D07 over D10 every time both failed."""
    o = E.PRECEDENCE_BY_PAYER["PY03"]
    assert o.index("D07") < o.index("D10")


def test_learning_keeps_default_order_without_evidence():
    assert evaluate.learn_precedence([]) == {p: E.DEFAULT_PRECEDENCE for p in E.PAYER_NAMES}


def test_out_of_time_predictions_do_not_use_later_labels(monkeypatch):
    """Leakage test: scramble every post-cutoff outcome; out-of-time predictions must not move."""
    base = {c["claim_id"]: p for c, p, _, _ in evaluate.run_out_of_time()}
    hist, pending = evaluate.load_all()
    for c in hist:
        if c["submitted"] >= E.VALIDATION_CUTOFF:
            c["status"], c["denial_code"] = ("paid", "") if c["status"] == "denied" else ("denied", "D99")
    monkeypatch.setattr(evaluate, "load_all", lambda: (hist, pending))
    assert {c["claim_id"]: p for c, p, _, _ in evaluate.run_out_of_time()} == base


def test_out_of_time_accuracy_gates():
    m = evaluate.metrics(evaluate.run_out_of_time())
    assert m["n"] == 1090
    assert m["exact"] >= 0.98
    assert m["precision"] >= 0.99
    assert m["exact_ex_d99"] >= 0.99
    assert m["exact"] > m["always_paid"] + 0.30


def test_per_payer_precedence_beats_single_global_order():
    per_payer = evaluate.metrics(evaluate.run())["exact_n"]
    global_ = evaluate.metrics(evaluate.run(precedence=E.DEFAULT_PRECEDENCE))["exact_n"]
    assert per_payer > global_
