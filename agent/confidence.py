"""Rule-based confidence engine (Rules.md A2).

No model self-reported confidence scores are used. First match wins.
The model can escalate a status by adding a reason, never lower one.
"""

from __future__ import annotations

from agent.models import Status


def decide_status(
    *,
    required_missing_or_unreadable: bool = False,
    not_applicable: bool = False,
    rule_violated_or_conflict: bool = False,
    model_changed_legal_obligation: bool = False,
    model_rewording_only: bool = False,
    fact_check_passed: bool = True,
    escalate_reason: str | None = None,
) -> tuple[Status, str]:
    """Apply Rules.md A2 hierarchy strictly in order."""
    if required_missing_or_unreadable:
        return "BLOCKED", "Required value is missing or unreadable."
    if not_applicable:
        return "NA", "Field does not apply to this contract type."
    if rule_violated_or_conflict:
        return "REVIEW", escalate_reason or "A playbook rule was triggered or a conflict was found."
    if model_changed_legal_obligation:
        return "REVIEW", escalate_reason or "Text drafted or selected by a model changes legal obligations."
    if model_rewording_only:
        if fact_check_passed:
            return "AUTO", "Reworded to fit the template; fact check confirmed all numbers, dates, and names match."
        return "REVIEW", escalate_reason or "Rewording failed the fact check; original text kept for review."
    if escalate_reason:
        return "REVIEW", escalate_reason
    return "AUTO", "Came from input or a deterministic transform and passed every playbook rule."
