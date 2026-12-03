"""Stateful behaviour: payers adjudicate in submission order and state carries over."""
from datetime import date

import engine as E
from conftest import make_auth, make_claim, make_engine

BIG_EVV = {("P1", "T1019", date(2026, 9, d)): 600 for d in range(1, 31)}


def test_simulate_processes_in_submission_order_not_file_order():
    # C2 is listed first but submitted later, so C2 is the duplicate.
    c1 = make_claim(claim_id="C1", submitted=date(2026, 9, 12))
    c2 = make_claim(claim_id="C2", submitted=date(2026, 9, 14))
    res = E.simulate([], [c2, c1], make_engine())
    assert res["C1"][0] is None and res["C2"][0] == "D05"


def test_predicted_paid_pending_claim_draws_down_auth():
    eng = make_engine(auths=[make_auth(units_authorized=12)], evv=BIG_EVV)
    a = make_claim(claim_id="C1", units=8, dos=date(2026, 9, 10), submitted=date(2026, 9, 11))
    b = make_claim(claim_id="C2", units=8, dos=date(2026, 9, 11), submitted=date(2026, 9, 12))
    res = E.simulate([], [a, b], eng)
    assert res["C1"][0] is None and res["C2"][0] == "D02"


def test_predicted_denied_pending_claim_does_not_draw_down_auth():
    # bad claim is submitted FIRST and has no EVV -> predicted D01 -> must not consume units
    eng = make_engine(auths=[make_auth(units_authorized=12)], evv={("P1", "T1019", date(2026, 9, 11)): 600})
    bad = make_claim(claim_id="C1", units=8, dos=date(2026, 9, 10), submitted=date(2026, 9, 11))
    ok = make_claim(claim_id="C2", units=8, dos=date(2026, 9, 11), submitted=date(2026, 9, 12))
    res = E.simulate([], [bad, ok], eng)
    assert res["C1"][0] == "D01" and res["C2"][0] is None


def test_history_uses_actual_outcome_not_prediction():
    # History claim looks clean but the payer actually denied it -> no units drawn.
    eng = make_engine(auths=[make_auth(units_authorized=12)], evv=BIG_EVV)
    h = make_claim(claim_id="H1", units=8, dos=date(2026, 9, 10), submitted=date(2026, 9, 11),
                   status="denied", denial_code="D99")
    p = make_claim(claim_id="P1", units=8, dos=date(2026, 9, 11), submitted=date(2026, 9, 12))
    assert E.simulate([h], [p], eng)["P1"][0] is None


def test_harbor_daily_max_counts_paid_units_across_services():
    evv = {("P1", s, date(2026, 9, 10)): 600 for s in ("T1019", "S5125")}
    auths = [make_auth(auth_id="A1", payer_id="PY02", units_authorized=200),
             make_auth(auth_id="A2", payer_id="PY02", service_code="S5125", units_authorized=200)]
    eng = make_engine(auths=auths, evv=evv)
    first = make_claim(claim_id="C1", payer="PY02", modifier="U2", units=24, submitted=date(2026, 9, 11))
    second = make_claim(claim_id="C2", payer="PY02", service_code="S5125", auth_id="A2", units=10,
                        submitted=date(2026, 9, 12))
    res = E.simulate([], [first, second], eng)
    assert res["C1"][0] is None and res["C2"][0] == "D06"
    assert "22" not in res["C2"][1]["D06"] and "8 or fewer" in res["C2"][1]["D06"]


def test_daily_max_does_not_apply_to_other_payers():
    eng = make_engine(auths=[make_auth(units_authorized=200)], evv=BIG_EVV)
    assert eng.check(make_claim(units=36))[0] is None


def test_duplicate_detected_even_if_first_claim_was_denied():
    eng = make_engine()
    eng.commit(make_claim(claim_id="C0"), paid=False)
    code, v = eng.check(make_claim(claim_id="C9"))
    assert code == "D05" and "C0" in v["D05"]


def test_duplicate_key_includes_payer_service_and_date():
    eng = make_engine(evv=BIG_EVV)
    eng.commit(make_claim(claim_id="C0"), paid=True)
    assert "D05" not in eng.check(make_claim(claim_id="C1", dos=date(2026, 9, 11)))[1]
    assert "D05" not in eng.check(make_claim(claim_id="C2", service_code="S5125"))[1]


def test_d08_hint_points_to_correct_auth():
    eng = make_engine(auths=[make_auth(auth_id="A1", end=date(2026, 9, 5)),
                             make_auth(auth_id="A2", start=date(2026, 9, 6))])
    code, v = eng.check(make_claim(auth_id="A1"))
    assert code == "D08" and "A2" in v["D08"]


def test_d08_for_auth_belonging_to_another_patient_or_unknown_id():
    eng = make_engine(auths=[make_auth(), make_auth(auth_id="B1", patient_id="P2")])
    assert eng.check(make_claim(auth_id="B1"))[0] == "D08"
    assert eng.check(make_claim(auth_id="NOPE"))[0] == "D08"


def test_timely_filing_boundary_is_inclusive():
    eng = make_engine(auths=[make_auth(start=date(2026, 6, 1))],
                      evv={("P1", "T1019", date(2026, 7, 1)): 120})
    dos = date(2026, 7, 1)  # Northwind, pre-bulletin: 30 days
    assert eng.check(make_claim(dos=dos, submitted=date(2026, 7, 31)))[0] is None
    assert eng.check(make_claim(dos=dos, submitted=date(2026, 8, 1)))[0] == "D03"


def test_check_is_pure_until_commit():
    eng = make_engine()
    c = make_claim()
    assert eng.check(c) == eng.check(c)            # no hidden state change
    assert eng.check(make_claim(claim_id="C2"))[0] is None
