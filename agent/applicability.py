"""Contract-type check and field applicability rules (FR-04 to FR-07, R-NA-1)."""

from __future__ import annotations

from typing import Any

from agent.models import BusinessInputs, Finding


def check_contract_type(
    raw_type: str | None,
    contract_types_cfg: dict[str, Any],
) -> tuple[bool, str | None, Finding | None]:
    """Validate that the requested contract type is supported."""
    if raw_type is None or not raw_type.strip():
        finding = Finding(
            id="F-CONTRACT-TYPE",
            field="contract_type",
            rule_id="R-TYPE-1",
            status="BLOCKED",
            severity="high",
            reason="Contract type is missing. Specify 'Mutual NDA'.",
            suggestion="Select or enter 'Mutual NDA'.",
        )
        return False, None, finding

    aliases = {
        k.strip().lower(): v
        for k, v in contract_types_cfg.get("aliases", {}).items()
    }
    supported = contract_types_cfg.get("supported_types", ["Mutual NDA"])
    supported_lower = {s.lower(): s for s in supported}

    key = raw_type.strip().lower()
    canonical = aliases.get(key) or supported_lower.get(key)
    if canonical:
        return True, canonical, None

    finding = Finding(
        id="F-CONTRACT-TYPE",
        field="contract_type",
        rule_id="R-TYPE-UNSUPPORTED",
        status="BLOCKED",
        severity="high",
        reason=f"Only Mutual NDAs are supported in this version (got '{raw_type.strip()}').",
        suggestion="Use 'Mutual NDA' to generate a draft.",
    )
    return False, None, finding


def evaluate_applicability(
    inputs: BusinessInputs,
    contract_types_cfg: dict[str, Any],
) -> tuple[list[str], list[str], list[Finding]]:
    """Return (applicable_fields, not_applicable_fields, na_findings)."""
    applicable = list(contract_types_cfg.get("applicable_fields", []))
    na_fields = list(contract_types_cfg.get("not_applicable_fields", []))
    sentinels = {s.strip().lower() for s in contract_types_cfg.get("na_empty_sentinels", [])}
    labels = contract_types_cfg.get("field_labels", {})

    findings: list[Finding] = []
    for field_name in na_fields:
        raw = getattr(inputs, field_name, None)
        label = labels.get(field_name, field_name.replace("_", " ").capitalize())
        if raw is not None and raw.strip().lower() not in sentinels:
            reason = (
                f"{label} ('{raw.strip()}') does not apply to a Mutual NDA. "
                "It was left out of the draft and belongs in a commercial agreement."
            )
            suggestion = f"Remove '{raw.strip()}' or move it to your commercial agreement / SOW."
        else:
            reason = (
                f"{label} does not apply to a Mutual NDA and was not included in the draft."
            )
            suggestion = None

        findings.append(
            Finding(
                id=f"F-NA-{field_name}",
                field=field_name,
                rule_id="R-NA-1",
                status="NA",
                severity="low",
                reason=reason,
                suggestion=suggestion,
                requested_text=raw if raw is not None and raw.strip().lower() not in sentinels else None,
            )
        )

    return applicable, na_fields, findings
