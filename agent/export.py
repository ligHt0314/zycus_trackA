"""DOCX and Markdown review report exporter (FR-23, FR-24, FR-25, FIXES.md #6, #10-#15)."""

from __future__ import annotations

import io
import re
from datetime import datetime
from typing import Any

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_COLOR_INDEX
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches, Pt, RGBColor

from agent.models import Decision, DocumentModel, Finding, Run


def _short_party_slug(name: str) -> str:
    """Turn 'Northwind Vendor Solutions Pvt. Ltd.' into 'Northwind' for filenames."""
    tokens = re.findall(r"[A-Za-z0-9]+", name or "")
    return tokens[0] if tokens else "Party"


def build_docx_filename(document: DocumentModel) -> str:
    """Build a readable filename like NDA_Zycus_Northwind_2026-12-30.docx (FIXES.md #15)."""
    p1 = _short_party_slug(document.signature_parties[0] if len(document.signature_parties) > 0 else "PartyA")
    p2 = _short_party_slug(document.signature_parties[1] if len(document.signature_parties) > 1 else "PartyB")
    eff_raw = document.slot_values.get("effective_date", "")
    date_slug = "draft"
    for fmt in ("%d %B %Y", "%d %b %Y", "%Y-%m-%d"):
        try:
            date_slug = datetime.strptime(eff_raw, fmt).strftime("%Y-%m-%d")
            break
        except ValueError:
            continue
    suffix = "_PENDING_REVIEW" if document.pending_review else ""
    return f"NDA_{p1}_{p2}_{date_slug}{suffix}.docx"


def _add_page_number_field(paragraph) -> None:
    """Insert an OOXML PAGE field into the footer paragraph (FIXES.md #11)."""
    run_prefix = paragraph.add_run("Page ")
    run_prefix.font.name = "Calibri"
    run_prefix.font.size = Pt(9)
    run_prefix.font.color.rgb = RGBColor(0x66, 0x70, 0x85)

    fld_char_begin = OxmlElement("w:fldChar")
    fld_char_begin.set(qn("w:fldCharType"), "begin")

    instr_text = OxmlElement("w:instrText")
    instr_text.set(qn("xml:space"), "preserve")
    instr_text.text = " PAGE "

    fld_char_sep = OxmlElement("w:fldChar")
    fld_char_sep.set(qn("w:fldCharType"), "separate")

    fld_char_end = OxmlElement("w:fldChar")
    fld_char_end.set(qn("w:fldCharType"), "end")

    r = paragraph.add_run()
    r.font.name = "Calibri"
    r.font.size = Pt(9)
    r.font.color.rgb = RGBColor(0x66, 0x70, 0x85)
    r._r.append(fld_char_begin)
    r._r.append(instr_text)
    r._r.append(fld_char_sep)
    r._r.append(fld_char_end)


def _prevent_row_split(row) -> None:
    """Prevent a Word table row from splitting across pages (FIXES.md #13)."""
    tr_pr = row._tr.get_or_add_trPr()
    cant_split = OxmlElement("w:cantSplit")
    tr_pr.append(cant_split)


def export_docx(
    document: DocumentModel,
    findings: list[Finding] | None = None,
    decisions: dict[str, Decision] | None = None,
) -> bytes:
    """Render the assembled DocumentModel into a clean or watermarked .docx."""
    findings = findings or []
    decisions = decisions or {}

    doc = Document()

    # Document metadata (FIXES.md #10)
    doc.core_properties.author = "NDA Authoring Agent"
    doc.core_properties.title = "Mutual NDA"
    doc.core_properties.subject = document.title

    # Styles: Normal (11 pt Calibri)
    normal_style = doc.styles["Normal"]
    normal_style.font.name = "Calibri"
    normal_style.font.size = Pt(11)

    # Page margins, optional watermark header, and page-number footer
    for section in doc.sections:
        section.top_margin = Inches(0.75)
        section.bottom_margin = Inches(0.7)
        section.left_margin = Inches(0.9)
        section.right_margin = Inches(0.9)

        if document.pending_review and document.watermark:
            hdr = section.header
            hp = hdr.paragraphs[0]
            hp.alignment = WD_ALIGN_PARAGRAPH.CENTER
            hrun = hp.add_run(document.watermark)
            hrun.bold = True
            hrun.font.size = Pt(10)
            hrun.font.color.rgb = RGBColor(0xB4, 0x23, 0x18)

        ftr = section.footer
        fp_ftr = ftr.paragraphs[0]
        fp_ftr.alignment = WD_ALIGN_PARAGRAPH.CENTER
        _add_page_number_field(fp_ftr)

    # Optional inline watermark banner at top when pending review
    if document.pending_review and document.watermark:
        wp = doc.add_paragraph()
        wp.alignment = WD_ALIGN_PARAGRAPH.CENTER
        wrun = wp.add_run(document.watermark)
        wrun.bold = True
        wrun.font.size = Pt(11)
        wrun.font.color.rgb = RGBColor(0xB4, 0x23, 0x18)
        wrun.font.highlight_color = WD_COLOR_INDEX.YELLOW

    # Title (centred, bold)
    tp = doc.add_paragraph()
    tp.alignment = WD_ALIGN_PARAGRAPH.CENTER
    tp.paragraph_format.space_before = Pt(2)
    tp.paragraph_format.space_after = Pt(10)
    trun = tp.add_run(document.title)
    trun.bold = True
    trun.font.name = "Calibri"
    trun.font.size = Pt(13.5)

    # Preamble
    pp = doc.add_paragraph()
    pp.paragraph_format.space_after = Pt(7)
    pp.paragraph_format.line_spacing = 1.12
    prun = pp.add_run(document.preamble)
    prun.font.size = Pt(10.5)

    # Numbered sections 1 to 7 with inline bold headings so everything fits cleanly on 1 page
    for sec in document.sections:
        bp = doc.add_paragraph()
        bp.paragraph_format.space_before = Pt(4)
        bp.paragraph_format.space_after = Pt(4)
        bp.paragraph_format.line_spacing = 1.12
        if sec.number == 7:
            # Keep Section 7 attached to the signature table (FIXES.md #13)
            bp.paragraph_format.keep_with_next = True

        heading_run = bp.add_run(f"{sec.number}. {sec.heading} ")
        heading_run.bold = True
        heading_run.font.name = "Calibri"
        heading_run.font.size = Pt(10.5)

        body_run = bp.add_run(sec.text)
        body_run.font.name = "Calibri"
        body_run.font.size = Pt(10.5)

        # Highlight open review notes ONLY on pending-review drafts
        if document.pending_review and sec.pending_highlights:
            for note in sec.pending_highlights:
                np = doc.add_paragraph()
                np.paragraph_format.left_indent = Inches(0.3)
                np.paragraph_format.space_after = Pt(3)
                nrun = np.add_run(f"REVIEW NOTE: {note}")
                nrun.italic = True
                nrun.font.size = Pt(9.5)
                nrun.font.highlight_color = WD_COLOR_INDEX.YELLOW

    # Signature blocks for both parties (cantSplit row, blank signing lines)
    spacer = doc.add_paragraph()
    spacer.paragraph_format.space_before = Pt(6)
    spacer.paragraph_format.space_after = Pt(0)
    spacer.paragraph_format.keep_with_next = True

    table = doc.add_table(rows=1, cols=2)
    table.autofit = True
    _prevent_row_split(table.rows[0])

    for idx, party_name in enumerate(document.signature_parties[:2]):
        cell = table.cell(0, idx)
        p = cell.paragraphs[0]
        p.paragraph_format.space_after = Pt(2)
        pr = p.add_run(party_name)
        pr.bold = True
        pr.font.size = Pt(10.5)

        for label in (
            "By: ___________________________",
            "Name: _________________________",
            "Title: __________________________",
            "Date: __________________________",
        ):
            lp = cell.add_paragraph()
            lp.paragraph_format.space_before = Pt(6)
            lp.paragraph_format.space_after = Pt(1)
            lr = lp.add_run(label)
            lr.font.size = Pt(10)

    # Discreet footer notice when pending review
    if document.pending_review:
        open_count = sum(
            1 for f in findings if f.status == "REVIEW" and f.id not in decisions
        )
        if open_count:
            fp = doc.add_paragraph()
            fp.paragraph_format.space_before = Pt(16)
            fr = fp.add_run(
                f"Draft generated with {open_count} open review item(s). Not ready to send. This is not legal advice."
            )
            fr.italic = True
            fr.font.size = Pt(9)
            fr.font.color.rgb = RGBColor(0x66, 0x70, 0x85)

    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def export_review_report_md(
    run: Run,
    safeguard_labels: dict[str, Any] | None = None,
) -> str:
    """Build a Markdown review report listing every value, rule, decision, wording block, and check."""
    safeguard_labels = safeguard_labels or {}
    override_count = run.override_count()
    if run.blocked:
        status_text = "BLOCKED"
    elif run.document and run.document.pending_review:
        status_text = "DRAFT: PENDING REVIEW"
    elif override_count > 0:
        status_text = f"READY FOR REVIEW ({override_count} override{'s' if override_count != 1 else ''})"
    else:
        status_text = "READY FOR REVIEW"

    lines: list[str] = [
        "# NDA Authoring Review Report",
        "",
        f"- **Contract type:** {run.inputs.contract_type or '—'}",
        f"- **Status:** {status_text}",
        f"- **Overrides:** {override_count}",
        f"- **Model available:** {'Yes' if run.model_available else 'No (offline fallback used)'}",
        f"- **LLM calls:** {run.llm_calls}",
        "",
        "> Proposed playbook rules (not Zycus policy and not legal advice).",
        "",
        "## 1. Normalised Field Values",
        "",
        "| Field | Raw input | Resolved value | Source | Reworded |",
        "|---|---|---|---|---|",
    ]

    for fname, fv in run.fields.items():
        raw = (fv.raw or "—").replace("|", "\\|")
        val = (fv.value or "—").replace("|", "\\|")
        lines.append(
            f"| `{fname}` | {raw} | {val} | {fv.source} | {'Yes' if fv.reworded else 'No'} |"
        )

    lines.extend(["", "## 2. Findings & Human Decisions", ""])
    lines.append("| ID | Field | Rule | Status | Severity | Reason | Decision | Note | Decided by | Decided at |")
    lines.append("|---|---|---|---|---|---|---|---|---|---|")

    inserted_blocks: list[tuple[str, str]] = []
    declined_blocks: list[tuple[str, str]] = []

    for f in run.findings:
        dec = run.decisions.get(f.id)
        reason = f.reason.replace("|", "\\|")
        action = dec.action if dec else ("OPEN" if f.status == "REVIEW" else "—")
        note = (dec.note or "—").replace("|", "\\|") if dec else "—"
        who = dec.decided_by if dec else "—"
        when = dec.decided_at if dec else "—"
        lines.append(
            f"| `{f.id}` | `{f.field}` | `{f.rule_id}` | {f.status} | {f.severity} | {reason} | {action} | {note} | {who} | {when} |"
        )

        # FIXES.md #6: collect Inserted text & Declined suggestion blocks
        if dec is not None:
            if dec.action == "accept" and (dec.text or f.proposed_text):
                inserted_blocks.append((f.id, (dec.text or f.proposed_text or "").strip()))
            elif dec.action == "edit" and dec.text:
                inserted_blocks.append((f"{f.id} (edited by reviewer)", dec.text.strip()))
                if f.proposed_text:
                    declined_blocks.append((f"{f.id} (original suggestion)", f.proposed_text.strip()))
            elif dec.action == "keep_requested":
                if f.broad_text:
                    inserted_blocks.append((f"{f.id} (broad override wording)", f.broad_text.strip()))
                if f.proposed_text:
                    declined_blocks.append((f"{f.id} (narrowed suggestion)", f.proposed_text.strip()))
            elif dec.action in ("remove", "leave_template"):
                if f.proposed_text:
                    declined_blocks.append((f.id, f.proposed_text.strip()))

    if inserted_blocks:
        lines.extend(["", "## 3. Inserted Text", ""])
        for label, body in inserted_blocks:
            lines.append(f"### {label}")
            lines.append(f"> {body}")
            lines.append("")

    if declined_blocks:
        lines.extend(["", "## 4. Declined Suggestions", ""])
        for label, body in declined_blocks:
            lines.append(f"### {label}")
            lines.append(f"> {body}")
            lines.append("")

    next_sec = 3 + int(bool(inserted_blocks)) + int(bool(declined_blocks))

    if run.proposal and run.proposal.safeguards:
        lines.extend(["", f"## {next_sec}. Special Clause Safeguard Checks", ""])
        lines.append(f"- **Clause type:** `{run.proposal.clause_type}` (origin: `{run.proposal.origin}`)")
        lines.append(f"- **Verification:** {run.proposal.verification_label} (`{run.proposal.verification}`)")
        for skey, passed in run.proposal.safeguards.items():
            raw_label = safeguard_labels.get(skey, skey)
            label = raw_label.get("label", skey) if isinstance(raw_label, dict) else str(raw_label)
            mark = "PASS" if passed else "FAIL"
            lines.append(f"- [{mark}] {label}")
        next_sec += 1

    lines.extend(["", f"## {next_sec}. Consistency Checks (FR-20)", ""])
    if run.checks:
        for c in run.checks:
            mark = "PASS" if c.passed else "FAIL"
            lines.append(f"- [{mark}] **{c.name}** (`{c.check_id}`): {c.detail}")
    else:
        lines.append("- Not run (pipeline blocked before assembly).")
    next_sec += 1

    lines.extend(["", f"## {next_sec}. Orchestration Trace", ""])
    for idx, step in enumerate(run.trace, start=1):
        lines.append(f"{idx}. {step}")

    if run.errors:
        next_sec += 1
        lines.extend(["", f"## {next_sec}. Errors / Fallbacks", ""])
        for err in run.errors:
            lines.append(f"- {err}")

    return "\n".join(lines) + "\n"
