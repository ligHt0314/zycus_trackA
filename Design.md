# Design: experience and output

## 1. Principles
1. Show the exceptions first. A reviewer should not reread what is fine.
2. Every flag answers: what, why, what do you suggest, what can I do.
3. Plain words. "Needs your decision", not "low confidence 0.62".
4. Status is never colour alone: icon plus label.

## 2. Flow
**Inputs → Review → Draft**, one page, three steps.

### Step 1: Inputs
```
NDA Authoring Agent                      [Load Zycus sample] [Clear]
( • ) Form    (   ) Paste request

Disclosing party [ Zycus Inc.              ]  Receiving party [ Northwind ... ]
Effective date   [ today ] → 30 Dec 2026      Term            [ 2 years       ]
Survival         [ 3 years after termination ] Governing law  [ Delaware      ]
Purpose          [ Evaluating a potential vendor relationship ...             ]
Special clause   [ Receiving party wants a carve-out ...                      ]
> Other business fields (payment terms, value, caps)
                                                            [ Generate draft ]
```
The collapsed section exists so a user can type "Net 90" and watch it be refused with a reason.

While generating, show each step as it finishes (parsed, validated, clause drafted, verified, assembled). This makes the orchestration visible in the demo.

### Step 2: Review
```
2 need your decision · 7 auto-filled · 4 not applicable · 3 template notes

⚠ NEEDS DECISION  Affiliate disclosure (Section 4)
  Requested: disclose to affiliates without prior written consent
  Why:       widens who receives confidential information  [R-SC-1]
  Proposed:  <narrowed wording>
  Checks:    ✓ need-to-know ✓ equal obligations ✓ liability ✓ definition ✓ reciprocal
  [Accept proposed] [Edit] [Keep as requested…] [Remove]

⚠ NEEDS DECISION  Mutual roles (Sections 4 and 5)
  [Add definition sentence] [Leave template as is…]

> Template notes (3)     > Auto-filled (7)     > Not applicable (4)
```
- No "accept all".
- "Keep as requested" and "Leave template as is" require a one-line reason, saved in the report.
- Edited text is rechecked and marked "edited by reviewer".

### Step 3: Draft
Full preview with filled values underlined and open items highlighted, then **Download contract (.docx)** and **Download review report (.md)**.

## 3. States
| State | Message |
|---|---|
| Blocked | "I can't draft yet. Governing law 'USA' doesn't name a state. Which state?" next to the field |
| Open items | Banner: "Draft, not ready to send: 2 decisions open" |
| All resolved | "Ready for review. This is not legal advice." |
| Model down | "The model is unavailable. Standard wording used; please check flagged items." |
| Unsupported type | "Only Mutual NDAs are supported in this version." |

## 4. Document design
- Title centred, bold: MUTUAL NON-DISCLOSURE AGREEMENT
- 11 pt body, sections numbered 1 to 7 with bold headings
- Date written "30 December 2026"; durations "two (2) years"
- Signature block per party: entity name, By, Name, Title, Date (blank for signing, not treated as missing)
- Pending items: highlight plus "DRAFT: PENDING REVIEW" header
- Clean version: no highlights, no flags, no internal notes

## 5. Expected filled sentences (sample)
- "...entered into as of 30 December 2026, by and between Zycus Inc., and Northwind Vendor Solutions Pvt. Ltd. (each a "Party"..."
- "The Parties wish to explore a potential vendor relationship for procurement software integration (the "Purpose")..."
- "This Agreement shall remain in effect for two (2) years from the Effective Date. The obligations of confidentiality shall survive termination for a period of three (3) years."
- "...governed by the laws of the State of Delaware, USA, without regard..."

The purpose rewrite drops the word "Evaluating" because "explore" already carries it. It is labelled "reworded" with the original shown.
