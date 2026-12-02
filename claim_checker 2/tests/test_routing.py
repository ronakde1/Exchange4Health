"""Human-in-the-loop routing: route on the most severe hit, never auto-fix a blocker."""
import pytest

import engine as E
from predict import ROUTE, SEVERITY, route_for


def test_every_code_has_a_route_with_known_tier():
    assert set(ROUTE) == set(E.FIXES) | {None}
    for r in ROUTE.values():
        assert r.split(" ")[0] in SEVERITY


def test_clean_claim_is_ready():
    assert route_for({}).startswith("READY")


def test_clean_claim_that_could_flip_goes_to_review_not_ready():
    assert route_for({}, ["DEPENDS_ON_PENDING", "OUTCOME_COULD_CHANGE"]).startswith("REVIEW")
    assert route_for({}, ["DEPENDS_ON_PENDING"]).startswith("READY")   # dependency with no risk


def test_flags_never_downgrade_a_denial_route():
    assert route_for({"D05": ""}, ["OUTCOME_COULD_CHANGE"]).startswith("STOP")
    assert route_for({"D02": ""}, ["OUTCOME_COULD_CHANGE"]).startswith("HOLD")


@pytest.mark.parametrize("hits,tier", [
    ({"D09": "", "D05": "", "D06": ""}, "STOP"),        # the bug found in the UI
    ({"D04": "", "D03": ""}, "ESCALATE"),
    ({"D10": "", "D01": ""}, "HOLD"),
    ({"D09": "", "D10": ""}, "HOLD"),       # provisional Summit rule needs a supervisor
    ({"D09": "", "D04": ""}, "AUTO-FIX"),
    ({"D05": "", "D03": ""}, "STOP"),
])
def test_route_uses_most_severe_hit(hits, tier):
    assert route_for(hits).split(" ")[0] == tier


@pytest.mark.parametrize("code", ["D01", "D02", "D03", "D05", "D08", "D10"])
def test_evidence_auth_duplicate_and_writeoff_never_auto_fixed(code):
    assert not ROUTE[code].startswith(("AUTO-FIX", "READY"))
