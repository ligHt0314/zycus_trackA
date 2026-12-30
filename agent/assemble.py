"""Deterministic template assembler (FR-18, FR-19, FR-23).

Code, not a model, fills the template. Locked template text is hashed so
consistency checks can verify no boilerplate was altered.
"""

from __future__ import annotations

import hashlib
import re
from typing import Any

from agent.models import Decision, DocumentModel, DocumentSection, FieldValue, Finding

_SLOT_RE = re.compile(r"\{[a-zA-Z0-9_]+\}")


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _locked_segments(template_str: str) -> list[str]:
    """Extract literal non-slot segments from a template string."""
    parts = _SLOT_RE.split(template_str)
    return [p for p in parts if p.strip()]


def _resolve_special_clause_insertion(
    findings: list[Finding],
    decisions: dict[str, Decision],
) -> tuple[str, list[str]]:
    """Return (text_to_append_in_section_4, pending_highlights)."""
    sc_findings = [f for f in findings if f.field == "special_clause"]
    if not sc_findings:
        return "", []

    f = sc_findings[0]
    decision = decisions.get(f.id)

    if decision is not None:
        if decision.action == "remove":
            return "", []
        if decision.action == "accept" and f.proposed_text:
            return f" {f.proposed_text.strip()}", []
        if decision.action == "edit" and decision.text and decision.text.strip():
            return f" {decision.text.strip()}", []
        if decision.action == "keep_requested" and f.broad_text and decision.note.strip():
            # FIXES.md item 4: insert drafted broad library wording, NEVER raw business-note prose
            return f" {f.broad_text.strip()}", []
        return "", []

    # No decision yet: never auto-insert high-risk or non-contract text (R-SC-2, R-SC-4)
    if f.rule_id in ("R-SC-2", "R-SC-4"):
        return "", [f"Pending decision: {f.rule_id} ({f.field}) — nothing inserted."]

    # Pending known clause or unknown clause: show placeholder-free note in highlights only
    return "", [f"Pending decision: {f.id} ({f.field}) — awaiting reviewer decision."]


def assemble_document(
    fields: dict[str, FieldValue],
    findings: list[Finding],
    template_cfg: dict[str, Any],
    decisions: dict[str, Decision] | None = None,
) -> DocumentModel:
    """Assemble the complete Mutual NDA deterministically."""
    decisions = decisions or {}

    eff_date = fields["effective_date"].value or ""
    d_party = fields["disclosing_party"].value or ""
    r_party = fields["receiving_party"].value or ""
    purpose = fields["purpose"].value or ""
    term = fields["term"].value or ""
    survival = fields["survival_period"].value or ""
    gov_law = fields["governing_law"].value or ""
    gov_law_clause = (
        f"the {gov_law}"
        if gov_law.startswith(("State of ", "Province of ", "Republic of "))
        else gov_law
    )

    # Optional template fixes only apply when explicitly accepted by reviewer
    t1_decision = decisions.get("F-TMPL-T1")
    include_t1 = t1_decision is not None and t1_decision.action == "accept"

    t2_decision = decisions.get("F-TMPL-T2")
    accept_t2 = t2_decision is not None and t2_decision.action == "accept"

    sc_text, sc_highlights = _resolve_special_clause_insertion(findings, decisions)

    # Preamble
    preamble_tpl = template_cfg["preamble"]
    preamble = preamble_tpl.format(
        effective_date=eff_date,
        disclosing_party=d_party,
        receiving_party=r_party,
    )
    if include_t1:
        preamble = f"{preamble} {template_cfg['mutual_roles_clause'].strip()}"

    locked_hashes: dict[str, str] = {}
    preamble_locked = _locked_segments(preamble_tpl)
    for idx, seg in enumerate(preamble_locked):
        locked_hashes[f"preamble:{idx}"] = _sha256(seg)

    # Sections
    sections: list[DocumentSection] = []
    for sec in template_cfg["sections"]:
        num = int(sec["number"])
        heading = sec["heading"]
        body_tpl = sec["body"]
        locked_segs = _locked_segments(body_tpl)

        survival_trigger = (
            sec.get("accepted_t2_survival_trigger", "expiry or termination")
            if accept_t2
            else sec.get("default_survival_trigger", "termination")
        )

        # Build formatted body with only known slots
        text = body_tpl.format(
            purpose=purpose,
            term=term,
            survival_trigger=survival_trigger,
            survival_period=survival,
            governing_law=gov_law_clause,
            special_clause_slot=sc_text,
        )

        pending_highlights: list[str] = []
        if num == 4:
            pending_highlights.extend(sc_highlights)

        for idx, seg in enumerate(locked_segs):
            locked_hashes[f"section_{num}:{idx}"] = _sha256(seg)

        sections.append(
            DocumentSection(
                number=num,
                heading=heading,
                text=text,
                locked_segments=locked_segs,
                pending_highlights=pending_highlights,
            )
        )

    open_reviews = [
        f for f in findings if f.status == "REVIEW" and f.id not in decisions
    ]
    pending_review = len(open_reviews) > 0
    watermark = "DRAFT: PENDING REVIEW" if pending_review else None

    title = template_cfg["title"]
    lines = []
    if watermark:
        lines.append(watermark)
        lines.append("")
    lines.append(title)
    lines.append("")
    lines.append(preamble)
    lines.append("")
    for s in sections:
        lines.append(f"{s.number}. {s.heading} {s.text}")
        lines.append("")
    full_text = "\n".join(lines).strip()

    slot_values = {
        "effective_date": eff_date,
        "disclosing_party": d_party,
        "receiving_party": r_party,
        "purpose": purpose,
        "term": term,
        "survival_period": survival,
        "governing_law": gov_law,
    }

    return DocumentModel(
        title=title,
        preamble=preamble,
        sections=sections,
        signature_parties=[d_party, r_party],
        pending_review=pending_review,
        watermark=watermark,
        full_text=full_text,
        slot_values=slot_values,
        locked_hashes=locked_hashes,
    )
