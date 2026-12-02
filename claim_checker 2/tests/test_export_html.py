"""Offline review page: self-contained, complete and safe."""
import json
import re

import export_html
import engine as E


def _payload(html):
    m = re.search(r'<script id=data type="application/json">(.*?)</script>', html, re.S)
    return json.loads(m.group(1).replace("<\\/", "</"))


def test_page_contains_every_pending_claim(tmp_path, monkeypatch):
    monkeypatch.setattr(export_html, "OUT", tmp_path)
    html = export_html.build().read_text()
    data = _payload(html)
    assert len(data["rows"]) == 546
    assert sum(data["summary"]["tiers"].values()) == 546
    assert "http://" not in html and "https://" not in html      # works offline, no external assets


def test_page_escapes_script_injection(tmp_path, monkeypatch):
    monkeypatch.setattr(export_html, "OUT", tmp_path)
    real = E.load_claims

    def evil(path):
        rows = real(path)
        if "claims_to_check" in str(path):
            rows[0]["agency_id"] = "</script><script>alert(1)</script>"
        return rows
    monkeypatch.setattr(export_html, "load_claims", evil)
    html = export_html.build().read_text()
    assert "</script><script>alert(1)" not in html
    assert _payload(html)["rows"]                                 # still parses
    assert "innerHTML" not in html                                # rendered with textContent only


def test_offline_page_has_no_ai_written_text(tmp_path, monkeypatch):
    monkeypatch.setattr(export_html, "OUT", tmp_path)
    html = export_html.build().read_text()
    rows = _payload(html)["rows"]
    assert all("note" not in r for r in rows) and "AI explanation" not in html
