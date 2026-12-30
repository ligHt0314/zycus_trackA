"""Regression tests for FIXES.md P0 items 1 to 4."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
from streamlit.testing.v1 import AppTest

from agent.export import export_review_report_md
from agent.llm import LLMClient
from agent.models import BusinessInputs, Decision, validate_override_reason
from agent.orchestrator import reapply_decisions, run_pipeline

ROOT = Path(__file__).resolve().parent.parent
SAMPLE_PATH = ROOT / "samples" / "zycus_sample.json"


class _FakeModels:
    def __init__(self, responses):
        self._responses = list(responses)
        self.calls = []

    def generate_content(self, **kwargs):
        self.calls.append(kwargs)
        item = self._responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return SimpleNamespace(text=item)


class _FakeGenAI:
    def __init__(self, responses):
        self.models = _FakeModels(responses)


def _load_sample() -> BusinessInputs:
    return BusinessInputs(**json.loads(SAMPLE_PATH.read_text(encoding="utf-8")))


def _fixed_now() -> datetime:
    return datetime(2026, 12, 30, 4, 30, tzinfo=timezone.utc)


def _all_pass_affiliate_review_json() -> str:
    return json.dumps(
        {
            "checks": [
                {"key": "S1_need_to_know", "passed": True, "note": "OK"},
                {"key": "S2_equal_obligations", "passed": True, "note": "OK"},
                {"key": "S3_liability", "passed": True, "note": "OK"},
                {"key": "S4_definition", "passed": True, "note": "OK"},
                {"key": "S5_reciprocal", "passed": True, "note": "OK"},
            ]
        }
    )


# ---------------------------------------------------------------------------
# Item 1: availability diagnostics, sanitized errors, reapply_decisions
# ---------------------------------------------------------------------------


def test_item1_availability_and_sanitized_exception_message():
    llm_missing = LLMClient(api_key="", model="")
    ok, reason = llm_missing.availability()
    assert not ok
    assert "GEMINI_API_KEY" in reason

    secret = "AIza-SUPER-SECRET-VALUE"
    fake = _FakeGenAI(
        [
            RuntimeError(f"403 forbidden for key {secret}"),
            RuntimeError(f"403 forbidden for key {secret}"),
        ]
    )
    llm_err = LLMClient(api_key=secret, client=fake)
    run = run_pipeline(_load_sample(), now=_fixed_now(), llm=llm_err)
    assert run.errors
    joined = " ".join(run.errors)
    assert "RuntimeError" in joined
    assert "403 forbidden" in joined
    assert secret not in joined


def test_item1_reapply_decisions_preserves_llm_metadata_and_trace():
    fake = _FakeGenAI(
        [
            json.dumps(
                {"noun_phrase": "a potential vendor relationship for procurement software integration"}
            ),
            _all_pass_affiliate_review_json(),
        ]
    )
    llm = LLMClient(api_key="test-key", client=fake)
    run = run_pipeline(_load_sample(), now=_fixed_now(), llm=llm)
    assert run.model_available is True
    assert run.llm_calls == 2
    assert any("Clause Agent" in s for s in run.trace)
    assert any("Reviewer Agent" in s for s in run.trace)
    assert any("Purpose Rewriter" in s and "1 call" in s for s in run.trace)

    # Save decisions without re-calling LLM
    decisions = {
        "F-SC-AFFILIATE_DISCLOSURE": Decision(
            finding_id="F-SC-AFFILIATE_DISCLOSURE",
            action="accept",
            note="Accepted narrowed wording",
            decided_at="2026-12-30T10:05:00+05:30",
        ),
        "F-TMPL-T1": Decision(
            finding_id="F-TMPL-T1",
            action="accept",
            note="Added mutual-roles definition",
            decided_at="2026-12-30T10:06:00+05:30",
        ),
        "F-TMPL-T2": Decision(
            finding_id="F-TMPL-T2",
            action="accept",
            note="Use expiry or termination",
            decided_at="2026-12-30T10:07:00+05:30",
        ),
    }
    updated = reapply_decisions(run, decisions)
    assert updated.model_available is True
    assert updated.llm_calls == 2
    assert updated.proposal is not None and updated.proposal.verification == "model"
    assert updated.document is not None and updated.document.pending_review is False
    assert updated.all_checks_passed()
    assert llm.calls_made == 2  # No extra API calls!


# ---------------------------------------------------------------------------
# Item 2: truthful verification labels & offline banner
# ---------------------------------------------------------------------------


def test_item2_offline_never_claims_reviewer_agent_passed():
    llm = LLMClient(api_key="")
    run = run_pipeline(_load_sample(), now=_fixed_now(), llm=llm)
    report = export_review_report_md(run)

    assert run.proposal is not None
    assert run.proposal.verification == "static"
    assert run.proposal.verified is False
    assert run.proposal.verification_label == "Pre-approved library wording. Reviewer Agent did not run."
    assert "Reviewer Agent (all safeguards passed)" not in report
    assert "Checked by Reviewer Agent" not in report
    assert "Pre-approved library wording. Reviewer Agent did not run." in report


def test_item2_ui_shows_model_unavailable_banner(monkeypatch):
    monkeypatch.setattr(LLMClient, "available", property(lambda self: False))
    monkeypatch.setattr(
        LLMClient,
        "availability",
        lambda self: (False, "missing: GEMINI_API_KEY"),
    )
    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=15)
    at.run()
    assert any("unavailable" in c.value.lower() and "GEMINI_API_KEY" in c.value for c in at.caption)
    next(b for b in at.button if b.label == "Generate draft").click().run()
    assert any("model is unavailable" in w.value.lower() for w in at.warning)


# ---------------------------------------------------------------------------
# Item 3: strict override reason, leave_template action, override count
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("bad_reason", ["", "NA", "na", "N/A", "none", "-", "ok", "too short"])
def test_item3_override_reason_rejects_trivial_values(bad_reason: str):
    assert validate_override_reason(bad_reason) is not None


def test_item3_leave_template_records_override_and_surfaces_in_report():
    decisions = {
        "F-SC-AFFILIATE_DISCLOSURE": Decision(
            finding_id="F-SC-AFFILIATE_DISCLOSURE",
            action="accept",
            note="Accepted narrowed wording",
            decided_at="2026-12-30T10:05:00+05:30",
        ),
        "F-TMPL-T1": Decision(
            finding_id="F-TMPL-T1",
            action="leave_template",
            note="Legal approved leaving the original sample text unchanged.",
            decided_at="2026-12-30T10:06:00+05:30",
        ),
        "F-TMPL-T2": Decision(
            finding_id="F-TMPL-T2",
            action="accept",
            note="Use expiry or termination",
            decided_at="2026-12-30T10:07:00+05:30",
        ),
    }
    run = run_pipeline(_load_sample(), decisions=decisions, now=_fixed_now())
    assert run.override_count() == 1
    report = export_review_report_md(run)
    assert "1 override" in report
    assert "**Overrides:** 1" in report
    assert "leave_template" in report


def test_item3_ui_leave_template_rejects_na(monkeypatch):
    monkeypatch.setattr(LLMClient, "available", property(lambda self: False))
    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=15)
    at.run()
    next(t for t in at.text_input if t.key == "in_reviewer_name").set_value("Pratik").run()
    next(b for b in at.button if b.label == "Generate draft").click().run()

    next(r for r in at.radio if r.key == "radio_F-TMPL-T1").set_value(
        "Leave template as is (override)"
    ).run()
    next(t for t in at.text_input if t.key == "reason_F-TMPL-T1").set_value("NA").run()
    next(b for b in at.button if b.key == "save_F-TMPL-T1").click().run()
    assert "F-TMPL-T1" not in at.session_state["decisions"]
    assert any("15 characters" in e.value for e in at.error)

    next(t for t in at.text_input if t.key == "reason_F-TMPL-T1").set_value(
        "Approved by General Counsel for this pilot."
    ).run()
    next(b for b in at.button if b.key == "save_F-TMPL-T1").click().run()
    assert at.session_state["decisions"]["F-TMPL-T1"].action == "leave_template"
    assert at.session_state["run"].override_count() == 1


# ---------------------------------------------------------------------------
# Item 4: keep_requested inserts drafted broad library wording, never raw note
# ---------------------------------------------------------------------------


def test_item4_keep_requested_inserts_broad_library_clause_not_business_note():
    sample = _load_sample()
    decisions = {
        "F-SC-AFFILIATE_DISCLOSURE": Decision(
            finding_id="F-SC-AFFILIATE_DISCLOSURE",
            action="keep_requested",
            note="Executive sponsor approved broad affiliate carve-out on ticket 88.",
            decided_at="2026-12-30T10:05:00+05:30",
        ),
        "F-TMPL-T1": Decision(
            finding_id="F-TMPL-T1",
            action="accept",
            note="Added mutual-roles definition",
            decided_at="2026-12-30T10:06:00+05:30",
        ),
        "F-TMPL-T2": Decision(
            finding_id="F-TMPL-T2",
            action="accept",
            note="Use expiry or termination",
            decided_at="2026-12-30T10:07:00+05:30",
        ),
    }
    run = run_pipeline(sample, decisions=decisions, now=_fixed_now())
    assert run.document is not None
    assert run.override_count() == 1
    full = run.document.full_text
    assert "Receiving party wants a carve-out" not in full
    assert "the Receiving Party may disclose Confidential Information to its affiliates without the prior written consent" in full
    assert run.all_checks_passed()


def test_item4_ui_hides_keep_as_requested_without_broad_entry(monkeypatch):
    monkeypatch.setattr(LLMClient, "available", property(lambda self: False))
    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=15)
    at.run()
    sc = next(t for t in at.text_area if t.key == "in_special_clause")
    sc.set_value("Add a 1-year mutual non-solicit restriction.").run()
    next(b for b in at.button if b.label == "Generate draft").click().run()
    sc_radio = next(r for r in at.radio if r.key == "radio_F-SC-UNKNOWN")
    assert not any("broad wording" in opt.lower() for opt in sc_radio.options)
