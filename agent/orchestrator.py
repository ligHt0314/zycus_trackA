"""Plain Python orchestrator (no agent framework). Supports offline core and LLM agents."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from agent.applicability import check_contract_type, evaluate_applicability
from agent.assemble import assemble_document
from agent.checks import run_consistency_checks
from agent.clause_agent import evaluate_special_clause
from agent.config_loader import load_all_configs
from agent.intake import rewrite_purpose
from agent.llm import LLMClient
from agent.models import BusinessInputs, Decision, Run
from agent.normalise import normalise_inputs
from agent.reviewer import verify_proposal
from agent.validate import validate_inputs


def _sync_special_clause_field(
    fields: dict,
    findings: list,
    proposal,
    decisions: dict[str, Decision],
) -> dict:
    """Update special_clause FieldValue with the actually inserted text & source (FIXES.md #5)."""
    updated = dict(fields)
    sc_findings = [f for f in findings if f.field == "special_clause"]
    if not sc_findings:
        return updated
    f = sc_findings[0]
    dec = decisions.get(f.id)
    raw = f.requested_text or (updated.get("special_clause").raw if updated.get("special_clause") else None)
    if dec is None or dec.action == "remove":
        updated["special_clause"] = updated["special_clause"].model_copy(
            update={"raw": raw, "value": None, "source": "input", "note": "Removed" if dec else "Pending decision"}
        )
    elif dec.action == "accept" and f.proposed_text:
        src = "model" if (proposal and proposal.origin == "model") else "library"
        updated["special_clause"] = updated["special_clause"].model_copy(
            update={"raw": raw, "value": f.proposed_text.strip(), "source": src, "note": "Accepted proposed wording"}
        )
    elif dec.action == "edit" and dec.text and dec.text.strip():
        updated["special_clause"] = updated["special_clause"].model_copy(
            update={"raw": raw, "value": dec.text.strip(), "source": "reviewer", "note": "Edited by reviewer"}
        )
    elif dec.action == "keep_requested" and f.broad_text:
        updated["special_clause"] = updated["special_clause"].model_copy(
            update={"raw": raw, "value": f.broad_text.strip(), "source": "library", "note": "Override: broad library wording"}
        )
    return updated


def update_field_value(
    run: Run,
    field_name: str,
    new_raw: str,
    decisions: dict[str, Decision],
    old_finding_id: str | None = None,
    now: datetime | None = None,
    config_dir: Path | None = None,
) -> tuple[Run | None, str | None]:
    """Update one input field (e.g. term, survival_period, governing_law) and re-validate.

    Deterministic (0 LLM calls). Preserves unaffected decisions, special-clause proposal,
    and LLM run metadata. Returns (updated_run, error_message).
    """
    configs = load_all_configs(config_dir=config_dir)
    cleaned = new_raw.strip() or None
    updated_inputs = run.inputs.model_copy(update={field_name: cleaned})

    fields, meta = normalise_inputs(updated_inputs, configs["playbook"], now=now)
    # Keep existing purpose rewrite if purpose wasn't the edited field
    if field_name != "purpose" and "purpose" in run.fields:
        fields["purpose"] = run.fields["purpose"]
        meta["purpose_fact_check_ok"] = True
        meta["purpose_missing_tokens"] = []

    _, _, na_findings = evaluate_applicability(updated_inputs, configs["contract_types"])
    val_findings, det_proposal = validate_inputs(
        updated_inputs,
        fields,
        meta,
        configs["playbook"],
        configs["clause_library"],
    )

    # Reject blocked edits without corrupting the existing valid Run
    new_blocked = [f for f in val_findings if f.status == "BLOCKED"]
    if new_blocked:
        return None, new_blocked[0].reason

    # Preserve existing special_clause finding & proposal when editing a different field
    proposal = det_proposal
    if field_name != "special_clause":
        existing_sc = [f for f in run.findings if f.field == "special_clause"]
        if existing_sc:
            val_findings = [f for f in val_findings if f.field != "special_clause"]
            val_findings.extend(existing_sc)
            proposal = run.proposal

    all_findings = val_findings + na_findings
    valid_ids = {f.id for f in all_findings if f.status == "REVIEW"}
    kept_decisions = {
        fid: dec
        for fid, dec in decisions.items()
        if fid != old_finding_id and fid in valid_ids
    }

    fields = _sync_special_clause_field(fields, all_findings, proposal, kept_decisions)
    doc = assemble_document(
        fields=fields,
        findings=all_findings,
        template_cfg=configs["nda_template"],
        decisions=kept_decisions,
    )
    checks = run_consistency_checks(
        document=doc,
        findings=all_findings,
        template_cfg=configs["nda_template"],
        decisions=kept_decisions,
    )
    updated_trace = list(run.trace) + [
        f"Updated {field_name} to '{cleaned or ''}' and re-validated (0 calls)"
    ]
    return (
        run.model_copy(
            update={
                "inputs": updated_inputs,
                "fields": fields,
                "findings": all_findings,
                "proposal": proposal,
                "decisions": kept_decisions,
                "document": doc,
                "checks": checks,
                "trace": updated_trace,
            }
        ),
        None,
    )


def reapply_decisions(
    run: Run,
    decisions: dict[str, Decision],
    config_dir: Path | None = None,
) -> Run:
    """Deterministically re-assemble and re-check an existing Run with updated decisions.

    Preserves LLM run metadata (model_available, llm_calls, proposal, trace, errors)
    so saving a decision never resets the report to offline / 0 calls.
    """
    if run.blocked:
        return run.model_copy(update={"decisions": dict(decisions)})
    configs = load_all_configs(config_dir=config_dir)
    updated_fields = _sync_special_clause_field(
        run.fields, run.findings, run.proposal, decisions
    )
    doc = assemble_document(
        fields=updated_fields,
        findings=run.findings,
        template_cfg=configs["nda_template"],
        decisions=decisions,
    )
    checks = run_consistency_checks(
        document=doc,
        findings=run.findings,
        template_cfg=configs["nda_template"],
        decisions=decisions,
    )
    return run.model_copy(
        update={
            "fields": updated_fields,
            "decisions": dict(decisions),
            "document": doc,
            "checks": checks,
        }
    )


def run_pipeline(
    inputs: BusinessInputs,
    decisions: dict[str, Decision] | None = None,
    now: datetime | None = None,
    config_dir: Path | None = None,
    llm: LLMClient | None = None,
    on_step: Callable[[str], None] | None = None,
) -> Run:
    """Execute the NDA authoring pipeline with optional LLM agents and live step callback."""
    configs = load_all_configs(config_dir=config_dir)
    decisions = decisions or {}
    run = Run(
        inputs=inputs,
        decisions=decisions,
        model_available=bool(llm is not None and llm.available),
    )
    if llm is None:
        run.errors.append("Model unavailable (no LLM client configured).")
    else:
        ok, avail_reason = llm.availability()
        if not ok:
            run.errors.append(f"Model unavailable ({avail_reason}).")

    def _step(msg: str) -> None:
        run.trace.append(msg)
        if on_step is not None:
            on_step(msg)

    # Step 1: Contract type check (FR-07)
    supported, canonical_type, type_finding = check_contract_type(
        inputs.contract_type,
        configs["contract_types"],
    )
    _step("Checked contract type")
    if not supported:
        assert type_finding is not None
        run.findings.append(type_finding)
        run.blocked = True
        _step("Stopped: unsupported or missing contract type")
        return run

    # Step 2: Normalise inputs (FR-08 to FR-10)
    fields, meta = normalise_inputs(inputs, configs["playbook"], now=now)
    _step(f"Normalised inputs (contract_type={canonical_type})")

    # Optional LLM purpose rewrite (guarded by FR-10 fact check inside rewrite_purpose)
    if llm is not None and llm.available and inputs.purpose:
        calls_before = llm.calls_made
        p_val, p_reworded, p_ok, p_missing, p_err = rewrite_purpose(inputs.purpose, llm)
        p_calls = llm.calls_made - calls_before
        if p_err:
            run.errors.append(p_err)
            run.model_available = False
        if p_val is not None:
            fields["purpose"] = fields["purpose"].model_copy(
                update={
                    "value": p_val,
                    "source": "model" if p_reworded else fields["purpose"].source,
                    "reworded": p_reworded,
                    "note": (
                        "Reworded by model to follow 'wish to explore' (fact check passed)"
                        if p_reworded and p_ok
                        else fields["purpose"].note
                    ),
                }
            )
            meta["purpose_fact_check_ok"] = p_ok
            meta["purpose_missing_tokens"] = p_missing
        outcome = "reworded and passed FR-10 fact check" if (p_reworded and p_ok) else ("kept original (fact check failed)" if not p_ok else "no change needed")
        _step(f"Purpose Rewriter (model, {p_calls} call{'s' if p_calls != 1 else ''}): {outcome}")
    elif inputs.purpose:
        _step("Purpose normalised deterministically (0 calls)")

    run.fields = fields

    # Step 3: Applicability (FR-04 to FR-06, R-NA-1)
    _, _, na_findings = evaluate_applicability(inputs, configs["contract_types"])
    _step("Checked field applicability")

    # Step 4: Validate against playbook rules
    val_findings, det_proposal = validate_inputs(
        inputs,
        fields,
        meta,
        configs["playbook"],
        configs["clause_library"],
    )

    # Step 5: Special clause agent + independent reviewer agent (FR-14 to FR-17)
    proposal = det_proposal
    if inputs.special_clause and llm is not None and llm.available:
        calls_before_sc = llm.calls_made
        sc_finding, sc_proposal, sc_err = evaluate_special_clause(
            inputs.special_clause,
            configs["clause_library"],
            llm,
        )
        sc_calls = llm.calls_made - calls_before_sc
        if sc_err:
            run.errors.append(sc_err)
            run.model_available = False
        if sc_finding is not None and sc_proposal is not None:
            # Replace deterministic special_clause finding with agent result
            val_findings = [f for f in val_findings if f.field != "special_clause"]
            if sc_calls == 0:
                _step(
                    f"Clause Agent matched library/rule ({sc_proposal.clause_type}, 0 calls)"
                )
            else:
                _step(
                    f"Clause Agent classified/drafted ({sc_proposal.clause_type}, {sc_calls} call{'s' if sc_calls != 1 else ''})"
                )

            calls_before_rev = llm.calls_made
            sc_finding, sc_proposal, rev_err = verify_proposal(
                sc_finding,
                sc_proposal,
                configs["clause_library"],
                llm,
            )
            rev_calls = llm.calls_made - calls_before_rev
            if rev_err:
                run.errors.append(rev_err)
                run.model_available = False
            val_findings.append(sc_finding)
            proposal = sc_proposal
            if sc_proposal.verification == "model":
                _step(
                    f"Reviewer Agent verified safeguards ({rev_calls} call{'s' if rev_calls != 1 else ''})"
                )
            else:
                _step(
                    f"Reviewer Agent did not run ({rev_calls} calls): {sc_proposal.verification_label}"
                )
        else:
            _step("Validated against playbook rules and clause library (0 calls)")
    else:
        _step("Validated against playbook rules and clause library (offline mode, 0 calls)")

    run.findings.extend(val_findings)
    run.findings.extend(na_findings)
    run.proposal = proposal
    run.llm_calls = llm.calls_made if llm is not None else 0

    # Stop before assembly if anything is BLOCKED
    if run.blocked_findings():
        run.blocked = True
        _step("Stopped: one or more BLOCKED findings")
        return run

    # Step 6: Sync special_clause resolved value/source + assemble template (FR-18, FR-19)
    run.fields = _sync_special_clause_field(
        run.fields, run.findings, run.proposal, decisions
    )
    doc = assemble_document(
        fields=run.fields,
        findings=run.findings,
        template_cfg=configs["nda_template"],
        decisions=decisions,
    )
    run.document = doc
    _step("Assembled Mutual NDA template")

    # Step 7: Consistency checks (FR-20)
    checks = run_consistency_checks(
        document=doc,
        findings=run.findings,
        template_cfg=configs["nda_template"],
        decisions=decisions,
    )
    run.checks = checks
    _step(
        "Ran consistency checks: "
        + ("all passed" if run.all_checks_passed() else "FAILED")
    )

    return run
