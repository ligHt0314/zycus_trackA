"""Phase 3 tests: LLM wrapper, retry/cap, intake, clause agent, independent reviewer, fallbacks."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

from agent.clause_agent import evaluate_special_clause
from agent.config_loader import load_yaml
from agent.intake import parse_pasted_request, rewrite_purpose
from agent.llm import LLMClient
from agent.models import BusinessInputs
from agent.orchestrator import run_pipeline
from agent.reviewer import verify_proposal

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


def test_llm_retries_once_on_invalid_json_then_succeeds():
    fake = _FakeGenAI(
        [
            "not valid json",
            json.dumps({"noun_phrase": "a potential vendor relationship for ERP integration"}),
        ]
    )
    llm = LLMClient(api_key="test-key", client=fake)
    val, reworded, ok, missing, err = rewrite_purpose(
        "Evaluating a potential vendor relationship for ERP integration",
        llm,
    )
    assert err is None
    assert ok is True
    assert missing == []
    assert reworded is True
    assert val == "a potential vendor relationship for ERP integration"
    assert llm.calls_made == 2


def test_llm_retries_once_on_api_error_then_falls_back():
    fake = _FakeGenAI([RuntimeError("timeout"), RuntimeError("timeout")])
    llm = LLMClient(api_key="test-key", client=fake)
    val, reworded, ok, missing, err = rewrite_purpose(
        "Evaluating a potential vendor relationship for software integration",
        llm,
    )
    assert err is not None
    assert ok is True
    assert reworded is True
    assert val == "a potential vendor relationship for software integration"
    assert llm.calls_made == 2


def test_llm_call_cap_blocks_extra_calls():
    fake = _FakeGenAI([json.dumps({"noun_phrase": "a project"})])
    llm = LLMClient(api_key="test-key", max_calls=1, client=fake)
    val1, _, _, _, _ = rewrite_purpose("Evaluating a project", llm)
    assert val1 == "a project"
    parsed, err = parse_pasted_request("Need an NDA with Acme Inc.", llm)
    assert parsed is None
    assert "cap" in (err or "").lower()
    assert llm.calls_made == 1


def test_purpose_rewrite_rejects_dropped_facts_fr10():
    fake = _FakeGenAI([json.dumps({"noun_phrase": "a vendor integration project"})])
    llm = LLMClient(api_key="test-key", client=fake)
    orig = "Evaluating Project Helios integration for 2027"
    val, reworded, ok, missing, err = rewrite_purpose(orig, llm)
    assert ok is False
    assert reworded is False
    assert val == orig
    assert "2027" in missing and "Helios" in missing


def test_intake_parses_without_inventing_missing_fields():
    fake = _FakeGenAI(
        [
            json.dumps(
                {
                    "contract_type": "Mutual NDA",
                    "disclosing_party": "Zycus Inc.",
                    "receiving_party": "Beta Corp.",
                    "effective_date": None,
                    "term": "2 years",
                    "governing_law": None,
                    "survival_period": None,
                    "purpose": None,
                    "special_clause": None,
                    "payment_terms": None,
                    "contract_value": None,
                    "indemnification_cap": None,
                    "liability_cap": None,
                }
            )
        ]
    )
    llm = LLMClient(api_key="test-key", client=fake)
    parsed, err = parse_pasted_request(
        "Draft a Mutual NDA between Zycus Inc. and Beta Corp. for 2 years.",
        llm,
    )
    assert err is None
    assert parsed is not None
    assert parsed.disclosing_party == "Zycus Inc."
    assert parsed.governing_law is None
    assert parsed.effective_date is None


def test_unknown_clause_non_solicit_drafted_and_independently_reviewed():
    clause_lib = load_yaml("clause_library.yaml")
    draft = (
        "In addition, during the Term and for twelve (12) months thereafter, neither Party "
        "shall directly solicit for employment any employee of the other Party involved in the Purpose."
    )
    fake = _FakeGenAI(
        [
            # Clause agent response
            json.dumps(
                {
                    "clause_type": "unknown",
                    "draft_text": draft,
                    "reason": "Non-solicitation is outside the standard NDA clause library.",
                }
            ),
            # Independent reviewer response
            json.dumps(
                {
                    "checks": [
                        {"key": "U1_reciprocal", "passed": True, "note": "Applies to both sides."},
                        {"key": "U2_no_conflict", "passed": True, "note": "No conflict."},
                        {"key": "U3_scoped", "passed": True, "note": "12-month scope."},
                        {"key": "U4_matches_request", "passed": True, "note": "Matches request."},
                    ]
                }
            ),
        ]
    )
    llm = LLMClient(api_key="test-key", client=fake)
    finding, proposal, err = evaluate_special_clause(
        "Add a 1-year mutual non-solicit for employees involved in the evaluation.",
        clause_lib,
        llm,
    )
    assert err is None and finding is not None and proposal is not None
    assert finding.rule_id == "R-SC-3"
    assert finding.status == "REVIEW"
    assert proposal.origin == "model"
    assert proposal.proposed_text == draft

    finding, proposal, rev_err = verify_proposal(finding, proposal, clause_lib, llm)
    assert rev_err is None
    assert proposal.verified is True
    assert finding.status == "REVIEW"  # Never lowered to AUTO!

    # Confirm independent Reviewer did NOT see the drafter's reasoning
    reviewer_prompt = fake.models.calls[1]["contents"]
    assert "Non-solicitation is outside the standard NDA clause library" not in reviewer_prompt
    assert "<proposed_clause>" in reviewer_prompt
    assert "<original_request>" in reviewer_prompt
    assert "neither Party" in proposal.proposed_text
    assert proposal.placement_note is not None


def test_reviewer_failed_safeguard_stays_visible():
    clause_lib = load_yaml("clause_library.yaml")
    fake = _FakeGenAI(
        [
            json.dumps(
                {
                    "checks": [
                        {"key": "S1_need_to_know", "passed": True, "note": "OK"},
                        {"key": "S2_equal_obligations", "passed": True, "note": "OK"},
                        {"key": "S3_liability", "passed": False, "note": "Reviewer flagged gap"},
                        {"key": "S4_definition", "passed": True, "note": "OK"},
                        {"key": "S5_reciprocal", "passed": True, "note": "OK"},
                    ]
                }
            )
        ]
    )
    llm = LLMClient(api_key="test-key", client=fake)
    finding, proposal, _ = evaluate_special_clause(
        "carve-out for affiliates without prior written consent",
        clause_lib,
        llm,
    )
    assert finding is not None and proposal is not None
    finding, proposal, _ = verify_proposal(finding, proposal, clause_lib, llm)
    assert proposal.verified is False
    assert finding.safeguards["S3_liability"] is False
    assert finding.status == "REVIEW"


def test_pipeline_works_with_no_api_key_phase5_case_11():
    llm = LLMClient(api_key="")
    assert not llm.available
    run = run_pipeline(_load_sample(), now=_fixed_now(), llm=llm)
    assert not run.blocked
    assert run.model_available is False
    assert run.llm_calls == 0
    assert run.document is not None
    assert run.all_checks_passed()
    assert any(f.rule_id == "R-SC-1" and f.status == "REVIEW" for f in run.findings)
    assert any(f.rule_id == "R-CONF-1" and f.status == "REVIEW" for f in run.findings)


def test_pipeline_full_mock_llm_zycus_sample():
    fake = _FakeGenAI(
        [
            # Purpose rewrite
            json.dumps(
                {"noun_phrase": "a potential vendor relationship for procurement software integration"}
            ),
            # Independent reviewer for affiliate library wording
            json.dumps(
                {
                    "checks": [
                        {"key": "S1_need_to_know", "passed": True, "note": "OK"},
                        {"key": "S2_equal_obligations", "passed": True, "note": "OK"},
                        {"key": "S3_liability", "passed": True, "note": "OK"},
                        {"key": "S4_definition", "passed": True, "note": "OK"},
                        {"key": "S5_reciprocal", "passed": True, "note": "OK"},
                    ]
                }
            ),
        ]
    )
    llm = LLMClient(api_key="test-key", client=fake)
    run = run_pipeline(_load_sample(), now=_fixed_now(), llm=llm)
    assert not run.blocked
    assert run.model_available is True
    assert run.llm_calls == 2
    assert run.proposal is not None and run.proposal.verified is True
    assert any(f.rule_id == "R-SC-1" and f.status == "REVIEW" for f in run.findings)
    assert run.all_checks_passed()
