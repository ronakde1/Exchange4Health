"""When several rules fail, the payer reports exactly one code, chosen by PRECEDENCE."""
from datetime import date

import pytest

import engine as E
from conftest import make_auth, make_claim, make_engine


def test_precedence_covers_every_rule_code():
    assert set(E.PRECEDENCE) == set(E.FIXES) == {f"D{i:02d}" for i in range(1, 11)}
    assert len(E.PRECEDENCE) == len(set(E.PRECEDENCE))


def test_engine_never_predicts_d99():
    assert "D99" not in E.PRECEDENCE


@pytest.mark.parametrize("claim_kw,engine_kw,expected,also", [
    # no EVV and no auth number -> D01 wins over D07
    ({"auth_id": ""}, {"evv": {}}, "D01", {"D07"}),
    # Summit: not whole hours AND above EVV -> D10 wins over D09
    ({"payer": "PY03", "units": 9}, {"auths": [make_auth(payer_id="PY03")],
                                     "evv": {("P1", "T1019", date(2026, 9, 10)): 120}}, "D10", {"D09"}),
    # units above EVV and filed late -> D09 wins over D03
    ({"units": 12, "submitted": date(2026, 12, 1)}, {}, "D09", {"D03"}),
    # missing auth and filed late -> D07 wins over D03
    ({"auth_id": "", "submitted": date(2026, 12, 1)}, {}, "D07", {"D03"}),
])
def test_multi_violation_reports_highest_precedence(claim_kw, engine_kw, expected, also):
    code, v = make_engine(**engine_kw).check(make_claim(**claim_kw))
    assert code == expected
    assert also <= set(v), "lower-precedence hits must still be reported for the fix list"


def test_all_violations_kept_with_fix_text():
    code, v = make_engine(evv={}).check(make_claim(auth_id="", submitted=date(2026, 12, 1)))
    assert set(v) == {"D01", "D07", "D03"}
    assert all(isinstance(t, str) and len(t) > 20 for t in v.values())
