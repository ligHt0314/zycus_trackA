"""Tests for FIXES.md P1 (items 5-9), P2 DOCX (items 10-15), P2 UI (items 16-23), and extra edge cases."""

from __future__ import annotations

import io
import json
from datetime import datetime, timezone
from pathlib import Path

import pytest
from docx import Document
from streamlit.testing.v1 import AppTest

from agent.export import build_docx_filename, export_docx, export_review_report_md
from agent.llm import LLMClient
from agent.models import BusinessInputs, Decision
from agent.orchestrator import reapply_decisions, run_pipeline

ROOT = Path(__file__).resolve().parent.parent
SAMPLE_PATH = ROOT / "samples" / "zycus_sample.json"


def _load_sample() -> BusinessInputs:
    return BusinessInputs(**json.loads(SAMPLE_PATH.read_text(encoding="utf-8")))


def _fixed_now() -> datetime:
    return datetime(2026, 12, 30, 4, 30, tzinfo=timezone.utc)


# ---------------------------------------------------------------------------
# P1 items 5-9: Report correctness & rule alignment
# ---------------------------------------------------------------------------


def test_p1_special_clause_value_source_and_wording_blocks():
    run = run_pipeline(_load_sample(), now=_fixed_now())
    decisions = {
        "F-SC-AFFILIATE_DISCLOSURE": Decision(
            finding_id="F-SC-AFFILIATE_DISCLOSURE",
            action="keep_requested",
            note="Executive sponsor approved broad carve-out on ticket #99.",
            decided_by="Pratik",
            decided_at="2026-12-30T15:30:00+05:30",
        ),
        "F-TMPL-T1": Decision(
            finding_id="F-TMPL-T1",
            action="accept",
            note="Added mutual-roles definition",
            decided_by="Pratik",
            decided_at="2026-12-30T15:30:00+05:30",
        ),
        "F-TMPL-T2": Decision(
            finding_id="F-TMPL-T2",
            action="accept",
            note="Updated survival trigger",
            decided_by="Pratik",
            decided_at="2026-12-30T15:30:00+05:30",
        ),
    }
    updated = reapply_decisions(run, decisions)
    sc_fv = updated.fields["special_clause"]
    assert sc_fv.value is not None
    assert "without the prior written consent" in sc_fv.value
    assert sc_fv.source == "library"

    report = export_review_report_md(updated)
    assert "Inserted Text" in report
    assert "Declined Suggestions" in report
    assert "broad override wording" in report
    assert "narrowed suggestion" in report


def test_p1_purpose_reason_plain_and_shows_both():
    run = run_pipeline(_load_sample(), now=_fixed_now())
    purp = next(f for f in run.findings if f.field == "purpose")
    assert "Removed 'Evaluating'" in purp.reason
    assert "Original:" in purp.reason
    assert "Draft:" in purp.reason


def test_p1_t2_is_review_and_rules_md_lists_all_emitted_rule_ids():
    run = run_pipeline(_load_sample(), now=_fixed_now())
    rules_text = (ROOT / "Rules.md").read_text(encoding="utf-8")
    t2 = next(f for f in run.findings if f.id == "F-TMPL-T2")
    assert t2.status == "REVIEW"
    for f in run.findings:
        assert f.rule_id in rules_text, f"Rule ID {f.rule_id} missing from Rules.md"


# ---------------------------------------------------------------------------
# P2 items 10-15: DOCX polish
# ---------------------------------------------------------------------------


def test_p2_docx_metadata_heading2_page_field_cantsplit_curly_quotes_filename():
    decisions = {
        "F-SC-AFFILIATE_DISCLOSURE": Decision(
            finding_id="F-SC-AFFILIATE_DISCLOSURE",
            action="accept",
            decided_by="Pratik",
            decided_at="2026-12-30T15:30:00+05:30",
        ),
        "F-TMPL-T1": Decision(
            finding_id="F-TMPL-T1",
            action="accept",
            decided_by="Pratik",
            decided_at="2026-12-30T15:30:00+05:30",
        ),
        "F-TMPL-T2": Decision(
            finding_id="F-TMPL-T2",
            action="accept",
            decided_by="Pratik",
            decided_at="2026-12-30T15:30:00+05:30",
        ),
    }
    run = run_pipeline(_load_sample(), decisions=decisions, now=_fixed_now())
    assert run.document is not None

    # Item 15: smart filename
    assert build_docx_filename(run.document) == "NDA_Zycus_Northwind_2026-12-30.docx"

    # Item 14: curly quotes
    assert "\u201cAgreement\u201d" in run.document.preamble
    assert "\u2019" in run.document.full_text

    raw = export_docx(run.document, findings=run.findings, decisions=run.decisions)
    d = Document(io.BytesIO(raw))

    # Item 10: metadata
    assert d.core_properties.author == "NDA Authoring Agent"
    assert d.core_properties.title == "Mutual NDA"

    # Item 11: PAGE field in footer XML
    footer_xml = d.sections[0].footer._element.xml
    assert "PAGE" in footer_xml

    # Inline bold headings at start of each paragraph (keeps NDA + signatures on 1 page)
    inline_headings = [
        p.runs[0].text.strip()
        for p in d.paragraphs
        if p.runs and p.runs[0].bold and p.runs[0].text.startswith(tuple(f"{i}. " for i in range(1, 8)))
    ]
    assert len(inline_headings) == 7
    assert inline_headings[0] == "1. Purpose."
    assert inline_headings[6] == "7. Signatures."
    assert not any(p.style.name == "Heading 2" for p in d.paragraphs)

    # Item 13: cantSplit on signature table row
    assert "cantSplit" in d.tables[0].rows[0]._tr.xml


# ---------------------------------------------------------------------------
# Extra edge-case tests from FIXES.md "Test these"
# ---------------------------------------------------------------------------


def test_edge_paste_mode_offline_says_so_cleanly(monkeypatch):
    monkeypatch.setattr(LLMClient, "available", property(lambda self: False))
    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=15)
    at.run()
    at.radio[0].set_value("Paste request").run()
    assert not at.exception
    assert any("unavailable" in w.value.lower() for w in at.warning)
    next(b for b in at.button if b.label == "Parse into form").click().run()
    assert not at.exception
    assert any(e.value for e in at.error)


def test_edge_click_review_or_draft_before_generating(monkeypatch):
    monkeypatch.setattr(LLMClient, "available", property(lambda self: False))
    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=15)
    at.run()
    at.session_state["step"] = "Review"
    at.run()
    assert not at.exception
    assert any("generate a valid draft" in i.value.lower() for i in at.info)

    at.session_state["step"] = "Draft"
    at.run()
    assert not at.exception
    assert any("generate a valid draft" in i.value.lower() for i in at.info)


def test_edge_changing_inputs_after_deciding_clears_old_decisions(monkeypatch):
    monkeypatch.setattr(LLMClient, "available", property(lambda self: False))
    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=15)
    at.run()
    next(t for t in at.text_input if t.key == "in_reviewer_name").set_value("Pratik").run()
    next(b for b in at.button if b.label == "Generate draft").click().run()
    next(r for r in at.radio if r.key == "radio_F-SC-AFFILIATE_DISCLOSURE").set_value(
        "Accept proposed wording"
    ).run()
    next(b for b in at.button if b.key == "save_F-SC-AFFILIATE_DISCLOSURE").click().run()
    assert "F-SC-AFFILIATE_DISCLOSURE" in at.session_state["decisions"]

    # Go back to Inputs and modify term -> old decisions must clear!
    next(b for b in at.button if b.label == "← Back to Inputs").click().run()
    next(t for t in at.text_input if t.key == "in_term").set_value("3 years").run()
    assert at.session_state["decisions"] == {}


def test_edge_edit_dropping_liability_safeguard_is_flagged(monkeypatch):
    monkeypatch.setattr(LLMClient, "available", property(lambda self: False))
    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=15)
    at.run()
    next(b for b in at.button if b.label == "Generate draft").click().run()
    next(r for r in at.radio if r.key == "radio_F-SC-AFFILIATE_DISCLOSURE").set_value(
        "Edit wording"
    ).run()
    next(t for t in at.text_area if t.key == "edit_txt_F-SC-AFFILIATE_DISCLOSURE").set_value(
        "Notwithstanding the foregoing, a Party may disclose to its Affiliates who need to know for the Purpose."
    ).run()
    assert any("✗ Party remains liable" in c.value for c in at.caption)
