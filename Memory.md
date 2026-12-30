# Project memory
Update after every phase. Keep it factual.

## Current status
- [x] Docs drafted (30 Dec 2026)
- [x] Phase 0 (local setup & `.venv`)  [x] 1 (core + verbatim template)  [x] 2 (UI + DOCX export)  [x] 3 (LLM agents + fallbacks)  [x] 4 (report + step progress)  [x] 5 (break-it matrix + all `FIXES.md` items + value-card & non-solicit UX polish, 72/72 tests passing)  [~] 6 (README written; slides pending)
- Runtime: `http://localhost:8501` (localhost only; no deployment)
- Repo: —

## Context
Zycus PM Intern take-home, Track A. Rubric: build and orchestration 40, debugging 25, speed 15, product judgment 15, communication 5. Effort: 3 hours strictly.

## Decisions
| # | Decision | Why |
|---|---|---|
| D1 | Track A, Mutual NDA only | Narrow and reliable |
| D2 | Code fills the template; model never writes the body | No silent drift in legal text |
| D3 | Rule-based status, no model confidence score | Explainable |
| D4 | Two agents (drafter, reviewer), plain orchestrator | Independent check without framework overhead |
| D5 | Affiliate carve-out: library wording, always REVIEW | It removes a consent right |
| D6 | Template gaps are advisory; system never adds clauses on its own | The template belongs to legal |
| D7 | Streamlit (localhost) | Fastest local UI for the 3-step review flow |
| D8 | Localhost only (no deployment) | Per user request on 30 Dec 2026 |
| D9 | Fixed `+05:30` fallback for `Asia/Kolkata` in `normalise.py` | Avoids `ZoneInfoNotFoundError` on Windows without adding `tzdata` |
| D10 | Google Gemini API (`google-genai==3.12.0`) `response_schema` with `gemini-3.1-flash-lite` | Verified live via `models.list()` (`gemini-3.1-flash` does not exist; 3.1 Flash text model is `gemini-3.1-flash-lite`) |

## Assumptions
- Playbook thresholds are ours; the Track A pack contains none.
- "Today" means today in Asia/Kolkata.
- "Disclosing" and "receiving" in the inputs set name order only; the NDA is mutual.
- `config/nda_template.yaml` now holds the verbatim 7 sections from `Zycus_TrackA_Sample_ContractAuthoring.docx` (`is_verbatim_sample_pack: true`).

## Open questions
- Was a Track A playbook meant to be shared? (The brief says one is.)
- The brief shows "[22 Aug]" for the window and submission. What is the real deadline and submission method?
- Is NDA-only enough, or is a commercial template expected?

## Bug log (real ones only; feeds slide 4 and the demo)
| Date | Symptom | How diagnosed | Cause | Fix | Where the AI tool was wrong |
|---|---|---|---|---|---|
| 30 Dec 2026 | Tool shell failed with `exec: "c:\\TrackA_Pratik\\powershell": executable file not found in %PATH%` | Running `run_command` in Phase 0 | `C:\Windows\System32\WindowsPowerShell\v1.0\` missing from `PATH` | User added directory to Windows `PATH` and restarted session | — |
| 30 Dec 2026 | `_has_legal_suffix` could falsely match substrings like `"Bag"` against `"ag"` | Pre-test code review of `agent/validate.py` | Used plain `.endswith(s)` instead of word-boundary regex | Switched to `(?:^|[\s,])` boundary regex | Initial helper didn't anchor suffix boundaries |
| 30 Dec 2026 | Placeholder `config/nda_template.yaml` had Section 7 as `General` instead of `Signatures.` | Reading `Zycus_TrackA_Sample_ContractAuthoring.docx` once shell worked | Docx wasn't visible before shell `PATH` fix | Replaced `nda_template.yaml` with verbatim 7 sections from sample pack & updated `assemble.py` + `playbook.yaml` T4 | Placeholder reconstructed before reading source `.docx` |
| 30 Dec 2026 | Section 6 read `"laws of State of Delaware, USA"` (missing `"the"`) | Inspecting printed sample output after Phase 1 `pytest` | Template had `laws of {governing_law}` without article | Added `"the "` prefix in `assemble.py` for `State of ` / `Province of ` / `Republic of ` | Minor grammar oversight on slot rendering |
| 30 Dec 2026 | Phase 5 UI test failed looking for blocked field reason inside `st.error` alert | `tests/test_phase5_ui.py` (`test_ui_case_3_governing_law_usa_blocks_then_recovers`) | `app.py` put generic text in `st.error` and details in separate `st.markdown` | Combined header + blocked field reasons + suggestions inside a single `st.error` call | Split error alert weakened visibility & accessibility |
| 30 Dec 2026 | `.env` `LLM_MODEL=gemini-3.1-flash` is not an available model ID; also `app.py` bypassed `.env` by passing `api_key=""` | Listed live models via `client.models.list()` and traced `LLMClient.__init__` | Actual 3.1 Flash text model ID is `gemini-3.1-flash-lite`; empty string blocked `api_key is not None` check | Updated default & `.env` to `gemini-3.1-flash-lite`, added stdlib `.env` loader, passed `api_key or None` in `app.py` | Assumed `gemini-3.1-flash` existed and skipped `.env` loading |
| 30 Dec 2026 | Live Gemini intake put `"Zycus Inc. and Acme Robotics Ltd."` into both `disclosing_party` and `receiving_party` | Live Test 2 on pasted-text intake with `gemini-3.1-flash-lite` | Prompt did not explicitly specify one entity per field for `"between A and B"` | Tightened `_INTAKE_SYSTEM` to assign first entity to `disclosing_party` and second to `receiving_party` | Underspecified extraction prompt |
| 30 Dec 2026 | Report showed `Model available: No`, `LLM calls: 0` after saving decisions even when Gemini ran on Step 1; errors omitted exception details (`FIXES.md` #1) | Audited `app.py` `_rerun_pipeline()` & `agent/llm.py` | Decision buttons called `_rerun_pipeline()` with default `use_llm=False`, overwriting `run` with an offline run; `call_structured` dropped exception messages; no availability badge | Added `reapply_decisions()` in `orchestrator.py` (preserves LLM telemetry), added `LLMClient.availability()` + sanitized exception messages, added UI Model badge, named `Clause Agent` & `Reviewer Agent` in trace | Re-running pipeline with `use_llm=False` clobbered live run metadata |
| 30 Dec 2026 | Offline mode could set `proposal.verified=True` without any Reviewer Agent run (`FIXES.md` #2) | Audited `agent/validate.py`, `agent/reviewer.py`, `agent/export.py` | `ClauseProposal` lacked a `verification` mode enum; offline library match set `verified = all(safeguards.values())` | Added `verification: Literal["model", "static", "none"]` + `verification_label`, ensured `verified=True` only on `model`, showed offline banner with error detail on Review screen and in report | Conflated deterministic phrase checks with Reviewer Agent verification |
| 30 Dec 2026 | `"Leave template as is"` accepted `"NA"` as a reason, saved `action="remove"`, and exported `"READY FOR REVIEW"` with no override warning (`FIXES.md` #3) | Audited `app.py` & `agent/export.py` | Validation checked only `if not reason.strip()`; no `leave_template` action or override counter | Added `leave_template` action, `validate_override_reason()` (`>= 15` chars, rejects `"NA"`/`"none"`/`"-"`), and `override_count()` shown on Review, Draft, and top of report | Weak override guard hid template-defect waivers |
| 30 Dec 2026 | `"Keep as requested"` inserted raw business note prose verbatim into Section 4 (`FIXES.md` #4) | Audited `agent/assemble.py` & `config/clause_library.yaml` | `_resolve_special_clause_insertion` returned `f.requested_text` directly on `keep_requested` | Added `broad_clauses.affiliate_disclosure_broad` contract wording, inserted only `f.broad_text` (never `f.requested_text`), and hid the button when no broad entry exists | Treated business request text as insertable legal text |

| 30 Dec 2026 | After typing reviewer name on card 1, cards 2 & 3 still showed empty name inputs | `tests/test_phase5_ui.py` (`test_ui_zycus_sample_happy_path_and_decisions`) | Streamlit kept previously instantiated widget keys empty even after `st.session_state.reviewer_name` was set | Only show the name input when `st.session_state.reviewer_name` is empty; once entered, display `Recording as: <name>` and reuse it across cards | Assumed `value=` would overwrite existing keyed widget state |
| 30 Dec 2026 | Signatures spilled onto page 2 in exported `.docx` | LibreOffice render review | Separate `Heading 2` paragraphs added 7 extra lines | Restored inline bold section headings (`1. Purpose. ...`), tightened spacing (`10.5 pt`, `1.12` line spacing, `0.75/0.7 in` margins), kept `cantSplit` + `keep_with_next` | Adopted `Heading 2` without checking single-page fit |
| 30 Dec 2026 | Trace sounded like 3 LLM calls while `llm_calls` reported `2` | Reviewing report + trace after live Gemini run | `Purpose Rewriter` (1 call) wasn't logged in trace; `Clause Agent` matched the affiliate library deterministically (0 calls) yet trace said `"classified & verified"` | Logged exact `(1 call)` / `(0 calls)` per agent in `orchestrator.py` trace so steps add up exactly to `llm_calls` | Collapsed deterministic library hit and model review into one vague trace line |
| 30 Dec 2026 | Live pasted Email 1 turned `"use today's date"` into hallucinated `'May 22, 2024'` (952 days past!) | Running all 3 test emails live through `parse_pasted_request()` → `run_pipeline()` | `_INTAKE_SYSTEM` did not tell Gemini to keep relative dates (`"today"`) literal instead of guessing a calendar date | Updated `_INTAKE_SYSTEM` to output literal `'today'`, preserve `'not applicable'`, and pass override text verbatim to `special_clause` for `R-SC-4` flagging | Assumed LLM wouldn't fabricate a date for `"today"` |
| 30 Dec 2026 | Review message printed `"Survival period (1 years)"` | Live Email 2 test | Hardcoded plural `"years"` in `validate.py` | Added singular/plural check (`year` vs `years`) in `R-TERM-2` and `R-SURV-2` | Hardcoded plural unit string |

## Change log
- 30 Dec 2026: initial PRD, Architecture, Design, Rules, Phases, Memory.
- 30 Dec 2026: implemented Phases 0–5 locally with Python 3.14.7 `.venv`, verbatim Zycus Track A template, 45/45 passing pytest tests (core, export, mocked LLM agents, independent reviewer, Phase 5 UI `AppTest`), and `README.md`.
- 30 Dec 2026: switched LLM provider from Anthropic to Google Gemini (`google-genai`, `GEMINI_API_KEY`, `gemini-3.1-flash-lite`), localhost-only focus.
- 30 Dec 2026: verified and fixed `FIXES.md` P0 items 1–4 with regression tests (`tests/test_fixes_p0.py`, 61/61 passing).
- 30 Dec 2026: completed `FIXES.md` P1 (5–9), P2 DOCX (10–15), P2 UI (16–23), and all 4 extra edge-case tests (`tests/test_fixes_p1_p2.py`, 69/69 passing).
- 30 Dec 2026: restored inline bold headings for single-page DOCX fit and made orchestration trace match exact per-agent LLM call counts (69/69 passing).
- 30 Dec 2026: added `Change the value` + `Approve as an exception` for `R-TERM`/`R-SURV`/`R-LAW` cards (`update_field_value()`), `index=None` on every review radio, single top-of-page reviewer name input, and non-solicit UX polish (capitalized `Party`, `changes_from_request`, `placement_note`, plain labels, `U4_matches_request`) (72/72 passing).
