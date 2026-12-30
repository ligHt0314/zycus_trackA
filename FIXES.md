# Fix list: review of first build (30 Dec 2026)

Basis: one exported contract, one review report, three screenshots. I have not seen the code or the Draft screen, so causes are inferences and code is a sketch to adapt.

## What works
Planted items are handled: affiliate carve-out flagged, payment terms left out, date resolved to 30 December 2026. The contract is one clean page with no leftover placeholders.

## P0: fix before anything else

### 1. No model ran
Report: `Model available: No`, `LLM calls: 0`. The demo is currently a rules script, against a brief that asks for an agent system.

**Likely cause:** the availability check fails before any call (key or `LLM_MODEL` missing on the host), or errors are swallowed.

**Fix:** find the real reason first, and show it.
```python
def get_setting(name):
    if os.getenv(name): return os.getenv(name)
    try: return st.secrets[name]
    except Exception: return None

def availability():
    missing = [n for n in ("ANTHROPIC_API_KEY", "LLM_MODEL") if not get_setting(n)]
    return (not missing, f"missing: {', '.join(missing)}" if missing else "configured")
```
On a failed call, log the exception type and message (never the key) and keep it in `Run.errors`. Show a badge: "Model: connected" or "Model: unavailable (reason)".

**Done when:** the sample run on the live URL reports at least 2 calls (classify, review) and the trace names both agents.

### 2. "Independently verified by Reviewer Agent" is false
It shows with zero calls. An interviewer who opens the report will see the contradiction.

**Fix:** store `verification = "model" | "static" | "none"` and take the label from it.
- model: "Checked by Reviewer Agent"
- static: "Pre-approved library wording. Reviewer Agent did not run."
- none: "Not verified"

Also show the model-unavailable banner from `Design.md`, which is missing on the Review screen.

**Done when:** a test with no key asserts that no screen or report contains "Reviewer Agent (all safeguards passed)".

### 3. The contract went out with the mutual-roles defect
The decision was "leave as is" with the reason `NA`. Sections 4 and 5 now use "Receiving Party" and "Disclosing Party", which are never defined, so a Mutual NDA reads as one-way. Yet the status is "ready for review".

**Fix:**
- Require a real reason (at least 15 characters; reject "NA", "none", "-").
- Label the action `leave_template`, not `remove`.
- Show "1 override" in the status, the Draft screen and the top of the report.
- For the demo, accept the definition sentence.

### 4. Check "Keep as requested"
The request is a business note ("Receiving party wants..."), not contract wording. If the button inserts it, the contract is broken and FR-15 is violated. This comes from a conflict in my spec (FR-15 against FR-22).

**Fix:** insert a separate library entry, `affiliate_disclosure_broad` (drafted as contract language, without safeguards), require a reason, and mark it as an override. If there is no such entry, hide the button.

## P1: correctness of the audit report

| # | Problem | Fix |
|---|---|---|
| 5 | `special_clause` shows resolved value "—" and source "input", although library text was inserted | Set value to the inserted text, source `library` or `reviewer` |
| 6 | Report never shows the wording that was accepted or rejected | Add "Inserted text" and "Declined suggestion" blocks |
| 7 | `R-PARTY-OK`, `R-PURP-OK`, `R-TMPL-T2/3/4` are not in `Rules.md` | Add them to the playbook, or show "passed" with no rule ID |
| 8 | Purpose says "fact check confirmed numbers, dates, names", but it has none; original not shown in the reason | Say "Removed 'Evaluating'; meaning unchanged, please glance" and show both |
| 9 | Expiry gap is only a note: confidentiality survives "termination", but this NDA will normally just expire | Make T2 a decision offering "expiry or termination" (change `Rules.md` and PRD T2) |

## P2: the Word file

| # | Problem | Fix |
|---|---|---|
| 10 | Document author is `python-docx`, title empty | `doc.core_properties.author = "NDA Authoring Agent"`; `.title = "Mutual NDA"` |
| 11 | No page numbers | Footer with a PAGE field |
| 12 | Section headings are bold text, not heading styles | Use a styled Heading 2 so navigation works |
| 13 | Signature block could split across pages if clauses grow | Set rows to not split; keep section 7 with the table |
| 14 | Straight quotes | Use curly quotes in the template config, then update hashes |
| 15 | Generic file name | `NDA_Zycus_Northwind_2026-12-30.docx` |

## P2: UI

| # | Problem | Fix |
|---|---|---|
| 16 | Full-width layout: very long lines, small text | `st.set_page_config(layout="centered")` |
| 17 | Cards show `mutual_roles`, `R-CONF-1` as headings | Plain titles ("Who is bound?", "Sharing with affiliates"); rule ID in small caption |
| 18 | The two decision cards work differently (buttons vs tabs plus Confirm) | Same pattern on both: radio choice, reason box if needed, one "Save decision" |
| 19 | "View draft & export" does not say what happens with open items | "View draft (2 open, will be watermarked)" |
| 20 | "Disclosing / Receiving party" suggests a one-way NDA | "Our entity" and "Counterparty" |
| 21 | Contract type is a text box | Locked dropdown |
| 22 | Reviewer name is asked on the Inputs step and defaults to "Legal Reviewer" | Ask when the first decision is saved; no default |
| 23 | "2 open decision(s) (2 total review items)" | "2 of 2 decisions open" |

## Test these (not visible in what you sent)
- Paste mode with the model off: it should say so, not fail or return blanks.
- Clicking Review or Draft before generating.
- Changing a decision after saving it, and changing inputs after deciding (old decisions must clear).
- Edit: type wording that drops the liability safeguard; it must be rechecked and flagged.
- All 11 cases in `Phases.md` Phase 5.

## Order of work
1, 2, 3, 4, then 5 to 9, then 16 to 19, then the rest.

## Prompt for Claude Code
> Read FIXES.md, Rules.md and Memory.md. First diagnose item 1: show me the actual reason the model is unavailable, without printing any secret, before changing code. Then fix items 1 to 4, each with a test. Run pytest and the sample end to end, show me the LLM call count and orchestration trace, log the cause and fix in Memory.md, and stop.
