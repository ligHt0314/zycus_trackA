# Architecture

## 1. Shape
A fixed pipeline with two model-backed agents and several deterministic tools. The steps are known in advance, so a plain Python orchestrator is used: no agent framework, no free-form agent loop.

```mermaid
flowchart TD
    UI[Streamlit UI] --> A{Input mode}
    A -- pasted text --> I[Intake Agent - LLM]
    A -- form --> N[Normaliser - code]
    I -- user confirms fields --> N
    N --> P[Applicability tool]
    P --> V[Playbook lookup + Validator]
    V -- blocked --> UI
    V --> C[Clause Agent: classify, library lookup, draft if unknown]
    C --> R[Reviewer Agent: check safeguards]
    R --> F[Template Filler - code]
    F --> K[Consistency Checker - code]
    K --> H[Human review]
    H -- decisions --> F
    H --> X[DOCX + review report]
```

## 2. Components
| Component | Type | Input → output |
|---|---|---|
| Intake Agent | LLM | pasted text → `BusinessInputs`, absent fields stay null |
| Normaliser | code | raw values → dates, durations, jurisdiction |
| Purpose rewriter | LLM (part of Intake) | purpose → noun phrase for "wish to explore ..." |
| Applicability tool | code + config | contract type → applicable fields |
| Playbook lookup | tool | field → rules |
| Validator | code | values + rules → `Finding[]` |
| Clause Agent | LLM + library tool | request → `ClauseProposal` |
| Reviewer Agent | LLM, separate prompt, no view of the drafter's reasoning | proposal + safeguards → pass/fail per safeguard |
| Template Filler | code | template + values + decisions → document model |
| Consistency Checker | code | document model → pass/fail (FR-20) |
| Exporter | python-docx | document model → `.docx`, report `.md` |

Why two agents: the drafter should not mark its own work.

## 3. Data model (Pydantic)
```python
class FieldValue:   name; raw: str | None; value: str | None; source: Literal["input","derived","library","model","reviewer"]
class Finding:      id; field; rule_id; status: Literal["AUTO","REVIEW","BLOCKED","NA","ADVISORY"]; severity; reason; suggestion: str | None
class ClauseProposal: clause_type; requested_text; proposed_text: str | None; safeguards: dict[str, bool]; origin: Literal["library","model"]
class Decision:     finding_id; action: Literal["accept","edit","keep_requested","remove"]; text; note; decided_at
class Run:          inputs; findings; proposal; decisions; llm_calls; errors
```
State lives in the Streamlit session. Nothing is persisted server-side.

## 4. Confidence engine
`confidence.py` implements `Rules.md` A2 as a pure function: `(FieldValue, rule_hits, check_results) → status, reason`. The model can add a reason to escalate but can never lower a status.

## 5. Failure handling
| Failure | Behaviour |
|---|---|
| Timeout or API error | One retry, then fallback; banner says "model unavailable" |
| Invalid JSON | One retry with the validation error, then fallback |
| Intake fails | User fills the form |
| Clause classification fails | Keyword match to library; status REVIEW |
| Reviewer fails | Proposal shown as "not verified"; status REVIEW |
| Consistency check fails | Export disabled, failing check shown |

## 6. Stack
| Choice | Reason |
|---|---|
| Python 3.11+, Streamlit | One language, form and review UI quickly |
| Google Gemini API (`google-genai`), model set by `LLM_MODEL` | Structured output (`response_schema`); swappable behind `llm.py` |
| Pydantic, PyYAML, python-docx, pytest | Schemas, config, export, tests |
| Streamlit (localhost) | Local-only UI running at `http://localhost:8501` |

## 7. Repository layout
```
app.py
agent/  orchestrator.py  intake.py  normalise.py  applicability.py  validate.py
        clause_agent.py  reviewer.py  confidence.py  assemble.py  checks.py
        export.py  llm.py  models.py
config/ nda_template.yaml  playbook.yaml  clause_library.yaml  contract_types.yaml
samples/ zycus_sample.json
tests/
PRD.md  Architecture.md  Design.md  Rules.md  Phases.md  Memory.md  README.md
requirements.txt  .env.example
```

`nda_template.yaml` holds the seven sections verbatim from the sample pack with named slots. Locked text is hashed so FR-20 can detect changes.

## 8. Security
Key in `.env` or environment variables only (never committed); input fields capped at 1,000 characters (pasted request 4,000); model-call cap per session; no logging of contract text.
