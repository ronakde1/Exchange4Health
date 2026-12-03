"""Shared fixtures. Tests never touch the real output/ folder or call the API."""
import sys
from datetime import date
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import engine as E  # noqa: E402


def make_claim(**kw):
    c = {"claim_id": "C1", "agency_id": "AG1", "payer": "PY01", "patient_id": "P1",
         "service_code": "T1019", "dos": date(2026, 9, 10), "submitted": date(2026, 9, 15),
         "units": 8, "auth_id": "A1", "modifier": "", "frequency_code": "1",
         "billed_amount": "48.8", "status": "", "denial_code": "", "remark": ""}
    c.update(kw)
    return c


def make_auth(**kw):
    a = {"auth_id": "A1", "patient_id": "P1", "payer_id": "PY01", "service_code": "T1019",
         "start": date(2026, 9, 1), "end": date(2026, 11, 30), "units_authorized": 40}
    a.update(kw)
    return a


def make_engine(auths=None, evv=None):
    """auths: list of auth dicts; evv: {(patient, service, date): verified minutes}."""
    auths = auths if auths is not None else [make_auth()]
    evv = evv if evv is not None else {("P1", "T1019", date(2026, 9, 10)): 120}
    return E.Engine({a["auth_id"]: a for a in auths}, evv)


@pytest.fixture(scope="session")
def real_run():
    """One full run over the real data pack, shared by the integration tests."""
    hist = E.load_claims(E.DATA / "claims_history.csv")
    pending = E.load_claims(E.DATA / "claims_to_check.csv")
    return hist, pending, E.simulate(hist, pending)


@pytest.fixture(autouse=True)
def _restore_learned_flag():
    yield
    E.LEARNED_RULES_ENABLED = True
