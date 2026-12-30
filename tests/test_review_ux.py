"""Tests for value-card editing (R-TERM/R-SURV/R-LAW), index=None radios, and non-solicit UX."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

from streamlit.testing.v1 import AppTest

from agent.clause_agent import _normalise_defined_term_party, evaluate_special_clause
from agent.config_loader import load_yaml
from agent.export import export_review_report_md
from agent.llm import LLMClient
from agent.models import BusinessInputs
from agent.orchestrator import run_pipeline
from agent.reviewer import UNKNOWN_SAFEGUARD_LABELS, verify_proposal

ROOT = Path(__file__).resolve().parent.parent


def test_ui_no_decision_saves_without_chosen_action(monkeypatch):
    monkeypatch.setattr(LLMClient, "available", property(lambda self: False))
    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=15)
    at.run()
    next(t for t in at.text_input if t.key == "in_reviewer_name").set_value("Pratik").run()
    next(b for b in at.button if b.label == "Generate draft").click().run()

    # Every radio starts unselected (index=None)
    for r in at.radio:
        if r.key and r.key.startswith("radio_"):
            assert r.value is None

    next(b for b in at.button if b.key == "save_F-SC-AFFILIATE_DISCLOSURE").click().run()
    assert at.session_state["decisions"] == {}
    assert any("choose an action" in e.value.lower() for e in at.error)


def test_ui_change_term_to_2_years_clears_flag_and_keeps_other_decisions(monkeypatch):
    monkeypatch.setattr(LLMClient, "available", property(lambda self: False))
    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=15)
    at.run()

    next(t for t in at.text_input if t.key == "in_reviewer_name").set_value("Pratik").run()
    next(t for t in at.text_input if t.key == "in_term").set_value("10 years").run()
    next(b for b in at.button if b.label == "Generate draft").click().run()
    assert any(f.id == "F-TERM-RANGE" for f in at.session_state["run"].findings)

    # Save another decision first
    next(r for r in at.radio if r.key == "radio_F-TMPL-T1").set_value(
        "Add mutual-roles definition sentence"
    ).run()
    next(b for b in at.button if b.key == "save_F-TMPL-T1").click().run()
    assert "F-TMPL-T1" in at.session_state["decisions"]

    # Check value-card options: 'Change the value' and 'Approve as an exception'
    term_radio = next(r for r in at.radio if r.key == "radio_F-TERM-RANGE")
    assert term_radio.options == ["Change the value", "Approve as an exception"]
    assert term_radio.value is None

    # Change term from 10 years -> 2 years
    term_radio.set_value("Change the value").run()
    next(t for t in at.text_input if t.key == "newval_F-TERM-RANGE").set_value("2 years").run()
    next(b for b in at.button if b.key == "save_F-TERM-RANGE").click().run()

    run = at.session_state["run"]
    assert not any(f.id == "F-TERM-RANGE" for f in run.findings)
    assert run.fields["term"].value == "two (2) years"
    assert "F-TMPL-T1" in at.session_state["decisions"]
    assert run.all_checks_passed()


def test_non_solicit_uses_defined_party_lists_differences_placement_and_plain_labels():
    clause_lib = load_yaml("clause_library.yaml")
    raw_draft = (
        "In addition, for twelve (12) months, neither party shall solicit or hire any employee "
        "of the other party involved in the evaluation, except via general job advertisements."
    )
    assert _normalise_defined_term_party("neither party and other party") == "neither Party and other Party"

    responses = [
        json.dumps(
            {
                "clause_type": "unknown",
                "draft_text": raw_draft,
                "differences": [],
                "placement_note": "",
                "reason": "Hiring restriction requested.",
            }
        ),
        json.dumps(
            {
                "checks": [
                    {"key": "U1_reciprocal", "passed": True, "note": "Both sides."},
                    {"key": "U2_no_conflict", "passed": True, "note": "No conflict."},
                    {"key": "U3_scoped", "passed": True, "note": "12 months."},
                    {"key": "U4_matches_request", "passed": False, "note": "Added solicitation & carve-out."},
                ]
            }
        ),
    ]

    class _FM:
        def __init__(self, resps):
            self.resps = list(resps)

        def generate_content(self, **kwargs):
            return SimpleNamespace(text=self.resps.pop(0))

    class _FG:
        def __init__(self, resps):
            self.models = _FM(resps)

    llm = LLMClient(api_key="test", client=_FG(responses))
    req = "Stop either side from hiring the other's employees for 12 months."
    finding, proposal, err = evaluate_special_clause(req, clause_lib, llm)
    assert err is None and finding is not None and proposal is not None
    assert "neither Party" in proposal.proposed_text
    assert "other Party" in proposal.proposed_text
    assert any("soliciting" in d.lower() for d in finding.changes_from_request)
    assert any("evaluation" in d.lower() for d in finding.changes_from_request)
    assert any("advertisement" in d.lower() for d in finding.changes_from_request)
    assert finding.placement_note is not None
    assert "Section 4" in finding.placement_note

    finding, proposal, _ = verify_proposal(finding, proposal, clause_lib, llm)
    assert proposal.safeguards["U4_matches_request"] is False

    # Plain labels used in Markdown report (no raw U1_reciprocal)
    run = run_pipeline(
        BusinessInputs(
            contract_type="Mutual NDA",
            disclosing_party="Zycus Inc.",
            receiving_party="Acme Analytics LLC",
            effective_date="15 January 2027",
            term="2 years",
            governing_law="State of Delaware, USA",
            survival_period="3 years",
            purpose="Exploring an analytics software partnership",
            special_clause=req,
        ),
    )
    run = run.model_copy(update={"proposal": proposal})
    report = export_review_report_md(run, safeguard_labels=UNKNOWN_SAFEGUARD_LABELS)
    assert "Applies to both sides" in report
    assert "Matches what was asked" in report
    assert "U1_reciprocal" not in report
