"""FR-20 consistency checker executed before preview/export."""

from __future__ import annotations

import hashlib
import re
from typing import Any

from agent.models import CheckResult, Decision, DocumentModel, Finding

_SLOT_RE = re.compile(r"\{[a-zA-Z0-9_]+\}")


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _locked_segments(template_str: str) -> list[str]:
    return [p for p in _SLOT_RE.split(template_str) if p.strip()]


def run_consistency_checks(
    document: DocumentModel,
    findings: list[Finding],
    template_cfg: dict[str, Any],
    decisions: dict[str, Decision] | None = None,
) -> list[CheckResult]:
    """Run all deterministic consistency checks on the assembled document."""
    decisions = decisions or {}
    results: list[CheckResult] = []
    full = document.full_text

    # 1. No leftover placeholders ([...], [, ], {...})
    bad_brackets = [ch for ch in ("[", "]", "{", "}") if ch in full]
    results.append(
        CheckResult(
            check_id="CHK-PLACEHOLDERS",
            name="No leftover placeholders",
            passed=len(bad_brackets) == 0,
            detail="No '[' / ']' / '{' / '}' characters remain."
            if not bad_brackets
            else f"Found leftover placeholder characters: {bad_brackets}",
        )
    )

    # 2. Both party names present
    d_party = document.slot_values.get("disclosing_party", "")
    r_party = document.slot_values.get("receiving_party", "")
    parties_ok = bool(d_party and r_party and d_party in full and r_party in full)
    results.append(
        CheckResult(
            check_id="CHK-PARTIES",
            name="Both party names present",
            passed=parties_ok,
            detail="Both party names appear in the document."
            if parties_ok
            else f"Missing party name(s): disclosing='{d_party}', receiving='{r_party}'.",
        )
    )

    # 3. All resolved slot values present
    missing_slots = [
        k for k, v in document.slot_values.items() if v and v not in full
    ]
    results.append(
        CheckResult(
            check_id="CHK-VALUES",
            name="Resolved values present",
            passed=len(missing_slots) == 0,
            detail="All resolved slot values appear in the document."
            if not missing_slots
            else f"Missing resolved values: {missing_slots}",
        )
    )

    # 4. Locked template segments unchanged (SHA-256 against template YAML)
    expected_hashes: dict[str, str] = {}
    for idx, seg in enumerate(_locked_segments(template_cfg["preamble"])):
        expected_hashes[f"preamble:{idx}"] = _sha256(seg)
    for sec in template_cfg["sections"]:
        num = int(sec["number"])
        for idx, seg in enumerate(_locked_segments(sec["body"])):
            expected_hashes[f"section_{num}:{idx}"] = _sha256(seg)

    tampered = [
        key
        for key, digest in expected_hashes.items()
        if document.locked_hashes.get(key) != digest
    ]
    # Also verify each literal locked segment actually appears inside its assembled section/preamble
    missing_locked_text: list[str] = []
    for seg in _locked_segments(template_cfg["preamble"]):
        if seg.strip() not in document.preamble:
            missing_locked_text.append(f"preamble: {seg.strip()[:40]}")
    sec_by_num = {s.number: s for s in document.sections}
    for sec in template_cfg["sections"]:
        num = int(sec["number"])
        assembled = sec_by_num.get(num)
        if not assembled:
            missing_locked_text.append(f"section_{num} missing")
            continue
        for seg in _locked_segments(sec["body"]):
            if seg.strip() not in assembled.text:
                missing_locked_text.append(f"section_{num}: {seg.strip()[:40]}")

    locked_ok = not tampered and not missing_locked_text
    results.append(
        CheckResult(
            check_id="CHK-LOCKED-TEXT",
            name="Locked template text unchanged",
            passed=locked_ok,
            detail="All locked template segments match their SHA-256 hashes and appear intact."
            if locked_ok
            else f"Tampered keys={tampered}, missing={missing_locked_text}",
        )
    )

    # 5. No user-supplied NA field value leaked into the document
    leaked_na: list[str] = []
    full_lower = full.lower()
    for f in findings:
        if f.status == "NA" and f.requested_text:
            if f.requested_text.strip().lower() in full_lower:
                leaked_na.append(f"{f.field}={f.requested_text!r}")
    results.append(
        CheckResult(
            check_id="CHK-NA-ABSENT",
            name="Not-applicable values excluded",
            passed=len(leaked_na) == 0,
            detail="No not-applicable values leaked into the draft."
            if not leaked_na
            else f"Leaked NA value(s): {leaked_na}",
        )
    )

    # 6. High-risk or non-contract special clause not auto-inserted
    leaked_sc: list[str] = []
    for f in findings:
        if f.field == "special_clause" and f.rule_id in ("R-SC-2", "R-SC-4"):
            dec = decisions.get(f.id)
            explicitly_kept = (
                dec is not None and dec.action == "keep_requested" and bool(dec.note.strip())
            )
            if not explicitly_kept and f.requested_text and f.requested_text.lower() in full_lower:
                leaked_sc.append(f.rule_id)
    results.append(
        CheckResult(
            check_id="CHK-NO-UNAPPROVED-SC",
            name="No unapproved risky clause inserted",
            passed=len(leaked_sc) == 0,
            detail="No conflicting or non-contract special clause text was inserted."
            if not leaked_sc
            else f"Unexpected insertion for rule(s): {leaked_sc}",
        )
    )

    return results
