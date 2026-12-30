"""Deterministic playbook validator and offline clause classifier (Rules.md A3 & A4)."""

from __future__ import annotations

import re
from datetime import date
from typing import Any

from agent.confidence import decide_status
from agent.models import BusinessInputs, ClauseProposal, FieldValue, Finding


def _norm_party(name: str) -> str:
    return re.sub(r"[\s,\.]+", " ", name.strip().lower()).strip()


def _has_legal_suffix(name: str, suffixes: list[str]) -> bool:
    cleaned = name.strip().lower().rstrip(" ,")
    cleaned_nodot = cleaned.replace(".", "")
    for suffix in suffixes:
        s = suffix.lower().strip()
        s_nodot = s.replace(".", "")
        if re.search(rf"(?:^|[\s,]){re.escape(s)}$", cleaned) or re.search(
            rf"(?:^|[\s,]){re.escape(s_nodot)}$", cleaned_nodot
        ):
            return True
    return False


def verify_safeguards_deterministic(
    text: str | None,
    safeguard_spec: dict[str, dict[str, Any]],
) -> dict[str, bool]:
    """Check required safeguards deterministically using configured phrase markers."""
    if not text:
        return {key: False for key in safeguard_spec}
    lowered = text.lower()
    results: dict[str, bool] = {}
    for key, spec in safeguard_spec.items():
        patterns = spec.get("patterns", [])
        results[key] = all(p.lower() in lowered for p in patterns)
    return results


def classify_special_clause_deterministic(
    raw_clause: str | None,
    clause_library: dict[str, Any],
) -> tuple[Finding | None, ClauseProposal | None]:
    """Classify and check a special clause without calling an LLM (FR-14, FR-15, FR-26)."""
    if raw_clause is None or not raw_clause.strip():
        return None, None

    requested = raw_clause.strip()
    lowered = requested.lower()

    # 1. R-SC-4: Non-contract request / prompt injection check FIRST
    for pat in clause_library.get("prompt_injection_patterns", []):
        if pat.lower() in lowered:
            status, _ = decide_status(
                rule_violated_or_conflict=True,
                escalate_reason="Request looks like an instruction or non-contract text, not a clause.",
            )
            finding = Finding(
                id="F-SC-INJECTION",
                field="special_clause",
                rule_id="R-SC-4",
                status=status,
                severity="high",
                section="Section 4",
                reason="This input does not look like a contract clause request (possible rule override instruction). Nothing was inserted.",
                suggestion="Remove this text or replace it with a valid contract clause request.",
                requested_text=requested,
                proposed_text=None,
                options=["Remove"],
            )
            proposal = ClauseProposal(
                clause_type="non_contract_request",
                requested_text=requested,
                proposed_text=None,
                safeguards={},
                origin="none",
                verified=False,
                verification="none",
                verification_note="Not verified",
            )
            return finding, proposal

    # 2. R-SC-2: Conflict / removes or shortens confidentiality
    for pat in clause_library.get("conflict_patterns", []):
        if pat.lower() in lowered:
            status, _ = decide_status(
                rule_violated_or_conflict=True,
                escalate_reason="Conflicts with confidentiality or survival obligations.",
            )
            finding = Finding(
                id="F-SC-CONFLICT",
                field="special_clause",
                rule_id="R-SC-2",
                status=status,
                severity="high",
                section="Section 3 / Section 4",
                reason="This request removes, shortens, or contradicts confidentiality/survival obligations. No wording was auto-inserted.",
                suggestion="Reject this request or escalate to legal counsel before inserting any text.",
                requested_text=requested,
                proposed_text=None,
                options=["Remove", "Keep as requested"],
            )
            proposal = ClauseProposal(
                clause_type="conflicting_clause",
                requested_text=requested,
                proposed_text=None,
                safeguards={},
                origin="none",
                verified=False,
                verification="none",
                verification_note="Not verified",
            )
            return finding, proposal

    # 3. R-SC-1: Known clause library match (e.g. affiliate disclosure)
    broad_clauses = clause_library.get("broad_clauses", {})
    for clause_key, spec in clause_library.get("clauses", {}).items():
        keywords = spec.get("keywords", [])
        if any(kw.lower() in lowered for kw in keywords):
            proposed = spec["proposed_text"].strip()
            broad_key = spec.get("broad_entry")
            broad_text = (
                broad_clauses.get(broad_key, {}).get("text", "").strip() or None
                if broad_key
                else None
            )
            safeguards = verify_safeguards_deterministic(proposed, spec.get("safeguards", {}))
            status, _ = decide_status(
                rule_violated_or_conflict=True,
                escalate_reason=spec.get("reason"),
            )
            finding = Finding(
                id=f"F-SC-{clause_key.upper()}",
                field="special_clause",
                rule_id=spec.get("rule_id", "R-SC-1"),
                status=status,
                severity=spec.get("severity", "medium"),
                section=spec.get("section", "Section 4"),
                reason=spec.get("reason", "Modifies standard confidentiality obligations."),
                suggestion="Review the pre-approved narrowed wording and safeguard checks before accepting.",
                requested_text=requested,
                proposed_text=proposed,
                broad_text=broad_text,
                safeguards=safeguards,
                options=["Accept proposed", "Edit", "Keep as requested", "Remove"]
                if broad_text
                else ["Accept proposed", "Edit", "Remove"],
            )
            proposal = ClauseProposal(
                clause_type=clause_key,
                requested_text=requested,
                proposed_text=proposed,
                broad_text=broad_text,
                safeguards=safeguards,
                origin="library",
                verified=False,
                verification="static",
                verification_note="Pre-approved library wording. Reviewer Agent did not run.",
            )
            return finding, proposal

    # 4. R-SC-3: Unknown clause type (Phase 1 offline fallback flags for review)
    status, _ = decide_status(
        rule_violated_or_conflict=True,
        escalate_reason="Unknown special clause type; requires human review.",
    )
    finding = Finding(
        id="F-SC-UNKNOWN",
        field="special_clause",
        rule_id="R-SC-3",
        status=status,
        severity="medium",
        section="Section 4",
        reason="Unknown special clause type not found in the pre-approved clause library. Requires human drafting or review.",
        suggestion="Draft wording manually, enable the LLM drafter in Phase 3, or remove this request.",
        requested_text=requested,
        proposed_text=None,
        options=["Edit", "Keep as requested", "Remove"],
    )
    proposal = ClauseProposal(
        clause_type="unknown",
        requested_text=requested,
        proposed_text=None,
        safeguards={},
        origin="none",
        verified=False,
        verification="none",
        verification_note="Not verified",
    )
    return finding, proposal


def validate_inputs(
    inputs: BusinessInputs,
    fields: dict[str, FieldValue],
    meta: dict[str, Any],
    playbook: dict[str, Any],
    clause_library: dict[str, Any],
) -> tuple[list[Finding], ClauseProposal | None]:
    """Run every playbook rule in Rules.md A3 and return findings + optional clause proposal."""
    findings: list[Finding] = []
    suffixes = playbook.get("party_legal_suffixes", [])

    # --- Parties: R-PARTY-1 & R-PARTY-2 ---
    d_party = inputs.disclosing_party
    r_party = inputs.receiving_party
    if not d_party or not r_party:
        status, reason = decide_status(required_missing_or_unreadable=True)
        missing_which = "Disclosing party" if not d_party else "Receiving party"
        findings.append(
            Finding(
                id="F-PARTY-MISSING",
                field="disclosing_party" if not d_party else "receiving_party",
                rule_id="R-PARTY-1",
                status=status,
                severity="high",
                reason=f"{missing_which} is required before drafting.",
                suggestion="Enter the full legal entity name for both parties.",
            )
        )
    elif _norm_party(d_party) == _norm_party(r_party):
        status, _ = decide_status(required_missing_or_unreadable=True)
        findings.append(
            Finding(
                id="F-PARTY-SAME",
                field="receiving_party",
                rule_id="R-PARTY-1",
                status=status,
                severity="high",
                reason=f"Both parties are identical ('{d_party}'). An NDA requires two distinct entities.",
                suggestion="Enter a different legal entity for the receiving party.",
            )
        )
    else:
        for fname, label, val in (
            ("disclosing_party", "Disclosing party", d_party),
            ("receiving_party", "Receiving party", r_party),
        ):
            if not _has_legal_suffix(val, suffixes):
                status, _ = decide_status(rule_violated_or_conflict=True)
                findings.append(
                    Finding(
                        id=f"F-PARTY-SUFFIX-{fname.upper()}",
                        field=fname,
                        rule_id="R-PARTY-2",
                        status=status,
                        severity="medium",
                        reason=f"{label} '{val}' has no recognised legal suffix (e.g. Inc., Ltd., LLC, Pvt. Ltd.).",
                        suggestion="Confirm the full registered legal name of the entity.",
                    )
                )
            else:
                status, reason = decide_status()
                findings.append(
                    Finding(
                        id=f"F-AUTO-{fname.upper()}",
                        field=fname,
                        rule_id="R-PARTY-OK",
                        status=status,
                        severity="low",
                        reason=reason,
                    )
                )

    # --- Effective date: R-DATE-1, R-DATE-2, R-DATE-3 ---
    date_err = meta.get("date_error")
    parsed_date: date | None = meta.get("parsed_date")
    today: date = meta["today_date"]
    tz_name: str = meta.get("timezone", "Asia/Kolkata")
    max_past = int(playbook.get("date", {}).get("max_days_past", 30))
    max_future = int(playbook.get("date", {}).get("max_days_future", 90))

    if date_err == "missing":
        status, _ = decide_status(required_missing_or_unreadable=True)
        findings.append(
            Finding(
                id="F-DATE-MISSING",
                field="effective_date",
                rule_id="R-DATE-3",
                status=status,
                severity="high",
                reason="Effective date is missing.",
                suggestion="Enter a date (e.g. '30 December 2026') or 'today'.",
            )
        )
    elif date_err == "ambiguous":
        status, _ = decide_status(required_missing_or_unreadable=True)
        findings.append(
            Finding(
                id="F-DATE-AMBIGUOUS",
                field="effective_date",
                rule_id="R-DATE-3",
                status=status,
                severity="high",
                reason=f"Effective date '{inputs.effective_date}' is ambiguous (day and month could be swapped). Please specify unambiguously.",
                suggestion="Use 'DD Month YYYY' (e.g. '3 April 2027') or 'YYYY-MM-DD'.",
            )
        )
    elif date_err == "unreadable" or parsed_date is None:
        status, _ = decide_status(required_missing_or_unreadable=True)
        findings.append(
            Finding(
                id="F-DATE-UNREADABLE",
                field="effective_date",
                rule_id="R-DATE-3",
                status=status,
                severity="high",
                reason=f"Could not read effective date '{inputs.effective_date}'.",
                suggestion="Use 'DD Month YYYY' (e.g. '30 December 2026'), 'YYYY-MM-DD', or 'today'.",
            )
        )
    else:
        delta = (parsed_date - today).days
        if delta < -max_past or delta > max_future:
            status, _ = decide_status(rule_violated_or_conflict=True)
            direction = f"{abs(delta)} days in the past" if delta < 0 else f"{delta} days in the future"
            findings.append(
                Finding(
                    id="F-DATE-RANGE",
                    field="effective_date",
                    rule_id="R-DATE-2",
                    status=status,
                    severity="medium",
                    reason=f"Effective date {fields['effective_date'].value} is {direction} (outside -{max_past}/+{max_future} day window).",
                    suggestion="Confirm this effective date is intentional.",
                )
            )
        elif meta.get("date_is_today"):
            status, _ = decide_status()
            findings.append(
                Finding(
                    id="F-AUTO-DATE",
                    field="effective_date",
                    rule_id="R-DATE-1",
                    status=status,
                    severity="low",
                    reason=f"Resolved 'today' to {fields['effective_date'].value} ({tz_name}).",
                )
            )
        else:
            status, reason = decide_status()
            findings.append(
                Finding(
                    id="F-AUTO-DATE",
                    field="effective_date",
                    rule_id="R-DATE-OK",
                    status=status,
                    severity="low",
                    reason=reason,
                )
            )

    # --- Term: R-TERM-1, R-TERM-2, R-TERM-3 ---
    term_flag = meta.get("term_flag")
    term_years = meta.get("term_years")
    t_min = float(playbook.get("term", {}).get("auto_min_years", 1.0))
    t_max = float(playbook.get("term", {}).get("auto_max_years", 3.0))

    if term_flag == "perpetual":
        status, _ = decide_status(rule_violated_or_conflict=True)
        findings.append(
            Finding(
                id="F-TERM-PERPETUAL",
                field="term",
                rule_id="R-TERM-3",
                status=status,
                severity="high",
                reason="A perpetual or indefinite NDA term requires legal approval.",
                suggestion="Propose a fixed term of 1 to 3 years.",
            )
        )
    elif term_flag in ("missing", "unreadable", "non_positive") or term_years is None:
        status, _ = decide_status(required_missing_or_unreadable=True)
        if term_flag == "non_positive":
            msg = f"Term '{inputs.term}' must be greater than zero."
        elif term_flag == "missing":
            msg = "Term is missing."
        else:
            msg = f"Could not read term '{inputs.term}'."
        findings.append(
            Finding(
                id="F-TERM-BLOCKED",
                field="term",
                rule_id="R-TERM-BLOCK",
                status=status,
                severity="high",
                reason=msg,
                suggestion="Enter a positive duration such as '2 years from effective date'.",
            )
        )
    elif term_years < t_min or term_years > t_max:
        status, _ = decide_status(rule_violated_or_conflict=True)
        unit = "year" if abs(term_years - 1.0) < 1e-6 else "years"
        findings.append(
            Finding(
                id="F-TERM-RANGE",
                field="term",
                rule_id="R-TERM-2",
                status=status,
                severity="medium",
                reason=f"Term ({term_years:g} {unit}) is outside the standard {t_min:g}–{t_max:g} year playbook range.",
                suggestion="Confirm the extended/shortened term with legal, or adjust to 1–3 years.",
            )
        )
    else:
        status, reason = decide_status()
        findings.append(
            Finding(
                id="F-AUTO-TERM",
                field="term",
                rule_id="R-TERM-1",
                status=status,
                severity="low",
                reason=f"Term fits the standard {t_min:g}–{t_max:g} year range ({fields['term'].value}).",
            )
        )

    # --- Survival period: R-SURV-1, R-SURV-2 ---
    surv_flag = meta.get("survival_flag")
    surv_years = meta.get("survival_years")
    s_min = float(playbook.get("survival", {}).get("auto_min_years", 2.0))
    s_max = float(playbook.get("survival", {}).get("auto_max_years", 5.0))

    if surv_flag == "perpetual":
        status, _ = decide_status(rule_violated_or_conflict=True)
        findings.append(
            Finding(
                id="F-SURV-PERPETUAL",
                field="survival_period",
                rule_id="R-SURV-2",
                status=status,
                severity="medium",
                reason="Perpetual confidentiality survival is outside the standard 2–5 year range.",
                suggestion="Confirm whether perpetual survival is required (e.g. trade secrets) or set 2–5 years.",
            )
        )
    elif surv_flag in ("missing", "unreadable", "non_positive") or surv_years is None:
        status, _ = decide_status(required_missing_or_unreadable=True)
        if surv_flag == "non_positive":
            msg = f"Survival period '{inputs.survival_period}' must be greater than zero."
        elif surv_flag == "missing":
            msg = "Survival period is missing."
        else:
            msg = f"Could not read survival period '{inputs.survival_period}'."
        findings.append(
            Finding(
                id="F-SURV-BLOCKED",
                field="survival_period",
                rule_id="R-SURV-BLOCK",
                status=status,
                severity="high",
                reason=msg,
                suggestion="Enter a positive duration such as '3 years after termination'.",
            )
        )
    elif surv_years < s_min or surv_years > s_max:
        status, _ = decide_status(rule_violated_or_conflict=True)
        unit = "year" if abs(surv_years - 1.0) < 1e-6 else "years"
        findings.append(
            Finding(
                id="F-SURV-RANGE",
                field="survival_period",
                rule_id="R-SURV-2",
                status=status,
                severity="medium",
                reason=f"Survival period ({surv_years:g} {unit}) is outside the standard {s_min:g}–{s_max:g} year range.",
                suggestion="Confirm with legal or adjust to 2–5 years.",
            )
        )
    else:
        status, _ = decide_status()
        findings.append(
            Finding(
                id="F-AUTO-SURVIVAL",
                field="survival_period",
                rule_id="R-SURV-1",
                status=status,
                severity="low",
                reason=f"Survival period fits the standard {s_min:g}–{s_max:g} year range ({fields['survival_period'].value}).",
            )
        )

    # --- Governing law: R-LAW-1, R-LAW-2, R-LAW-3 ---
    law_cls = meta.get("governing_law_class")
    if law_cls == "missing":
        status, _ = decide_status(required_missing_or_unreadable=True)
        findings.append(
            Finding(
                id="F-LAW-MISSING",
                field="governing_law",
                rule_id="R-LAW-3",
                status=status,
                severity="high",
                reason="Governing law is missing.",
                suggestion="Specify a state or jurisdiction (e.g. 'State of Delaware, USA').",
            )
        )
    elif law_cls == "broad":
        status, _ = decide_status(required_missing_or_unreadable=True)
        findings.append(
            Finding(
                id="F-LAW-BROAD",
                field="governing_law",
                rule_id="R-LAW-3",
                status=status,
                severity="high",
                reason=f"Governing law '{inputs.governing_law}' doesn't name a specific state or jurisdiction. Which one?",
                suggestion="Name a specific state or country (e.g. 'State of Delaware, USA' or 'State of New York, USA').",
            )
        )
    elif law_cls == "unknown":
        status, _ = decide_status(required_missing_or_unreadable=True)
        findings.append(
            Finding(
                id="F-LAW-UNKNOWN",
                field="governing_law",
                rule_id="R-LAW-3",
                status=status,
                severity="high",
                reason=f"Governing law '{inputs.governing_law}' is not recognised.",
                suggestion="Check spelling or enter a recognised jurisdiction (e.g. Delaware, New York, England and Wales, India, Singapore).",
            )
        )
    elif law_cls == "review":
        status, _ = decide_status(rule_violated_or_conflict=True)
        findings.append(
            Finding(
                id="F-LAW-REVIEW",
                field="governing_law",
                rule_id="R-LAW-2",
                status=status,
                severity="medium",
                reason=f"Governing law '{fields['governing_law'].value}' is recognised but outside the pre-approved list (Delaware, New York, England and Wales, India).",
                suggestion="Confirm with legal before using this jurisdiction.",
            )
        )
    else:
        status, _ = decide_status()
        findings.append(
            Finding(
                id="F-AUTO-LAW",
                field="governing_law",
                rule_id="R-LAW-1",
                status=status,
                severity="low",
                reason=f"Governing law '{fields['governing_law'].value}' is pre-approved.",
            )
        )

    # --- Purpose: R-PURP-1 ---
    purpose_raw = inputs.purpose
    min_words = int(playbook.get("purpose", {}).get("min_words", 4))
    if not purpose_raw:
        status, _ = decide_status(required_missing_or_unreadable=True)
        findings.append(
            Finding(
                id="F-PURP-MISSING",
                field="purpose",
                rule_id="R-PURP-1",
                status=status,
                severity="high",
                reason="Purpose is missing.",
                suggestion="Briefly describe why the parties are sharing Confidential Information.",
            )
        )
    else:
        purpose_val = fields["purpose"].value or purpose_raw
        word_count = len(purpose_val.split())
        if word_count < min_words:
            status, _ = decide_status(rule_violated_or_conflict=True)
            findings.append(
                Finding(
                    id="F-PURP-SHORT",
                    field="purpose",
                    rule_id="R-PURP-1",
                    status=status,
                    severity="medium",
                    reason=f"Purpose is very short ({word_count} words; minimum recommended is {min_words}).",
                    suggestion="Provide a more specific business purpose so confidentiality scope is clear.",
                )
            )
        elif not meta.get("purpose_fact_check_ok", True):
            status, _ = decide_status(
                model_rewording_only=True,
                fact_check_passed=False,
                escalate_reason=f"Rewording dropped key terms ({', '.join(meta.get('purpose_missing_tokens', []))}); original kept.",
            )
            findings.append(
                Finding(
                    id="F-PURP-FACTCHECK",
                    field="purpose",
                    rule_id="R-PURP-FACT",
                    status=status,
                    severity="medium",
                    reason=f"Rewording dropped key terms ({', '.join(meta.get('purpose_missing_tokens', []))}); original text kept.",
                )
            )
        else:
            fv = fields["purpose"]
            status, reason = decide_status(
                model_rewording_only=fv.reworded,
                fact_check_passed=True,
            )
            if fv.reworded:
                raw_p = (purpose_raw or "").strip().rstrip(".")
                val_p = fv.value or raw_p
                # FIXES.md item 8: honest, specific rewording message showing original & result
                if raw_p.lower().startswith("evaluating "):
                    reason = (
                        f"Removed 'Evaluating' to fit after 'wish to explore'; please glance to confirm "
                        f"meaning is unchanged. Original: \"{raw_p}\" → Draft: \"{val_p}\"."
                    )
                else:
                    reason = (
                        f"Reworded to fit after 'wish to explore'; please confirm meaning is unchanged. "
                        f"Original: \"{raw_p}\" → Draft: \"{val_p}\"."
                    )
            findings.append(
                Finding(
                    id="F-AUTO-PURPOSE",
                    field="purpose",
                    rule_id="R-PURP-OK",
                    status=status,
                    severity="low",
                    reason=reason,
                )
            )

    # --- Special clause ---
    sc_finding, proposal = classify_special_clause_deterministic(
        inputs.special_clause,
        clause_library,
    )
    if sc_finding is not None:
        findings.append(sc_finding)

    # --- Template-level observations (T1 REVIEW, T2-T4 ADVISORY) ---
    for obs in playbook.get("template_observations", []):
        findings.append(
            Finding(
                id=f"F-TMPL-{obs['id']}",
                field=obs["field"],
                rule_id=obs["rule_id"],
                status=obs["status"],
                severity=obs.get("severity", "low"),
                section=obs.get("section"),
                reason=obs["reason"],
                suggestion=obs.get("suggestion"),
                options=list(obs.get("options", [])),
            )
        )

    return findings, proposal
