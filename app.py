"""NDA Authoring Agent — Streamlit localhost UI (Inputs -> Review -> Draft)."""

from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any

import streamlit as st

from agent.config_loader import load_all_configs
from agent.export import build_docx_filename, export_docx, export_review_report_md
from agent.intake import parse_pasted_request
from agent.llm import LLMClient
from agent.models import (
    MAX_PASTED_REQUEST_CHARS,
    BusinessInputs,
    Decision,
    Finding,
    Run,
    validate_override_reason,
)
from agent.normalise import get_tz, parse_effective_date
from agent.orchestrator import reapply_decisions, run_pipeline, update_field_value
from agent.reviewer import UNKNOWN_SAFEGUARD_LABELS
from agent.validate import verify_safeguards_deterministic

ROOT = Path(__file__).resolve().parent
SAMPLE_FILE = ROOT / "samples" / "zycus_sample.json"

STATUS_BADGE = {
    "AUTO": "✅ AUTO-FILLED",
    "REVIEW": "⚠️ NEEDS DECISION",
    "BLOCKED": "🛑 BLOCKED",
    "NA": "⊘ NOT APPLICABLE",
    "ADVISORY": "ℹ️ TEMPLATE NOTE",
}

FIELD_KEYS = [
    "contract_type",
    "disclosing_party",
    "receiving_party",
    "effective_date",
    "term",
    "governing_law",
    "survival_period",
    "purpose",
    "special_clause",
    "payment_terms",
    "contract_value",
    "indemnification_cap",
    "liability_cap",
]


def _plain_card_title(f: Finding) -> str:
    """Plain-language card titles instead of internal field/rule IDs (FIXES.md #17)."""
    if f.id == "F-TMPL-T1":
        return "Who is bound?"
    if f.id == "F-TMPL-T2":
        return "When does confidentiality end?"
    if f.id == "F-SC-AFFILIATE_DISCLOSURE":
        return "Sharing with affiliates"
    if f.rule_id == "R-SC-2":
        return "Request conflicts with confidentiality"
    if f.rule_id == "R-SC-4":
        return "Unrecognised non-contract request"
    if f.rule_id == "R-SC-3":
        return "Custom clause request"
    labels = {
        "disclosing_party": "Our entity name",
        "receiving_party": "Counterparty name",
        "effective_date": "Effective date",
        "term": "Agreement length",
        "survival_period": "How long confidentiality lasts",
        "governing_law": "Governing law",
        "purpose": "Purpose of disclosure",
    }
    return labels.get(f.field, f.field.replace("_", " ").capitalize())


def _load_sample_dict() -> dict[str, str]:
    data = json.loads(SAMPLE_FILE.read_text(encoding="utf-8"))
    return {k: ("" if data.get(k) is None else str(data.get(k))) for k in FIELD_KEYS}


def _empty_dict() -> dict[str, str]:
    return {k: ("Mutual NDA" if k == "contract_type" else "") for k in FIELD_KEYS}


def _now_iso(tz_name: str = "Asia/Kolkata") -> str:
    return datetime.now(get_tz(tz_name)).isoformat(timespec="seconds")


def _get_llm_client() -> LLMClient:
    """Return a session-scoped LLMClient (reads .env or environment variables)."""
    if "llm_client" not in st.session_state:
        st.session_state.llm_client = LLMClient()
    return st.session_state.llm_client


def _inputs_fingerprint(fd: dict[str, str]) -> str:
    return json.dumps({k: fd.get(k, "") for k in FIELD_KEYS}, sort_keys=True)


def _init_state() -> None:
    if "form_data" not in st.session_state:
        st.session_state.form_data = _load_sample_dict()
    if "step" not in st.session_state:
        st.session_state.step = "Inputs"
    if "decisions" not in st.session_state:
        st.session_state.decisions = {}
    if "run" not in st.session_state:
        st.session_state.run = None
    if "run_fingerprint" not in st.session_state:
        st.session_state.run_fingerprint = None
    if "reviewer_name" not in st.session_state:
        # FIXES.md #22: no default reviewer name
        st.session_state.reviewer_name = ""
    if "pasted_notice" not in st.session_state:
        st.session_state.pasted_notice = None
    if "input_mode" not in st.session_state:
        st.session_state.input_mode = "Form"


def _set_form_values(values: dict[str, str]) -> None:
    st.session_state.form_data = dict(values)
    for key in FIELD_KEYS:
        if key == "contract_type":
            continue
        st.session_state[f"in_{key}"] = values.get(key, "")


def _current_inputs_from_state() -> BusinessInputs:
    fd = st.session_state.form_data
    return BusinessInputs(**{k: fd.get(k) or None for k in FIELD_KEYS})


def _rerun_pipeline(
    decisions: dict[str, Decision] | None = None,
    *,
    use_llm: bool = False,
    show_progress: bool = False,
) -> Run:
    if decisions is not None:
        st.session_state.decisions = decisions

    # Re-applying decisions on an existing Run preserves LLM metadata & trace
    if not use_llm and st.session_state.run is not None and not st.session_state.run.blocked:
        run = reapply_decisions(st.session_state.run, st.session_state.decisions)
        st.session_state.run = run
        return run

    inputs = _current_inputs_from_state()
    llm = _get_llm_client() if use_llm else None

    if show_progress:
        with st.status("Running NDA Authoring Agent…", expanded=True) as status:
            run = run_pipeline(
                inputs,
                decisions=st.session_state.decisions,
                llm=llm,
                on_step=lambda msg: st.write(f"• {msg}"),
            )
            if run.blocked:
                status.update(label="Blocked — fix required items", state="error")
            else:
                status.update(label="Draft assembled & verified", state="complete")
    else:
        run = run_pipeline(inputs, decisions=st.session_state.decisions, llm=llm)

    st.session_state.run = run
    st.session_state.run_fingerprint = _inputs_fingerprint(st.session_state.form_data)
    return run


def _clear_stale_decisions_if_inputs_changed() -> None:
    """Clear previously saved decisions whenever form inputs change."""
    if st.session_state.run_fingerprint is None:
        return
    current_fp = _inputs_fingerprint(st.session_state.form_data)
    if current_fp != st.session_state.run_fingerprint and st.session_state.decisions:
        st.session_state.decisions = {}
        st.session_state.run = None
        st.session_state.run_fingerprint = None


def _highlight_slot_values_html(text: str, values: list[str]) -> str:
    """Escape HTML and underline resolved slot values for draft preview."""
    escaped = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    for val in sorted({v for v in values if v}, key=len, reverse=True):
        val_esc = val.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        escaped = re.sub(
            re.escape(val_esc),
            f"<u style='text-decoration-color:#2563eb;text-underline-offset:2px'>{val_esc}</u>",
            escaped,
            count=1,
        )
    return escaped


def _render_inputs(configs: dict[str, Any]) -> None:
    c_title, c_load, c_clear = st.columns([5, 1.8, 1])
    with c_title:
        st.subheader("Step 1: Business Inputs")
    with c_load:
        if st.button("Load Zycus sample", use_container_width=True):
            _set_form_values(_load_sample_dict())
            st.session_state.decisions = {}
            st.session_state.run = None
            st.session_state.run_fingerprint = None
            st.rerun()
    with c_clear:
        if st.button("Clear", use_container_width=True):
            _set_form_values(_empty_dict())
            st.session_state.decisions = {}
            st.session_state.run = None
            st.session_state.run_fingerprint = None
            st.rerun()

    mode = st.radio(
        "Input mode",
        ["Form", "Paste request"],
        index=0 if st.session_state.input_mode == "Form" else 1,
        horizontal=True,
        label_visibility="collapsed",
    )
    st.session_state.input_mode = mode

    if mode == "Paste request":
        llm = _get_llm_client()
        if not llm.available:
            st.warning(
                "The model is unavailable (no `GEMINI_API_KEY` set). "
                "Switch to **Form** to enter fields directly — drafting still works offline."
            )
        pasted = st.text_area(
            "Paste the business request or email",
            height=160,
            max_chars=MAX_PASTED_REQUEST_CHARS,
            placeholder=(
                "Example: We need a Mutual NDA between Zycus Inc. and Northwind Vendor Solutions Pvt. Ltd. "
                "effective today for 2 years, Delaware law, 3 years survival..."
            ),
        )
        if st.button("Parse into form", type="primary"):
            parsed, err = parse_pasted_request(pasted, llm)
            if parsed is None:
                st.error(err or "Could not parse request. Please fill the form directly.")
            else:
                values = {
                    k: (
                        "Mutual NDA"
                        if k == "contract_type"
                        else ("" if getattr(parsed, k) is None else str(getattr(parsed, k)))
                    )
                    for k in FIELD_KEYS
                }
                _set_form_values(values)
                st.session_state.decisions = {}
                st.session_state.run = None
                st.session_state.run_fingerprint = None
                st.session_state.input_mode = "Form"
                st.session_state.pasted_notice = (
                    "Parsed into form. Please verify absent/blank fields before generating."
                )
                st.rerun()
        return

    if st.session_state.pasted_notice:
        st.success(st.session_state.pasted_notice)
        st.session_state.pasted_notice = None

    fd = st.session_state.form_data
    for key in FIELD_KEYS:
        if key != "contract_type":
            st.session_state.setdefault(f"in_{key}", fd.get(key, ""))

    # FIXES.md #21: locked contract-type dropdown + synced approver/reviewer name (no default)
    col_ct, col_rev = st.columns([1.4, 1])
    with col_ct:
        st.selectbox(
            "Contract type",
            options=["Mutual NDA"],
            index=0,
            disabled=True,
            help="Only Mutual NDAs are supported in this version.",
        )
    with col_rev:
        st.session_state.reviewer_name = st.text_input(
            "Reviewer / approver name (for audit report)",
            value=st.session_state.reviewer_name,
            key="in_reviewer_name",
            placeholder="e.g. Pratik Sharma",
        )
    fd["contract_type"] = "Mutual NDA"

    # FIXES.md #20: Our entity / Counterparty
    c1, c2 = st.columns(2)
    with c1:
        fd["disclosing_party"] = st.text_input("Our entity", key="in_disclosing_party")
    with c2:
        fd["receiving_party"] = st.text_input("Counterparty", key="in_receiving_party")

    c3, c4 = st.columns(2)
    with c3:
        fd["effective_date"] = st.text_input("Effective date", key="in_effective_date")
        tz_name = configs["playbook"].get("timezone", "Asia/Kolkata")
        today_phrases = configs["playbook"].get("date", {}).get("today_phrases")
        _, fmt_date, date_err, is_today = parse_effective_date(
            fd["effective_date"], tz_name=tz_name, today_phrases=today_phrases
        )
        if fmt_date:
            suffix = f" (today in {tz_name})" if is_today else ""
            st.caption(f"→ Resolved date: **{fmt_date}**{suffix}")
        elif date_err == "ambiguous":
            st.caption("→ ⚠️ Ambiguous numeric date. Try `3 April 2027` or `2027-04-03`.")
        elif date_err == "unreadable" and fd["effective_date"]:
            st.caption("→ ⚠️ Could not read date. Try `today` or `30 December 2026`.")
    with c4:
        fd["term"] = st.text_input("Term", key="in_term")

    c5, c6 = st.columns(2)
    with c5:
        fd["survival_period"] = st.text_input("Survival period", key="in_survival_period")
    with c6:
        fd["governing_law"] = st.text_input("Governing law", key="in_governing_law")

    fd["purpose"] = st.text_area("Purpose of disclosure", key="in_purpose", height=80)
    fd["special_clause"] = st.text_area(
        "Special clause requested (optional)",
        key="in_special_clause",
        height=90,
        placeholder="Leave blank if none.",
    )

    with st.expander("Other business fields (payment terms, value, caps)"):
        oc1, oc2 = st.columns(2)
        with oc1:
            fd["payment_terms"] = st.text_input("Payment terms", key="in_payment_terms")
            fd["contract_value"] = st.text_input("Contract value", key="in_contract_value")
        with oc2:
            fd["indemnification_cap"] = st.text_input(
                "Indemnification cap", key="in_indemnification_cap"
            )
            fd["liability_cap"] = st.text_input("Liability cap", key="in_liability_cap")

    # Clear old decisions automatically if any input changed after a previous run
    _clear_stale_decisions_if_inputs_changed()

    if st.button("Generate draft", type="primary"):
        st.session_state.decisions = {}
        try:
            run = _rerun_pipeline(decisions={}, use_llm=True, show_progress=True)
        except ValueError as exc:
            st.error(str(exc))
            return

        if run.blocked:
            st.session_state.step = "Inputs"
        else:
            st.session_state.step = "Review"
            st.rerun()

    run: Run | None = st.session_state.run
    if run and run.blocked:
        lines = ["I can't draft yet. Please fix the blocked item(s) below:"]
        for bf in run.blocked_findings():
            lines.append(
                f"- **{STATUS_BADGE['BLOCKED']}** `{bf.field}` (`{bf.rule_id}`): {bf.reason}"
            )
            if bf.suggestion:
                lines.append(f"  - Suggestion: {bf.suggestion}")
        st.error("\n".join(lines))


def _is_editable_value_finding(f: Finding) -> bool:
    """True for R-TERM, R-SURV, and R-LAW findings that support 'Change the value'."""
    return (
        f.rule_id.startswith(("R-TERM", "R-SURV", "R-LAW"))
        and f.field in ("term", "survival_period", "governing_law")
    )


def _safeguard_label_map(configs: dict[str, Any]) -> dict[str, str]:
    labels: dict[str, str] = dict(UNKNOWN_SAFEGUARD_LABELS)
    for k, spec in (
        configs["clause_library"]
        .get("clauses", {})
        .get("affiliate_disclosure", {})
        .get("safeguards", {})
        .items()
    ):
        labels[k] = spec.get("label", k)
    return labels


def _build_card_choices(f: Finding, configs: dict[str, Any]) -> list[tuple[str, str]]:
    """Return ordered list of (action_code, display_label) for unified decision card."""
    choices: list[tuple[str, str]] = []
    if f.id == "F-TMPL-T1":
        choices.append(("accept", "Add mutual-roles definition sentence"))
        choices.append(("leave_template", "Leave template as is (override)"))
    elif f.id == "F-TMPL-T2":
        choices.append(("accept", "Use “expiry or termination”"))
        choices.append(("leave_template", "Leave template as is (override)"))
    elif _is_editable_value_finding(f):
        choices.append(("change_value", "Change the value"))
        choices.append(("keep_requested", "Approve as an exception"))
    elif f.field == "special_clause":
        if f.proposed_text:
            choices.append(("accept", "Accept proposed wording"))
        if f.rule_id != "R-SC-4":
            choices.append(("edit", "Edit wording"))
            if f.broad_text:
                choices.append(("keep_requested", "Keep broad wording without safeguards (override)"))
        choices.append(("remove", "Remove clause"))
    else:
        choices.append(("keep_requested", "Approve as an exception"))
    return choices


def _render_decision_card(
    f: Finding,
    configs: dict[str, Any],
    tz_name: str,
) -> None:
    """Unified decision card pattern with index=None and plain labels."""
    dec: Decision | None = st.session_state.decisions.get(f.id)
    sg_labels = _safeguard_label_map(configs)
    affiliate_sg_spec = (
        configs["clause_library"]
        .get("clauses", {})
        .get("affiliate_disclosure", {})
        .get("safeguards", {})
    )
    title = _plain_card_title(f)
    loc = f" · {f.section}" if f.section else ""

    with st.container(border=True):
        status_label = "✅ DECIDED" if dec else STATUS_BADGE["REVIEW"]
        st.markdown(f"#### {status_label} — {title}")
        st.caption(f"Rule `{f.rule_id}`{loc}")

        if f.requested_text:
            st.markdown(f"**Requested:** {f.requested_text}")
        st.markdown(f"**Why:** {f.reason}")

        if f.id == "F-TMPL-T1":
            st.info(configs["nda_template"]["mutual_roles_clause"])
        elif f.id == "F-TMPL-T2":
            st.info("Change “shall survive termination” to “shall survive expiry or termination”.")
        elif f.proposed_text:
            st.markdown("**Proposed wording:**")
            st.info(f.proposed_text)

        if f.changes_from_request:
            st.markdown("**Changes from your request:**")
            for diff in f.changes_from_request:
                st.markdown(f"- {diff}")

        if f.placement_note:
            st.warning(f"**Placement note:** {f.placement_note}")

        if f.safeguards:
            checks_line = [
                f"{'✓' if ok else '✗'} {sg_labels.get(skey, skey)}"
                for skey, ok in f.safeguards.items()
            ]
            st.markdown("**Checks:** " + " · ".join(checks_line))

        if f.field == "special_clause":
            run_obj: Run | None = st.session_state.run
            if run_obj and run_obj.proposal:
                st.caption(f"Verification: {run_obj.proposal.verification_label}")

        if dec:
            extra = f" — *{dec.note}*" if dec.note else ""
            st.success(f"Saved: **{dec.action}** by {dec.decided_by}{extra}")
            if dec.action == "edit" and dec.text and f.field == "special_clause" and f.rule_id == "R-SC-1":
                ed_sg = verify_safeguards_deterministic(dec.text, affiliate_sg_spec)
                ed_line = [
                    f"{'✓' if ok else '✗'} {sg_labels.get(k, k)}"
                    for k, ok in ed_sg.items()
                ]
                st.caption("Edited text safeguard re-check: " + " · ".join(ed_line))
            if st.button("Change decision", key=f"chg_{f.id}"):
                st.session_state.decisions.pop(f.id, None)
                _rerun_pipeline()
                st.rerun()
            return

        # Preselect nothing (index=None) so no one approves by clicking through
        choices = _build_card_choices(f, configs)
        labels = [lbl for _, lbl in choices]
        action_by_label = {lbl: code for code, lbl in choices}

        chosen_label = st.radio(
            "Choose action",
            options=labels,
            index=None,
            key=f"radio_{f.id}",
        )
        chosen_action = action_by_label.get(chosen_label) if chosen_label is not None else None

        new_field_value = ""
        if chosen_action == "change_value":
            current_raw = st.session_state.form_data.get(f.field, "")
            new_field_value = st.text_input(
                f"New value for {title.lower()}",
                value=current_raw,
                key=f"newval_{f.id}",
            )

        edited_text = ""
        if chosen_action == "edit":
            edited_text = st.text_area(
                "Edited clause wording",
                value=f.proposed_text or "",
                height=130,
                key=f"edit_txt_{f.id}",
            )
            if f.rule_id == "R-SC-1" and edited_text.strip():
                live_sg = verify_safeguards_deterministic(edited_text, affiliate_sg_spec)
                live_line = [
                    f"{'✓' if ok else '✗'} {sg_labels.get(k, k)}"
                    for k, ok in live_sg.items()
                ]
                st.caption("Safeguard re-check: " + " · ".join(live_line))

        if chosen_action == "keep_requested" and f.broad_text:
            st.warning(
                "Override: inserts pre-drafted broad contract language WITHOUT standard safeguards "
                "(never the raw business note)."
            )
            st.caption(f.broad_text)

        needs_reason = chosen_action in ("leave_template", "keep_requested")
        reason_val = ""
        if chosen_action is not None and chosen_action != "change_value":
            reason_label = (
                "Reason required (min 15 characters)"
                if needs_reason
                else "Note (optional)"
            )
            reason_val = st.text_input(
                reason_label,
                key=f"reason_{f.id}",
                placeholder=(
                    "e.g. Approved by General Counsel on ticket #123"
                    if needs_reason
                    else "Optional note for the audit report"
                ),
            )

        if st.button("Save decision", key=f"save_{f.id}", type="primary"):
            if chosen_action is None:
                st.error("Choose an action before saving this decision.")
                return

            # Handle 'Change the value' (R-TERM, R-SURV, R-LAW): re-validate & preserve other decisions
            if chosen_action == "change_value":
                if not new_field_value.strip():
                    st.error("Enter a new value before saving.")
                    return
                updated_run, err = update_field_value(
                    st.session_state.run,
                    f.field,
                    new_field_value,
                    st.session_state.decisions,
                    old_finding_id=f.id,
                )
                if err or updated_run is None:
                    st.error(err or "Could not validate the new value.")
                    return
                st.session_state.form_data[f.field] = new_field_value.strip()
                st.session_state[f"in_{f.field}"] = new_field_value.strip()
                st.session_state.run = updated_run
                st.session_state.decisions = dict(updated_run.decisions)
                st.session_state.run_fingerprint = _inputs_fingerprint(st.session_state.form_data)
                st.rerun()

            reviewer_val = st.session_state.reviewer_name.strip()
            if not reviewer_val:
                st.error("Enter the reviewer / approver name on Step 1 (Inputs) before saving a decision.")
                return
            if chosen_action == "edit" and not edited_text.strip():
                st.error("Enter wording to save, or choose Remove clause.")
                return
            if needs_reason:
                reason_err = validate_override_reason(reason_val)
                if reason_err:
                    st.error(reason_err)
                    return

            dec_text: str | None = None
            default_note = ""
            if chosen_action == "accept":
                if f.id == "F-TMPL-T1":
                    dec_text = configs["nda_template"]["mutual_roles_clause"]
                    default_note = "Added mutual-roles definition"
                elif f.id == "F-TMPL-T2":
                    dec_text = "expiry or termination"
                    default_note = "Updated survival trigger to expiry or termination"
                else:
                    dec_text = f.proposed_text
                    default_note = "Accepted proposed wording"
            elif chosen_action == "edit":
                dec_text = edited_text.strip()
                default_note = "edited by reviewer"
            elif chosen_action == "keep_requested":
                dec_text = f.broad_text if f.broad_text else None
            elif chosen_action == "remove":
                dec_text = None
                default_note = "Removed from draft"

            st.session_state.decisions[f.id] = Decision(
                finding_id=f.id,
                action=chosen_action,
                text=dec_text,
                note=reason_val.strip() or default_note,
                decided_by=reviewer_val,
                decided_at=_now_iso(tz_name),
            )
            _rerun_pipeline()
            st.rerun()


def _render_review(configs: dict[str, Any]) -> None:
    st.subheader("Step 2: Review Exceptions")
    run: Run | None = st.session_state.run
    if run is None or run.blocked:
        st.info("Generate a valid draft on Step 1 first.")
        return

    tz_name = configs["playbook"].get("timezone", "Asia/Kolkata")
    review_items = [f for f in run.findings if f.status == "REVIEW"]
    open_items = run.open_review_findings()
    auto_items = [f for f in run.findings if f.status == "AUTO"]
    na_items = [f for f in run.findings if f.status == "NA"]
    advisory_items = [f for f in run.findings if f.status == "ADVISORY"]

    # FIXES.md #23: "2 of 2 decisions open"
    override_n = run.override_count()
    override_part = f" · ⚠️ {override_n} override(s)" if override_n else ""
    st.markdown(
        f"**⚠️ {len(open_items)} of {len(review_items)} decisions open** · "
        f"✅ {len(auto_items)} auto-filled · "
        f"⊘ {len(na_items)} not applicable · "
        f"ℹ️ {len(advisory_items)} template notes{override_part}"
    )

    if not run.model_available:
        err_detail = f" ({run.errors[0]})" if run.errors else ""
        st.warning(
            f"The model is unavailable{err_detail}. Standard wording used; please check flagged items."
        )

    if st.session_state.reviewer_name.strip():
        st.caption(f"Reviewer / approver: **{st.session_state.reviewer_name.strip()}**")
    else:
        st.warning("No reviewer / approver name entered on Step 1. Go back to Inputs to add it before saving decisions.")

    if not review_items:
        st.success("No exceptions flagged. All applicable fields passed playbook checks.")
    else:
        for f in review_items:
            _render_decision_card(f, configs, tz_name)

    with st.expander(f"ℹ️ Template notes ({len(advisory_items)})", expanded=False):
        for f in advisory_items:
            st.markdown(f"- **{f.id}** ({f.section or 'Template'}): {f.reason}")
            if f.suggestion:
                st.caption(f"  Suggestion: {f.suggestion}")

    with st.expander(f"✅ Auto-filled ({len(auto_items)})", expanded=False):
        for f in auto_items:
            fv = run.fields.get(f.field)
            val_display = f"**{fv.value}**" if fv and fv.value else "—"
            tag = " *(reworded)*" if fv and fv.reworded else ""
            st.markdown(f"- `{f.field}` → {val_display}{tag} — {f.reason} (`{f.rule_id}`)")

    with st.expander(f"⊘ Not applicable ({len(na_items)})", expanded=False):
        for f in na_items:
            st.markdown(f"- `{f.field}` — {f.reason} (`{f.rule_id}`)")

    with st.expander("Orchestration trace", expanded=False):
        for idx, step_msg in enumerate(run.trace, start=1):
            st.markdown(f"{idx}. {step_msg}")

    c_back, c_next = st.columns([1, 2])
    with c_back:
        if st.button("← Back to Inputs"):
            st.session_state.step = "Inputs"
            st.rerun()
    with c_next:
        # FIXES.md #19: dynamic button label showing open items + watermark consequence
        draft_label = (
            f"View draft ({len(open_items)} open, will be watermarked)"
            if open_items
            else "View draft"
        )
        if st.button(draft_label, type="primary"):
            st.session_state.step = "Draft"
            st.rerun()


def _render_draft(configs: dict[str, Any]) -> None:
    st.subheader("Step 3: Draft & Export")
    run: Run | None = st.session_state.run
    if run is None or run.blocked or run.document is None:
        st.info("Generate a valid draft on Step 1 first.")
        return

    doc = run.document
    open_items = run.open_review_findings()
    checks_ok = run.all_checks_passed()

    if not checks_ok:
        st.error("Consistency check FAILED — DOCX export is disabled until resolved.")
        for c in run.checks:
            if not c.passed:
                st.markdown(f"- ✗ **{c.name}** (`{c.check_id}`): {c.detail}")
    elif open_items:
        st.warning(
            f"Draft, not ready to send: **{len(open_items)} decision(s) open**. "
            "Exported document will be watermarked **DRAFT: PENDING REVIEW**."
        )
    elif run.override_count() > 0:
        n = run.override_count()
        st.warning(
            f"Ready for review — **{n} override{'s' if n != 1 else ''}** recorded "
            "(review the override rationale in the report before signing). This is not legal advice."
        )
    else:
        st.success("Ready for review. All review decisions recorded. This is not legal advice.")

    slot_vals = list(doc.slot_values.values())
    with st.container(border=True):
        if doc.pending_review and doc.watermark:
            st.markdown(
                f"<div style='text-align:center;color:#b42318;font-weight:700;background:#fef08a;padding:6px;margin-bottom:10px'>{doc.watermark}</div>",
                unsafe_allow_html=True,
            )
        st.markdown(
            f"<h3 style='text-align:center;margin-top:0'>{doc.title}</h3>",
            unsafe_allow_html=True,
        )
        st.markdown(_highlight_slot_values_html(doc.preamble, slot_vals), unsafe_allow_html=True)

        for sec in doc.sections:
            html_body = _highlight_slot_values_html(sec.text, slot_vals)
            st.markdown(f"**{sec.number}. {sec.heading}** {html_body}", unsafe_allow_html=True)
            if doc.pending_review and sec.pending_highlights:
                for note in sec.pending_highlights:
                    st.markdown(
                        f"<div style='background:#fef08a;padding:4px 8px;font-size:0.9em;margin:4px 0 8px 18px'>⚠ REVIEW NOTE: {note}</div>",
                        unsafe_allow_html=True,
                    )

        st.markdown("---")
        sc1, sc2 = st.columns(2)
        for col, party in zip((sc1, sc2), doc.signature_parties[:2]):
            with col:
                st.markdown(f"**{party}**")
                st.caption("By: ___________________________")
                st.caption("Name: _________________________")
                st.caption("Title: __________________________")
                st.caption("Date: __________________________")

    with st.expander("Consistency checks (FR-20)", expanded=not checks_ok):
        for c in run.checks:
            st.markdown(f"- {'✓' if c.passed else '✗'} **{c.name}** (`{c.check_id}`): {c.detail}")

    safeguard_labels = _safeguard_label_map(configs)
    report_md = export_review_report_md(run, safeguard_labels=safeguard_labels)

    col_d1, col_d2, col_back = st.columns([2, 2, 1])
    with col_d1:
        if checks_ok:
            docx_bytes = export_docx(doc, findings=run.findings, decisions=run.decisions)
            fname = build_docx_filename(doc)
            st.download_button(
                "Download contract (.docx)",
                data=docx_bytes,
                file_name=fname,
                mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                type="primary",
                use_container_width=True,
            )
        else:
            st.button("Download contract (.docx)", disabled=True, use_container_width=True)
    with col_d2:
        st.download_button(
            "Download review report (.md)",
            data=report_md,
            file_name="nda_review_report.md",
            mime="text/markdown",
            use_container_width=True,
        )
    with col_back:
        if st.button("← Review", use_container_width=True):
            st.session_state.step = "Review"
            st.rerun()


def main() -> None:
    # FIXES.md #16: centered layout for comfortable reading width
    st.set_page_config(page_title="NDA Authoring Agent", page_icon="📄", layout="centered")
    _init_state()
    configs = load_all_configs()

    st.title("NDA Authoring Agent")
    st.caption(
        "Every word in the draft comes from the template, a business input, or approved language. "
        "Anything else is shown to a human before it counts."
    )
    llm_ok, llm_reason = _get_llm_client().availability()
    if llm_ok:
        st.caption(f"🟢 Model: connected ({llm_reason})")
    else:
        st.caption(f"🟡 Model: unavailable ({llm_reason})")

    steps = ["Inputs", "Review", "Draft"]
    current_idx = steps.index(st.session_state.step)
    selected = (
        st.segmented_control(
            "Workflow step",
            options=steps,
            default=steps[current_idx],
            label_visibility="collapsed",
        )
        if hasattr(st, "segmented_control")
        else st.radio(
            "Workflow step",
            options=steps,
            index=current_idx,
            horizontal=True,
            label_visibility="collapsed",
        )
    )
    if selected and selected != st.session_state.step:
        st.session_state.step = selected
        st.rerun()

    st.divider()

    if st.session_state.step == "Inputs":
        _render_inputs(configs)
    elif st.session_state.step == "Review":
        _render_review(configs)
    else:
        _render_draft(configs)


if __name__ == "__main__":
    main()
