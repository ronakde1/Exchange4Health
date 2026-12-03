"""Review UI: pages render, human decisions are enforced and logged."""
import csv

import pytest

import app as A


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(A, "DECISIONS", tmp_path / "decisions.csv")
    monkeypatch.setattr(A, "RULE_DECISIONS", tmp_path / "rule_decisions.csv")
    A.app.config["TESTING"] = True
    return A.app.test_client()


def test_pages_render(client):
    for url in ["/", "/?route=STOP", "/?route=READY", "/claim/C021703", "/claim/C018960", "/rules", "/ruleset"]:
        assert client.get(url).status_code == 200, url


def test_queue_filter_counts_match_router(client):
    html = client.get("/?route=STOP").get_data(as_text=True)
    stop_ids = [c["claim_id"] for c in A.PENDING if A.route_group(A.RES[c["claim_id"]][1]) == "STOP"]
    assert all(i in html for i in stop_ids)
    ready = next(c["claim_id"] for c in A.PENDING if A.RES[c["claim_id"]][0] is None)
    assert f">{ready}<" not in html


def test_unknown_claim_is_404(client):
    assert client.get("/claim/NOPE").status_code == 404


def test_override_requires_comment_and_is_not_logged(client):
    r = client.post("/claim/C021703", data={"decision": "override-submit", "comment": "  "})
    assert r.status_code == 302 and "err=1" in r.headers["Location"]
    assert not A.DECISIONS.exists()


def test_approve_and_override_are_logged_with_timestamp(client):
    client.post("/claim/C021703", data={"decision": "approve-fix", "comment": ""})
    client.post("/claim/C018960", data={"decision": "override-hold", "comment": "auth renewal pending"})
    rows = list(csv.DictReader(open(A.DECISIONS)))
    assert [(r["id"], r["decision"]) for r in rows] == [("C021703", "approve-fix"), ("C018960", "override-hold")]
    assert all(r["timestamp"] for r in rows)
    assert "override-hold" in client.get("/?route=READY").get_data(as_text=True)


def test_invalid_decision_value_rejected(client):
    r = client.post("/claim/C021703", data={"decision": "submit-to-payer", "comment": "x"})
    assert r.status_code == 400
    assert not A.DECISIONS.exists()


def test_rule_approval_logged(client):
    client.post("/rules", data={"id": "PY03|D10|1", "decision": "approve"})
    rows = list(csv.DictReader(open(A.RULE_DECISIONS)))
    assert rows[0]["id"] == "PY03|D10|1" and rows[0]["decision"] == "approve"



def test_claim_page_lists_every_rule_hit(client):
    html = client.get("/claim/C021703").get_data(as_text=True)
    for code in A.RES["C021703"][1]:
        assert code in html


def test_html_escaped(client, monkeypatch):
    c = next(x for x in A.PENDING if x["claim_id"] == "C018960")
    monkeypatch.setitem(c, "agency_id", "<script>alert(1)</script>")
    assert "<script>alert(1)" not in client.get("/claim/C018960").get_data(as_text=True)


def test_flags_and_sources_shown_on_claim_page(client):
    html = client.get("/claim/C019233").get_data(as_text=True)
    assert "PROVISIONAL_RULE" in html and "Source:" in html and "PROVISIONAL - Summit" in html


def test_search_and_flag_filter(client):
    html = client.get("/?q=C020537").get_data(as_text=True)
    assert "C020537" in html and "C021703" not in html
    html = client.get("/?flag=PROVISIONAL_RULE").get_data(as_text=True)
    ids = [c["claim_id"] for c in A.PENDING if "PROVISIONAL_RULE" in A.RES[c["claim_id"]][2]]
    assert len(ids) == 18 and all(i in html for i in ids)


def test_headline_metric_is_out_of_time(client):
    assert "out-of-time" in client.get("/").get_data(as_text=True)
    assert A.METRICS["n"] == 1090


def test_claim_pages_contain_no_ai_written_text(client):
    """Guidance on a claim page comes only from the engine (route, fixes, sources, flags)."""
    for cid in ("C021649", "C019757", "C020691", "C021703"):
        html = client.get(f"/claim/{cid}").get_data(as_text=True)
        assert "AI explanation" not in html and "claude-haiku" not in html
        assert "Source:" in html or "All payer rules pass" in html
    assert not hasattr(A, "NOTES")


def test_ruleset_reflects_engine(client):
    import engine as E
    html = client.get("/ruleset").get_data(as_text=True)
    assert all(code in html for code in E.RULE_SOURCES)
    assert "Provisional" in html and "D99" in html
    assert f"{E.PY02_DAILY_MAX} paid units per member per day" in html
    assert "30 days; 45 days for dates of service from 1 Aug 2026" in html and "60 days" in html
    assert " &gt; ".join(E.PRECEDENCE_BY_PAYER["PY03"]) in html
