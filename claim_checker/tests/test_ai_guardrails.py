"""AI rule discovery with a fake Anthropic client: no network, no cost.

Discovery may only PROPOSE rules (a person approves before anything is encoded), only
reads claims from before the validation cutoff, and can never change the engine.
Claim guidance is fully deterministic: no AI-written text reaches a claim page."""
import json
from types import SimpleNamespace

import pytest

import ai_assist
import engine as E


class FakeClient:
    def __init__(self, parsed=None):
        self.parsed, self.calls = parsed, []
        self.messages = SimpleNamespace(parse=self._parse)

    def _parse(self, **kw):
        self.calls.append(kw)
        return self.parsed


def test_per_claim_ai_text_feature_removed():
    """Per-claim AI text was removed after review: it kept reading as guidance."""
    assert not hasattr(ai_assist, "notes") and not hasattr(ai_assist, "check_note")


def test_discover_writes_pending_proposals_and_never_changes_engine(tmp_path, monkeypatch):
    monkeypatch.setattr(ai_assist, "OUT", tmp_path)
    parsed = ai_assist.Discovery(summary="s", candidates=[ai_assist.CandidateRule(
        payer_id="PY03", denial_code="D10", rule_statement="whole hours", machine_check="units % 4 == 0",
        effective_from="2026-07-01", evidence="e", counter_evidence="c", confidence="high",
        recommendation="encode_rule")])
    fake = FakeClient(parsed=SimpleNamespace(parsed_output=parsed, stop_reason="end_turn",
                                             usage=SimpleNamespace(input_tokens=1, output_tokens=1)))
    monkeypatch.setattr(ai_assist.anthropic, "Anthropic", lambda: fake)
    before = (list(E.PRECEDENCE), E.LEARNED_RULES_ENABLED)
    ai_assist.discover()
    out = json.load(open(tmp_path / "rule_candidates.json"))
    assert out["status"].startswith("PENDING HUMAN REVIEW")
    assert (list(E.PRECEDENCE), E.LEARNED_RULES_ENABLED) == before
    assert fake.calls[0]["model"] == "claude-sonnet-5-5"


def test_discovery_input_is_denials_documented_rules_cannot_explain():
    groups = ai_assist.residual_profile()
    assert E.LEARNED_RULES_ENABLED is True               # flag restored
    remarks = " ".join(g["remark"] for g in groups)
    assert "amendment 3" in remarks                       # the hidden rule is surfaced
    assert all(g["n_unexplained"] > 0 for g in groups)


def test_learned_flag_restored_even_if_profiling_fails(monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("disk error")
    monkeypatch.setattr(ai_assist, "simulate", boom)
    with pytest.raises(RuntimeError):
        ai_assist.residual_profile()
    assert E.LEARNED_RULES_ENABLED is True


def test_discover_refusal_writes_nothing(tmp_path, monkeypatch):
    monkeypatch.setattr(ai_assist, "OUT", tmp_path)
    fake = FakeClient(parsed=SimpleNamespace(parsed_output=None, stop_reason="refusal",
                                             usage=SimpleNamespace(input_tokens=1, output_tokens=0)))
    monkeypatch.setattr(ai_assist.anthropic, "Anthropic", lambda: fake)
    with pytest.raises(SystemExit):
        ai_assist.discover()
    assert not (tmp_path / "rule_candidates.json").exists()


def test_discovery_defaults_to_pre_cutoff_claims_only():
    pre = ai_assist.residual_profile()
    full = ai_assist.residual_profile(before=None)
    assert sum(g["n_unexplained"] for g in pre) < sum(g["n_unexplained"] for g in full)
    assert all(g["date_of_service_range"][1] < str(E.VALIDATION_CUTOFF) for g in pre)
    assert any("amendment 3" in g["remark"] for g in pre)   # the hidden rule is visible pre-cutoff
