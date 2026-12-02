"""Input cleaning: the data pack is a messy real-world export."""
import csv
from datetime import date

import pytest

import engine as E

ROW = {"claim_id": "C1", "agency_id": "AG1", "payer": "PY01", "patient_id": "P1",
       "service_code": "T1019", "date_of_service": "2026-09-10", "submitted_date": "2026-09-15",
       "units": "8", "auth_id": "A1", "modifier": "", "frequency_code": "1",
       "original_claim_id": "", "billed_amount": "48.8"}


@pytest.mark.parametrize("raw,expected", [
    ("PY01", "PY01"), ("NORTHWIND HP", "PY01"), ("Northwind Health Plan", "PY01"),
    ("PY02", "PY02"), ("Harbor Medicaid Plan", "PY02"), ("Harbor Medicaid", "PY02"),
    ("PY03", "PY03"), ("SUMMIT CARE", "PY03"), ("Summit Care Partners", "PY03"),
    ("  summit care  ", "PY03"),
])
def test_payer_aliases(raw, expected):
    assert E.norm_claim({**ROW, "payer": raw})["payer"] == expected


def test_every_payer_spelling_in_the_data_is_known():
    for f in ("claims_history.csv", "claims_to_check.csv"):
        for r in E.load(E.DATA / f):
            assert r["payer"].strip().upper() in E.PAYER_ALIASES, r["payer"]


def test_unknown_payer_fails_loudly():
    with pytest.raises(ValueError, match="unknown payer"):
        E.norm_claim({**ROW, "payer": "Acme Health"})


@pytest.mark.parametrize("raw", ["2026-09-13", "09/13/2026", " 2026-09-13 "])
def test_both_date_formats(raw):
    assert E.parse_date(raw) == date(2026, 9, 13)


def test_bad_date_rejected():
    with pytest.raises(ValueError):
        E.parse_date("13/09/2026")  # day-first is not a supported format


def test_codes_trimmed_and_uppercased():
    c = E.norm_claim({**ROW, "service_code": "T1019 ", "modifier": " u2", "auth_id": " A1 "})
    assert (c["service_code"], c["modifier"], c["auth_id"]) == ("T1019", "U2", "A1")


def test_exact_duplicate_rows_dropped_but_distinct_rows_kept(tmp_path):
    p = tmp_path / "claims.csv"
    with open(p, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=ROW.keys())
        w.writeheader()
        w.writerow(ROW)
        w.writerow(ROW)                               # export artefact
        w.writerow({**ROW, "claim_id": "C2"})         # a real second claim
    assert [c["claim_id"] for c in E.load_claims(p)] == ["C1", "C2"]


def test_history_dedup_count():
    assert len(E.load(E.DATA / "claims_history.csv")) == 3862
    assert len(E.load_claims(E.DATA / "claims_history.csv")) == 3830


def test_load_reference_evv_rules(tmp_path):
    """Only verified visits count; visit belongs to clock-in date; same-day visits sum."""
    (tmp_path / "authorizations.csv").write_text(
        "auth_id,patient_id,payer_id,service_code,start_date,end_date,units_authorized\n"
        "A1,P1,PY01,T1019 ,2026-09-01,2026-11-30,40\n")
    (tmp_path / "evv_visits.csv").write_text(
        "visit_id,caregiver_id,patient_id,service_code,clock_in,clock_out,verification_status\n"
        "V1,G1,P1,T1019,2026-09-10 08:00,2026-09-10 09:00,verified\n"
        "V2,G1,P1,T1019,2026-09-10 14:00,2026-09-10 14:30,verified\n"            # same day: +30
        "V3,G1,P1,T1019,2026-09-10 18:00,2026-09-10 20:00,manual_edit_pending\n"  # ignored
        "V4,G1,P1,T1019,2026-09-11 23:00,2026-09-12 01:00,verified\n"            # past midnight
        "V5,G1,P1,T1019,2026-09-13 09:00,2026-09-13 10:00,rejected\n")
    auths, evv, evv_any = E.load_reference(tmp_path)
    assert auths["A1"]["service_code"] == "T1019"
    assert evv[("P1", "T1019", date(2026, 9, 10))] == 90
    assert evv[("P1", "T1019", date(2026, 9, 11))] == 120
    assert ("P1", "T1019", date(2026, 9, 12)) not in evv
    assert ("P1", "T1019", date(2026, 9, 13)) not in evv
    assert evv_any[("P1", "T1019", date(2026, 9, 13))] == ["rejected"]


def test_conflicting_rows_with_same_claim_id_stop_the_run(tmp_path):
    p = tmp_path / "claims.csv"
    with open(p, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=ROW.keys())
        w.writeheader()
        w.writerow(ROW)
        w.writerow({**ROW, "units": "12"})   # same id, different content
    with pytest.raises(ValueError, match="conflicting rows for claim C1"):
        E.load_claims(p)


def test_rows_identical_after_cleaning_are_treated_as_duplicates(tmp_path):
    p = tmp_path / "claims.csv"
    with open(p, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=ROW.keys())
        w.writeheader()
        w.writerow(ROW)
        w.writerow({**ROW, "payer": "NORTHWIND HP", "service_code": "T1019 "})  # same claim, messier export
    assert len(E.load_claims(p)) == 1
