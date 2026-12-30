"""Pydantic data models for the NDA Authoring Agent."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, field_validator

Status = Literal["AUTO", "REVIEW", "BLOCKED", "NA", "ADVISORY"]
Severity = Literal["low", "medium", "high"]
Source = Literal["input", "derived", "library", "model", "reviewer"]
Action = Literal["accept", "edit", "keep_requested", "remove", "leave_template"]
VerificationMode = Literal["model", "static", "none"]

MAX_FIELD_CHARS = 1000
MAX_PASTED_REQUEST_CHARS = 4000
MIN_OVERRIDE_REASON_CHARS = 15

_INVALID_OVERRIDE_REASONS = {
    "",
    "na",
    "n/a",
    "not applicable",
    "none",
    "nil",
    "-",
    "--",
    "null",
    "tbd",
    "ok",
    "yes",
    "no",
    "approved",
}


def validate_override_reason(reason: str | None) -> str | None:
    """Return an error message if an override reason is missing or trivial, else None."""
    cleaned = (reason or "").strip()
    if cleaned.lower() in _INVALID_OVERRIDE_REASONS:
        return "Provide a real reason (at least 15 characters); values like 'NA', 'none', or '-' are not accepted."
    if len(cleaned) < MIN_OVERRIDE_REASON_CHARS:
        return f"Reason must be at least {MIN_OVERRIDE_REASON_CHARS} characters (currently {len(cleaned)})."
    return None


class BusinessInputs(BaseModel):
    """Raw business inputs captured from the form or intake parser."""

    contract_type: str | None = None
    disclosing_party: str | None = None
    receiving_party: str | None = None
    effective_date: str | None = None
    term: str | None = None
    governing_law: str | None = None
    survival_period: str | None = None
    purpose: str | None = None
    special_clause: str | None = None
    payment_terms: str | None = None
    contract_value: str | None = None
    indemnification_cap: str | None = None
    liability_cap: str | None = None

    @field_validator("*", mode="before")
    @classmethod
    def _strip_and_cap(cls, v: object) -> str | None:
        if v is None:
            return None
        s = str(v).strip()
        if not s:
            return None
        if len(s) > MAX_FIELD_CHARS:
            raise ValueError(f"Field exceeds maximum length of {MAX_FIELD_CHARS} characters.")
        return s


class FieldValue(BaseModel):
    """A normalised field value with full provenance."""

    name: str
    raw: str | None = None
    value: str | None = None
    source: Source = "input"
    reworded: bool = False
    note: str | None = None


class Finding(BaseModel):
    """A single validation, applicability, clause, or template observation."""

    id: str
    field: str
    rule_id: str
    status: Status
    severity: Severity = "low"
    reason: str
    suggestion: str | None = None
    section: str | None = None
    requested_text: str | None = None
    proposed_text: str | None = None
    broad_text: str | None = None
    safeguards: dict[str, bool] = Field(default_factory=dict)
    changes_from_request: list[str] = Field(default_factory=list)
    placement_note: str | None = None
    options: list[str] = Field(default_factory=list)

    @property
    def gates_clean_export(self) -> bool:
        return self.status in ("REVIEW", "BLOCKED")


class ClauseProposal(BaseModel):
    """Proposal produced for a special-clause request."""

    clause_type: str
    requested_text: str
    proposed_text: str | None = None
    broad_text: str | None = None
    safeguards: dict[str, bool] = Field(default_factory=dict)
    changes_from_request: list[str] = Field(default_factory=list)
    placement_note: str | None = None
    origin: Literal["library", "model", "none"] = "library"
    verified: bool = False
    verification: VerificationMode = "none"
    verification_note: str | None = None

    @property
    def verification_label(self) -> str:
        if self.verification == "model":
            return "Checked by Reviewer Agent"
        if self.verification == "static":
            return "Pre-approved library wording. Reviewer Agent did not run."
        return "Not verified"


class Decision(BaseModel):
    """A human reviewer's recorded decision on a finding."""

    finding_id: str
    action: Action
    text: str | None = None
    note: str = ""
    decided_by: str = "reviewer"
    decided_at: str


class DocumentSection(BaseModel):
    """A single numbered section of the assembled NDA."""

    number: int
    heading: str
    text: str
    locked_segments: list[str] = Field(default_factory=list)
    pending_highlights: list[str] = Field(default_factory=list)


class DocumentModel(BaseModel):
    """Complete assembled document ready for preview and DOCX export."""

    title: str
    preamble: str
    sections: list[DocumentSection]
    signature_parties: list[str]
    pending_review: bool
    watermark: str | None = None
    full_text: str
    slot_values: dict[str, str] = Field(default_factory=dict)
    locked_hashes: dict[str, str] = Field(default_factory=dict)


class CheckResult(BaseModel):
    """Result of one FR-20 consistency check."""

    check_id: str
    name: str
    passed: bool
    detail: str


class Run(BaseModel):
    """Full result of a single orchestrator run."""

    inputs: BusinessInputs
    fields: dict[str, FieldValue] = Field(default_factory=dict)
    findings: list[Finding] = Field(default_factory=list)
    proposal: ClauseProposal | None = None
    decisions: dict[str, Decision] = Field(default_factory=dict)
    document: DocumentModel | None = None
    checks: list[CheckResult] = Field(default_factory=list)
    trace: list[str] = Field(default_factory=list)
    llm_calls: int = 0
    errors: list[str] = Field(default_factory=list)
    model_available: bool = True
    blocked: bool = False

    def open_review_findings(self) -> list[Finding]:
        return [
            f
            for f in self.findings
            if f.status == "REVIEW" and f.id not in self.decisions
        ]

    def blocked_findings(self) -> list[Finding]:
        return [f for f in self.findings if f.status == "BLOCKED"]

    def all_checks_passed(self) -> bool:
        return bool(self.checks) and all(c.passed for c in self.checks)

    def overrides(self) -> list[Decision]:
        return [
            d
            for d in self.decisions.values()
            if d.action in ("leave_template", "keep_requested")
        ]

    def override_count(self) -> int:
        return len(self.overrides())
