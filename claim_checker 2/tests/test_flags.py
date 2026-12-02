"""Uncertainty flags: shown beside the prediction, never change it."""
from datetime import date

import engine as E
from conftest import make_auth, make_claim, make_engine

BIG_EVV = {("P1", s, date(2026, 9, d)): 600 for s in ("T1019", "S5125") for d in range(1, 31)}


def test_depends_on_pending_when_auth_drawn_by_predicted_claim():
    eng = make_engine(evv=BIG_EVV)
    a = make_claim(claim_id="C1", dos=date(2026, 9, 10), submitted=date(2026, 9, 11))
    b = make_claim(claim_id="C2", dos=date(2026, 9, 11), submitted=date(2026, 9, 12))
    res = E.simulate([], [a, b], eng)
    assert res["C1"][2] == [] and res["C2"][2] == ["DEPENDS_ON_PENDING"]


def test_no_dependency_flag_when_earlier_claim_outcome_is_known():
    eng = make_engine(evv=BIG_EVV)
    h = make_claim(claim_id="H1", dos=date(2026, 9, 10), submitted=date(2026, 9, 11), status="paid")
    p = make_claim(claim_id="P1", dos=date(2026, 9, 11), submitted=date(2026, 9, 12))
    assert E.simulate([h], [p], eng)["P1"][2] == []


def test_dependency_flag_for_harbor_daily_total_and_duplicates():
    auths = [make_auth(auth_id="A1", payer_id="PY02"),
             make_auth(auth_id="A2", payer_id="PY02", service_code="S5125")]
    eng = make_engine(auths=auths, evv=BIG_EVV)
    a = make_claim(claim_id="C1", payer="PY02", modifier="U2", submitted=date(2026, 9, 11))
    b = make_claim(claim_id="C2", payer="PY02", service_code="S5125", auth_id="A2", submitted=date(2026, 9, 12))
    dup = make_claim(claim_id="C3", payer="PY02", modifier="U2", submitted=date(2026, 9, 13))
    res = E.simulate([], [a, b, dup], eng)
    assert "DEPENDS_ON_PENDING" in res["C2"][2]          # same member/day total
    assert res["C3"][0] == "D05" and "DEPENDS_ON_PENDING" in res["C3"][2]


def test_multiple_rules_and_provisional_rule_flags():
    eng = make_engine(auths=[make_auth(payer_id="PY03")], evv={("P1", "T1019", date(2026, 9, 10)): 60})
    code, v = eng.check(make_claim(payer="PY03", units=6))   # 6 > 4 EVV units, and not whole hours
    flags = eng.flags(make_claim(payer="PY03", units=6), v)
    assert code == "D10" and {"D09", "D10"} <= set(v)
    assert "MULTIPLE_RULES" in flags and "PROVISIONAL_RULE" in flags


def test_flags_never_change_prediction():
    eng = make_engine(evv=BIG_EVV)
    a = make_claim(claim_id="C1", dos=date(2026, 9, 10), submitted=date(2026, 9, 11))
    b = make_claim(claim_id="C2", dos=date(2026, 9, 11), submitted=date(2026, 9, 12))
    res = E.simulate([], [a, b], eng)
    assert res["C2"][0] is None and res["C2"][2]          # flagged but still predicted paid


def _correction(**kw):
    return make_claim(claim_id="C7", frequency_code="7", submitted=date(2026, 9, 20), **kw)


def test_valid_correction_reference_not_flagged():
    eng = make_engine()
    orig = make_claim(claim_id="C1", submitted=date(2026, 9, 12), status="denied")
    res = E.simulate([orig], [_correction(original_claim_id="C1")], eng)
    assert "CORRECTION_REFERENCE" not in res["C7"][2]
    assert res["C7"][0] is None                             # corrections are not duplicates


def test_bad_correction_references_flagged():
    for ref, orig_kw in [("", {}), ("NOPE", {}),
                         ("C1", {"submitted": date(2026, 9, 25)}),          # original is later
                         ("C1", {"dos": date(2026, 9, 11)})]:               # different date of service
        eng = make_engine()
        orig = make_claim(claim_id="C1", status="denied", **{"submitted": date(2026, 9, 12), **orig_kw})
        res = E.simulate([orig], [_correction(original_claim_id=ref)], eng)
        assert "CORRECTION_REFERENCE" in res["C7"][2], (ref, orig_kw)


def test_real_data_flag_counts(real_run):
    hist, pending, res = real_run
    flags = [f for c in pending for f in res[c["claim_id"]][2]]
    assert flags.count("MULTIPLE_RULES") == sum(len(res[c["claim_id"]][1]) > 1 for c in pending) == 29
    assert flags.count("PROVISIONAL_RULE") == 18
    assert flags.count("CORRECTION_REFERENCE") == 0       # the 14 supplied corrections are well-formed


# ---- OUTCOME_COULD_CHANGE: worst-case check, so READY is only shown when it holds either way
def test_dependency_without_risk_is_not_material():
    eng = make_engine(evv=BIG_EVV)                       # auth has 40 units
    a = make_claim(claim_id="C1", dos=date(2026, 9, 10), submitted=date(2026, 9, 11))   # 8, predicted paid
    b = make_claim(claim_id="C2", dos=date(2026, 9, 11), submitted=date(2026, 9, 12))   # 8 more: 24 left anyway
    f = E.simulate([], [a, b], eng)["C2"][2]
    assert "DEPENDS_ON_PENDING" in f and "OUTCOME_COULD_CHANGE" not in f


def test_paid_claim_at_risk_if_earlier_denied_claim_gets_paid():
    eng = make_engine(auths=[make_auth(units_authorized=12)], evv={("P1", "T1019", date(2026, 9, 11)): 600})
    denied = make_claim(claim_id="C1", units=8, dos=date(2026, 9, 10), submitted=date(2026, 9, 11))  # no EVV -> D01
    paid = make_claim(claim_id="C2", units=8, dos=date(2026, 9, 11), submitted=date(2026, 9, 12))
    res = E.simulate([], [denied, paid], eng)
    assert res["C2"][0] is None and "OUTCOME_COULD_CHANGE" in res["C2"][2]   # if C1 is fixed and paid, 4 left
    # 2nd review: a predicted-DENIED undecided claim on the same auth is still a dependency
    assert "DEPENDS_ON_PENDING" in res["C2"][2]


def test_d02_claim_could_flip_if_earlier_paid_claim_is_denied():
    eng = make_engine(auths=[make_auth(units_authorized=12)], evv=BIG_EVV)
    a = make_claim(claim_id="C1", units=8, dos=date(2026, 9, 10), submitted=date(2026, 9, 11))
    b = make_claim(claim_id="C2", units=8, dos=date(2026, 9, 11), submitted=date(2026, 9, 12))
    res = E.simulate([], [a, b], eng)
    assert res["C2"][0] == "D02" and "OUTCOME_COULD_CHANGE" in res["C2"][2]


def test_known_history_never_material():
    eng = make_engine(auths=[make_auth(units_authorized=12)], evv=BIG_EVV)
    h = make_claim(claim_id="H1", units=8, dos=date(2026, 9, 10), submitted=date(2026, 9, 11), status="paid")
    p = make_claim(claim_id="P1", units=8, dos=date(2026, 9, 11), submitted=date(2026, 9, 12))
    res = E.simulate([h], [p], eng)
    assert res["P1"][0] == "D02" and res["P1"][2] == []


def test_real_data_ready_claims_hold_in_worst_case(real_run):
    from predict import route_for
    hist, pending, res = real_run
    paid = [c for c in pending if res[c["claim_id"]][0] is None]
    review = [c for c in paid if route_for(*res[c["claim_id"]][1:]).startswith("REVIEW")]
    dep = [c for c in paid if "DEPENDS_ON_PENDING" in res[c["claim_id"]][2]]
    assert len(dep) == 154 and len(review) == 3      # 151 dependent claims stay paid either way
    assert {c["claim_id"] for c in review} <= {c["claim_id"] for c in dep}


def test_could_change_always_implies_dependent(real_run):
    """Invariant (missed by count-only tests): a claim can only flip because of undecided
    claims it shares state with, so OUTCOME_COULD_CHANGE must imply DEPENDS_ON_PENDING."""
    hist, pending, res = real_run
    for c in pending:
        f = res[c["claim_id"]][2]
        if "OUTCOME_COULD_CHANGE" in f:
            assert "DEPENDS_ON_PENDING" in f, c["claim_id"]


def test_harbor_day_shared_with_denied_undecided_claim_is_dependent():
    auths = [make_auth(auth_id="A1", payer_id="PY02"),
             make_auth(auth_id="A2", payer_id="PY02", service_code="S5125")]
    evv = {("P1", "S5125", date(2026, 9, 10)): 600}                       # no T1019 EVV -> C1 denied D01
    eng = make_engine(auths=auths, evv=evv)
    a = make_claim(claim_id="C1", payer="PY02", modifier="U2", units=20, submitted=date(2026, 9, 11))
    b = make_claim(claim_id="C2", payer="PY02", service_code="S5125", auth_id="A2", units=20,
                   submitted=date(2026, 9, 12))
    res = E.simulate([], [a, b], eng)
    assert res["C1"][0] == "D01" and res["C2"][0] is None
    assert {"DEPENDS_ON_PENDING", "OUTCOME_COULD_CHANGE"} <= set(res["C2"][2])  # 20+20 > 32 if C1 is fixed
