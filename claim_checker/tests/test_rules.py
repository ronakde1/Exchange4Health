"""Unit tests for individual payer rules (python3 -m unittest -v)."""
import unittest
from datetime import date
import engine as E

AUTH = {"auth_id": "A1", "patient_id": "P1", "payer_id": "PY01", "service_code": "T1019",
        "start": date(2026, 9, 1), "end": date(2026, 11, 30), "units_authorized": 40}

def claim(**kw):
    c = {"claim_id": "C1", "payer": "PY01", "patient_id": "P1", "service_code": "T1019",
         "dos": date(2026, 9, 10), "submitted": date(2026, 9, 15), "units": 8, "auth_id": "A1",
         "modifier": "", "frequency_code": "1"}
    c.update(kw)
    return c

def eng(minutes=120, auth=None):
    a = dict(AUTH, **(auth or {}))
    return E.Engine({"A1": a}, {("P1", a["service_code"], date(2026, 9, 10)): minutes})

class Rules(unittest.TestCase):
    def test_clean_claim_paid(self):
        self.assertEqual(eng().check(claim())[0], None)

    def test_northwind_8_minute_rule(self):
        self.assertEqual(E.evv_units("PY01", 38), 3)   # 2 units + 8 min -> 3
        self.assertEqual(E.evv_units("PY01", 37), 2)   # 2 units + 7 min -> 2
        self.assertEqual(E.evv_units("PY02", 44), 2)   # Harbor: whole units only

    def test_d09_units_above_evv(self):
        self.assertEqual(eng(minutes=100).check(claim(units=8))[0], "D09")

    def test_d01_no_evv(self):
        self.assertEqual(eng(minutes=0).check(claim())[0], "D01")

    def test_northwind_timely_filing_bulletin(self):
        # 40 days late: allowed after 1 Aug (45-day limit), denied before (30-day)
        e = eng(auth={"start": date(2026, 6, 1)})
        self.assertEqual(e.check(claim(submitted=date(2026, 10, 20)))[0], None)
        self.assertEqual(E.timely_limit("PY01", date(2026, 7, 31)), 30)

    def test_harbor_weekend_modifier(self):
        self.assertEqual(E.required_modifier("PY02", "T1019", date(2026, 9, 12)), "U3")  # Saturday
        self.assertEqual(E.required_modifier("PY02", "T1019", date(2026, 8, 29)), "U2")  # Sat, pre-bulletin
        self.assertEqual(E.required_modifier("PY02", "T1019", date(2026, 9, 14)), "U2")  # Monday

    def test_d07_and_d08(self):
        self.assertEqual(eng().check(claim(auth_id=""))[0], "D07")
        # auth starts the day after the date of service -> not valid for that date
        self.assertEqual(eng(auth={"start": date(2026, 9, 11)}).check(claim())[0], "D08")
        # EVV is checked before authorization validity (precedence learned from history)
        self.assertEqual(eng(minutes=0, auth={"start": date(2026, 9, 11)}).check(claim())[0], "D01")

    def test_d02_auth_drawdown(self):
        e = eng(minutes=600)
        first = claim(units=36)
        self.assertIsNone(e.check(first)[0]); e.commit(first, paid=True)
        self.assertEqual(e.check(claim(claim_id="C2", units=8, frequency_code="7"))[0], "D02")

    def test_d05_duplicate_but_not_corrected(self):
        e = eng()
        e.commit(claim(), paid=False)
        self.assertEqual(e.check(claim(claim_id="C2"))[0], "D05")
        self.assertIsNone(e.check(claim(claim_id="C3", frequency_code="7"))[0])

    def test_summit_amendment3_whole_hours(self):
        e = eng(auth={"payer_id": "PY03"})
        self.assertEqual(e.check(claim(payer="PY03", units=6))[0], "D10")
        self.assertIsNone(e.check(claim(payer="PY03", units=8))[0])

if __name__ == "__main__":
    unittest.main()


class SaferAdvice(unittest.TestCase):
    def test_d10_advice_does_not_tell_biller_to_cut_supported_units(self):
        e = eng(auth={"payer_id": "PY03"})                      # 120 verified min = 8 units
        txt = e.check(claim(payer="PY03", units=6))[1]["D10"]
        self.assertIn("Confirm the amendment", txt)
        self.assertIn("gives up 2 verified units", txt)
        self.assertIn("do not cut supported units", txt)
        self.assertNotIn("Reduce units to", txt)

    def test_d10_advice_never_claims_unverified_care_is_lost(self):
        """C019757 case: 483 min supports 32 units, 34 billed -> 32 loses nothing verified."""
        e = E.Engine({"A1": dict(AUTH, payer_id="PY03")}, {("P1", "T1019", date(2026, 9, 10)): 483})
        v = e.check(claim(payer="PY03", units=34))[1]
        self.assertIn("D09", v)
        self.assertIn("supports 32 units", v["D10"])
        self.assertIn("no verified care is given up", v["D10"])
        self.assertNotIn("gives up", v["D10"])

    def test_d10_advice_without_evv(self):
        e = E.Engine({"A1": dict(AUTH, payer_id="PY03")}, {})
        v = e.check(claim(payer="PY03", units=6))[1]
        self.assertIn("no verified EVV time", v["D10"])
