"""Phase 2 tests: DOCX export, watermark/clean modes, review report, and Streamlit UI smoke."""

from __future__ import annotations

import io
import json
from datetime import datetime, timezone
from pathlib import Path

from docx import Document

from agent.export import export_docx, export_review_report_md
from agent.models import BusinessInputs, Decision
from agent.orchestrator import run_pipeline

ROOT = Path(__file__).resolve().parent.parent
SAMPLE_PATH = ROOT / "samples" / "zycus_sample.json"


def _load_sample() -> BusinessInputs:
    return BusinessInputs(**json.loads(SAMPLE_PATH.read_text(encoding="utf-8")))


def _fixed_now() -> datetime:
    return datetime(2026, 12, 30, 4, 30, tzinfo=timezone.utc)


def _extract_docx_text(docx_bytes: bytes) -> str:
    d = Document(io.BytesIO(docx_bytes))
    parts: list[str] = []
    for section in d.sections:
        parts.extend(p.text for p in section.header.paragraphs)
    parts.extend(p.text for p in d.paragraphs)
    for table in d.tables:
        for row in table.rows:
            for cell in row.cells:
                parts.extend(p.text for p in cell.paragraphs)
    return "\n".join(parts)


def test_export_docx_watermarked_when_open_review_items():
    run = run_pipeline(_load_sample(), now=_fixed_now())
    assert run.document is not None
    raw = export_docx(run.document, findings=run.findings, decisions=run.decisions)
    text = _extract_docx_text(raw)

    assert "DRAFT: PENDING REVIEW" in text
    assert "MUTUAL NON-DISCLOSURE AGREEMENT" in text
    assert "1. Purpose." in text
    assert "7. Signatures." in text
    assert "Zycus Inc." in text
    assert "Northwind Vendor Solutions Pvt. Ltd." in text
    assert "laws of the State of Delaware, USA" in text
    assert "[" not in text and "]" not in text
    assert "By: ___________________________" in text


def test_export_docx_clean_after_decisions():
    decisions = {
        "F-SC-AFFILIATE_DISCLOSURE": Decision(
            finding_id="F-SC-AFFILIATE_DISCLOSURE",
            action="accept",
            decided_at="2026-12-30T10:05:00+05:30",
        ),
        "F-TMPL-T1": Decision(
            finding_id="F-TMPL-T1",
            action="accept",
            decided_at="2026-12-30T10:06:00+05:30",
        ),
        "F-TMPL-T2": Decision(
            finding_id="F-TMPL-T2",
            action="accept",
            decided_at="2026-12-30T10:07:00+05:30",
        ),
    }
    run = run_pipeline(_load_sample(), decisions=decisions, now=_fixed_now())
    assert run.document is not None
    assert run.document.pending_review is False

    raw = export_docx(run.document, findings=run.findings, decisions=run.decisions)
    text = _extract_docx_text(raw)

    assert "DRAFT: PENDING REVIEW" not in text
    assert "REVIEW NOTE:" not in text
    assert "Notwithstanding the foregoing, a Party that receives Confidential Information" in text
    assert "Each Party is a \u201cDisclosing Party\u201d" in text


def test_review_report_md_includes_values_decisions_and_checks():
    decisions = {
        "F-SC-AFFILIATE_DISCLOSURE": Decision(
            finding_id="F-SC-AFFILIATE_DISCLOSURE",
            action="accept",
            note="Approved narrowed affiliate wording",
            decided_by="Pratik",
            decided_at="2026-12-30T10:05:00+05:30",
        ),
    }
    run = run_pipeline(_load_sample(), decisions=decisions, now=_fixed_now())
    md = export_review_report_md(run)

    assert "30 December 2026" in md
    assert "R-SC-1" in md
    assert "Pratik" in md
    assert "Approved narrowed affiliate wording" in md
    assert "CHK-PLACEHOLDERS" in md
    assert "[PASS]" in md


def test_streamlit_app_smoke():
    from streamlit.testing.v1 import AppTest

    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=15)
    at.run()
    assert not at.exception
    assert any("NDA Authoring Agent" in t.value for t in at.title)
