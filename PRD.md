# PRD: NDA Authoring Agent (Zycus PM Intern, Track A)

## 1. Problem
A procurement or legal user turns a template plus business inputs into a contract. Manual filling is slow. Naive automation is worse: it inserts whatever was asked, forces fields that don't apply, and gives no signal about what needs a lawyer.

**Product promise:** *Every word in the draft comes from the template, a business input, or approved language. Anything else is shown to a human before it counts.*

## 2. Users
| User | Need |
|---|---|
| Requester (procurement/sourcing manager, not a lawyer) | Get a correct draft fast and know what is still open |
| Reviewer (legal) | See only the judgment calls, with reason and suggested wording |

In the demo one person plays both roles.

## 3. Goals and non-goals
**Goals**
1. Fill the sample Mutual NDA correctly and produce a `.docx`.
2. Flag missing, ambiguous, conflicting, non-standard and not-applicable inputs.
3. Make the confidence decision explainable in one sentence per field.
4. Run live on localhost and survive inputs the interviewer makes up.

**Non-goals (v1):** redlining, other contract types, login, database, e-signature, OCR or template upload, negotiation, legal advice.

## 4. Inputs
| Field | Required | Sample value |
|---|---|---|
| contract_type | yes | Mutual NDA |
| disclosing_party | yes | Zycus Inc. |
| receiving_party | yes | Northwind Vendor Solutions Pvt. Ltd. |
| effective_date | yes | "use today's date" |
| term | yes | 2 years from effective date |
| governing_law | yes | State of Delaware, USA |
| survival_period | yes | 3 years after termination |
| purpose | yes | Evaluating a potential vendor relationship for procurement software integration |
| special_clause | no | Affiliate disclosure without prior written consent |
| payment_terms | not applicable | "Not applicable" |
| contract_value | not applicable | not supplied |
| indemnification_cap, liability_cap | not applicable | not supplied |

Two entry modes: a structured form (default, pre-loaded with the sample) and "paste the business request", which is parsed into the same form for the user to confirm.

## 5. Functional requirements

### Intake
- **FR-01** Accept structured form input for all fields in section 4.
- **FR-02** Parse pasted free text or a pasted table into those fields. Show the parsed values before generating. Never invent a value that is absent.
- **FR-03** Keep the raw input text of every field for the audit trail.

### Applicability
- **FR-04** Decide per contract type which fields apply. For an NDA, payment terms, contract value, indemnification cap and liability cap are **Not applicable**.
- **FR-05** A not-applicable field is never written into the document. If the user supplied a real value (e.g. "Net 90"), say that it was left out and belongs in a commercial agreement.
- **FR-06** A not-applicable field is not reported as "missing".
- **FR-07** A contract type other than Mutual NDA is refused with a clear message.

### Normalisation
- **FR-08** Resolve "today" to a calendar date in the user's timezone (default Asia/Kolkata), show it, and let the user override it.
- **FR-09** Fit values to the sentence around the slot: "2 years from effective date" becomes "two (2) years" (the template already says "from the Effective Date"); "3 years after termination" becomes "three (3) years"; the purpose must read correctly after "wish to explore".
- **FR-10** Any rewording must keep numbers, dates and party names identical. Code checks this.

### Validation
- **FR-11** Block on a missing required field, unreadable value, zero or negative duration, or identical parties.
- **FR-12** Check term, survival period, governing law, effective date and party names against the playbook (`Rules.md` part A).
- **FR-13** Detect conflicts between inputs, or between an input and template text (e.g. a special clause saying confidentiality ends at expiry, against a 3-year survival).

### Special clause
- **FR-14** Classify the request against a clause library: known type, unknown type, or none.
- **FR-15** Never insert the requested wording unrestricted. For a known type, propose the pre-approved narrowed wording and list each safeguard it adds.
- **FR-16** For an unknown type, the model may draft wording; it is always marked for review.
- **FR-17** A second, independent check verifies proposed wording against required safeguards. A failed check stays visible to the reviewer.

### Template integrity
- **FR-18** Code, not the model, fills the template. Template sentences are never rewritten.
- **FR-19** Raise template-level observations without changing the document (section 6). Optional fixes apply only when accepted.
- **FR-20** Before export, verify: no `[...]` placeholders left, both party names present, resolved values present, locked template text unchanged.

### Review and output
- **FR-21** Every field and clause has a status: Auto-filled, Needs review, Blocked, or Not applicable, with a plain-language reason. Template observations are Advisory.
- **FR-22** For each review item the reviewer can accept the proposal, edit it, keep the original request (reason required), or remove it.
- **FR-23** With open review items the export is watermarked "DRAFT: PENDING REVIEW" and highlights them. With none open it is clean.
- **FR-24** Output a `.docx` with title, numbered sections 1 to 7 and signature blocks for both parties.
- **FR-25** Provide a review report: each value, its source, the rule applied, the decision and who decided.
- **FR-26** If the model is unavailable, form input still produces a draft using library wording, with affected items marked for review.

## 6. What the sample should produce
**Flags planted by Zycus**

| Item | Expected result |
|---|---|
| Affiliate carve-out | Needs review. Narrowed wording proposed. |
| Payment terms | Not applicable. Not in the document. |
| Effective date "today" | Auto-filled with the run date (30 December 2026 if run today), shown to the user. |

**Issues found on close reading (not listed in the pack)**

| # | Observation | Handling |
|---|---|---|
| T1 | Title and purpose say *mutual*, but sections 4 and 5 restrict only the "Receiving Party", and the inputs name one disclosing and one receiving party. | Needs review. Offer: "Each Party is a 'Disclosing Party' when it discloses Confidential Information and a 'Receiving Party' when it receives it." |
| T2 | Survival runs from "termination"; the template has no termination right and does not mention expiry. | Needs review. Offer "expiry or termination". |
| T3 | No standard exclusions (public, already known, independently developed, lawfully received). | Advisory. |
| T4 | No return or destruction of information, no remedies clause, no forum for disputes. | Advisory. |
| T5 | The carve-out is asked for by one party; in a mutual NDA it should apply to both. | Proposed wording is reciprocal. |
| T6 | Section 4 bans third-party disclosure "except as expressly permitted under Section 5", while the special-clause slot is in section 4. | Wording starts "Notwithstanding the foregoing". |

## 7. Success measures
- Sample run: all three planted items handled as above, zero leftover placeholders.
- No review-class item ever exported as clean without a recorded decision.
- Time from inputs to draft under 30 seconds.
- All cases in `Phases.md` Phase 5 pass on localhost.

## 8. Risks
| Risk | Mitigation |
|---|---|
| Model invents or softens legal language | Library wording first; code fills the template; verifier; human review |
| Model or network fails during demo | FR-26 |
| Interviewer types odd input | Validation, "unknown" path, length limits |
| Runaway API usage during testing | Per-session call cap, provider spend limit |
| Over-scoping in 3 hours | Cut order in `Phases.md` |

## 9. Assumptions
No Track A playbook was in the sample pack, although the brief says one is provided. The rules in `Rules.md` part A are **our proposal**, not Zycus policy. See `Memory.md` for open questions.
