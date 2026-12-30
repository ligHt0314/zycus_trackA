"""Deterministic normalisation for dates, durations, purposes, and jurisdiction."""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from agent.models import BusinessInputs, FieldValue

_MONTH_NAMES = (
    "",
    "January",
    "February",
    "March",
    "April",
    "May",
    "June",
    "July",
    "August",
    "September",
    "October",
    "November",
    "December",
)

_NUMBER_WORDS: dict[int, str] = {
    1: "one",
    2: "two",
    3: "three",
    4: "four",
    5: "five",
    6: "six",
    7: "seven",
    8: "eight",
    9: "nine",
    10: "ten",
    11: "eleven",
    12: "twelve",
    13: "thirteen",
    14: "fourteen",
    15: "fifteen",
    16: "sixteen",
    17: "seventeen",
    18: "eighteen",
    19: "nineteen",
    20: "twenty",
    24: "twenty-four",
    30: "thirty",
    36: "thirty-six",
}

_WORD_TO_NUM: dict[str, int] = {v: k for k, v in _NUMBER_WORDS.items()}
_WORD_TO_NUM.update({"a": 1, "an": 1})

_PERPETUAL_TERMS = (
    "perpetual",
    "indefinite",
    "indefinitely",
    "forever",
    "no expiry",
    "no expiration",
    "never expires",
)

_DATE_FORMATS = (
    "%Y-%m-%d",
    "%d %B %Y",
    "%d %b %Y",
    "%B %d, %Y",
    "%b %d, %Y",
    "%B %d %Y",
    "%b %d %Y",
    "%d-%b-%Y",
    "%d-%B-%Y",
)

_AMBIGUOUS_NUMERIC_DATE_RE = re.compile(r"^(\d{1,2})[/\-.](\d{1,2})[/\-.](\d{4})$")
_DURATION_PAREN_RE = re.compile(
    r"^\s*(?:[a-z\-]+\s*)?\(\s*(-?\d+(?:\.\d+)?)\s*\)\s*(years?|yrs?|months?|mos?|days?)\b",
    re.IGNORECASE,
)
_DURATION_NUM_RE = re.compile(
    r"^\s*(-?\d+(?:\.\d+)?)\s*(years?|yrs?|months?|mos?|days?)\b",
    re.IGNORECASE,
)
_DURATION_WORD_RE = re.compile(
    r"^\s*([a-z\-]+)\s*(years?|yrs?|months?|mos?|days?)\b",
    re.IGNORECASE,
)
_LEADING_PURPOSE_PREFIXES = (
    "evaluating ",
    "to evaluate ",
    "to explore ",
    "exploring ",
    "explore ",
)
_STOP_WORDS_CAP = {
    "A",
    "An",
    "The",
    "Evaluating",
    "Explore",
    "Exploring",
    "To",
    "For",
    "In",
    "Of",
    "And",
    "Or",
}


def get_tz(tz_name: str = "Asia/Kolkata") -> timezone | ZoneInfo:
    """Resolve timezone safely on Windows even if tzdata is not installed."""
    try:
        return ZoneInfo(tz_name)
    except (ZoneInfoNotFoundError, KeyError, ValueError):
        if tz_name in ("Asia/Kolkata", "Asia/Calcutta", "IST"):
            return timezone(timedelta(hours=5, minutes=30), name="IST")
        return timezone.utc


def resolve_today(tz_name: str = "Asia/Kolkata", now: datetime | None = None) -> date:
    """Return today's calendar date in the given timezone."""
    tz = get_tz(tz_name)
    if now is None:
        current = datetime.now(tz)
    elif now.tzinfo is None:
        current = now.replace(tzinfo=timezone.utc).astimezone(tz)
    else:
        current = now.astimezone(tz)
    return current.date()


def format_date_long(d: date) -> str:
    """Format date as '30 December 2026' without platform-specific strftime flags."""
    return f"{d.day} {_MONTH_NAMES[d.month]} {d.year}"


def _normalise_phrase_key(text: str) -> str:
    return re.sub(r"[\s\.]+", " ", text.strip().lower()).strip()


def parse_effective_date(
    raw: str | None,
    tz_name: str = "Asia/Kolkata",
    today_phrases: list[str] | None = None,
    now: datetime | None = None,
) -> tuple[date | None, str | None, str | None, bool]:
    """Parse effective date.

    Returns (parsed_date, formatted_date, error_code, is_today).
    error_code is one of: None, 'missing', 'ambiguous', 'unreadable'.
    """
    if raw is None or not raw.strip():
        return None, None, "missing", False

    cleaned = raw.strip()
    lowered = _normalise_phrase_key(cleaned)
    phrases = {_normalise_phrase_key(p) for p in (today_phrases or ["today", "use today's date"])}
    if lowered in phrases:
        today = resolve_today(tz_name=tz_name, now=now)
        return today, format_date_long(today), None, True

    # Check numeric slash/dash/dot dates for ambiguity (R-DATE-3)
    m = _AMBIGUOUS_NUMERIC_DATE_RE.match(cleaned)
    if m:
        p1, p2, yr = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if p1 <= 12 and p2 <= 12 and p1 != p2:
            return None, None, "ambiguous", False
        try:
            if p1 > 12 and p2 <= 12:
                d = date(yr, p2, p1)
            elif p2 > 12 and p1 <= 12:
                d = date(yr, p1, p2)
            elif p1 == p2 and 1 <= p1 <= 12:
                d = date(yr, p1, p2)
            else:
                return None, None, "unreadable", False
            return d, format_date_long(d), None, False
        except ValueError:
            return None, None, "unreadable", False

    # Try unambiguous ISO and textual formats
    for fmt in _DATE_FORMATS:
        try:
            d = datetime.strptime(cleaned, fmt).date()
            return d, format_date_long(d), None, False
        except ValueError:
            continue

    return None, None, "unreadable", False


def _format_count_unit(value: float, singular: str, plural: str) -> str:
    if float(value).is_integer():
        n = int(value)
        unit = singular if n == 1 else plural
        word = _NUMBER_WORDS.get(n)
        if word:
            return f"{word} ({n}) {unit}"
        return f"{n} {unit}"
    return f"{value:g} {plural}"


def format_duration_legal(years: float, raw_unit: str = "years") -> str:
    """Format duration into contract style, e.g. 'two (2) years' or 'six (6) months'."""
    unit = raw_unit.lower()
    if unit.startswith("mo"):
        months = round(years * 12)
        return _format_count_unit(months, "month", "months")
    if unit.startswith("d"):
        days = round(years * 365)
        return _format_count_unit(days, "day", "days")
    if float(years).is_integer():
        return _format_count_unit(years, "year", "years")
    months = years * 12
    if abs(months - round(months)) < 1e-6:
        return _format_count_unit(round(months), "month", "months")
    return _format_count_unit(years, "year", "years")


def parse_duration_years(raw: str | None) -> tuple[float | None, str | None, str | None]:
    """Parse a duration phrase into (years, legal_formatted_text, flag).

    flag is one of: None, 'missing', 'perpetual', 'non_positive', 'unreadable'.
    """
    if raw is None or not raw.strip():
        return None, None, "missing"

    cleaned = raw.strip()
    lowered = cleaned.lower()

    if any(term in lowered for term in _PERPETUAL_TERMS):
        return None, cleaned, "perpetual"

    value: float | None = None
    unit: str | None = None

    m = _DURATION_PAREN_RE.match(cleaned)
    if m:
        value = float(m.group(1))
        unit = m.group(2).lower()
    else:
        m = _DURATION_NUM_RE.match(cleaned)
        if m:
            value = float(m.group(1))
            unit = m.group(2).lower()
        else:
            m = _DURATION_WORD_RE.match(cleaned)
            if m and m.group(1).lower() in _WORD_TO_NUM:
                value = float(_WORD_TO_NUM[m.group(1).lower()])
                unit = m.group(2).lower()

    if value is None or unit is None:
        return None, None, "unreadable"

    if value <= 0:
        return value, None, "non_positive"

    if unit.startswith("y"):
        years = value
    elif unit.startswith("mo"):
        years = value / 12.0
    else:
        years = value / 365.0

    formatted = format_duration_legal(years, raw_unit=unit)
    return years, formatted, None


def normalise_purpose_deterministic(raw: str | None) -> tuple[str | None, bool]:
    """Fit the purpose phrase cleanly after 'The Parties wish to explore ...'."""
    if raw is None or not raw.strip():
        return None, False

    original = raw.strip().rstrip(".")
    lowered = original.lower()
    reworded = False
    text = original

    for prefix in _LEADING_PURPOSE_PREFIXES:
        if lowered.startswith(prefix):
            text = original[len(prefix) :].strip()
            reworded = True
            break

    if not text:
        return original, False

    # Lowercase leading article/common word only when not an acronym or proper noun
    first_word = text.split()[0]
    if first_word in ("A", "An", "The", "Evaluation", "Potential"):
        text = first_word.lower() + text[len(first_word) :]
        reworded = True

    return text, reworded


def fact_check_rewording(original: str, reworded: str) -> tuple[bool, list[str]]:
    """FR-10: verify numbers, dates, and proper nouns/acronyms survived rewording."""
    missing: list[str] = []
    reworded_lower = reworded.lower()

    # Check all numbers (including decimals)
    for num in re.findall(r"\d+(?:\.\d+)?", original):
        if num not in reworded:
            missing.append(num)

    # Check capitalized acronyms and proper nouns (excluding common leading words)
    tokens = re.findall(r"\b[A-Z][A-Za-z0-9&\-]*\b", original)
    for tok in tokens:
        if tok in _STOP_WORDS_CAP:
            continue
        if tok.lower() not in reworded_lower:
            missing.append(tok)

    # Deduplicate preserving order
    seen: set[str] = set()
    unique_missing: list[str] = []
    for item in missing:
        if item not in seen:
            seen.add(item)
            unique_missing.append(item)

    return len(unique_missing) == 0, unique_missing


def normalise_governing_law(raw: str | None, playbook: dict[str, Any]) -> tuple[str | None, str]:
    """Return (canonical_value, classification) where classification is 'auto'|'review'|'broad'|'unknown'|'missing'."""
    if raw is None or not raw.strip():
        return None, "missing"

    cleaned = raw.strip().rstrip(".")
    key = re.sub(r"\s+", " ", cleaned.lower())
    law_cfg = playbook.get("governing_law", {})

    too_broad = {k.lower().strip() for k in law_cfg.get("too_broad", [])}
    if key in too_broad:
        return cleaned, "broad"

    auto_map = {k.lower().strip(): v for k, v in law_cfg.get("auto_jurisdictions", {}).items()}
    if key in auto_map:
        return auto_map[key], "auto"

    review_map = {k.lower().strip(): v for k, v in law_cfg.get("review_jurisdictions", {}).items()}
    if key in review_map:
        return review_map[key], "review"

    return cleaned, "unknown"


def normalise_inputs(
    inputs: BusinessInputs,
    playbook: dict[str, Any],
    now: datetime | None = None,
) -> tuple[dict[str, FieldValue], dict[str, Any]]:
    """Normalise all applicable business inputs and collect diagnostic metadata."""
    tz_name = playbook.get("timezone", "Asia/Kolkata")
    today_phrases = playbook.get("date", {}).get("today_phrases")
    today = resolve_today(tz_name=tz_name, now=now)

    fields: dict[str, FieldValue] = {}
    meta: dict[str, Any] = {"today_date": today, "timezone": tz_name}

    # Parties (kept verbatim aside from trimming)
    fields["disclosing_party"] = FieldValue(
        name="disclosing_party",
        raw=inputs.disclosing_party,
        value=inputs.disclosing_party,
        source="input",
    )
    fields["receiving_party"] = FieldValue(
        name="receiving_party",
        raw=inputs.receiving_party,
        value=inputs.receiving_party,
        source="input",
    )

    # Effective date
    parsed_date, formatted_date, date_err, is_today = parse_effective_date(
        inputs.effective_date,
        tz_name=tz_name,
        today_phrases=today_phrases,
        now=now,
    )
    meta["parsed_date"] = parsed_date
    meta["date_error"] = date_err
    meta["date_is_today"] = is_today
    fields["effective_date"] = FieldValue(
        name="effective_date",
        raw=inputs.effective_date,
        value=formatted_date,
        source="derived" if is_today else "input",
        note=f"Resolved in {tz_name}" if is_today and formatted_date else None,
    )

    # Term
    term_years, term_fmt, term_flag = parse_duration_years(inputs.term)
    meta["term_years"] = term_years
    meta["term_flag"] = term_flag
    fields["term"] = FieldValue(
        name="term",
        raw=inputs.term,
        value=term_fmt,
        source="derived" if term_fmt and term_fmt != inputs.term else "input",
    )

    # Survival period
    surv_years, surv_fmt, surv_flag = parse_duration_years(inputs.survival_period)
    meta["survival_years"] = surv_years
    meta["survival_flag"] = surv_flag
    fields["survival_period"] = FieldValue(
        name="survival_period",
        raw=inputs.survival_period,
        value=surv_fmt,
        source="derived" if surv_fmt and surv_fmt != inputs.survival_period else "input",
    )

    # Governing law
    law_val, law_cls = normalise_governing_law(inputs.governing_law, playbook)
    meta["governing_law_class"] = law_cls
    fields["governing_law"] = FieldValue(
        name="governing_law",
        raw=inputs.governing_law,
        value=law_val,
        source="derived" if law_val and law_val != inputs.governing_law else "input",
    )

    # Purpose
    purpose_val, purpose_reworded = normalise_purpose_deterministic(inputs.purpose)
    if inputs.purpose and purpose_val and purpose_reworded:
        ok, missing_tokens = fact_check_rewording(inputs.purpose, purpose_val)
        meta["purpose_fact_check_ok"] = ok
        meta["purpose_missing_tokens"] = missing_tokens
        if not ok:
            purpose_val = inputs.purpose
            purpose_reworded = False
    else:
        meta["purpose_fact_check_ok"] = True
        meta["purpose_missing_tokens"] = []

    fields["purpose"] = FieldValue(
        name="purpose",
        raw=inputs.purpose,
        value=purpose_val,
        source="derived" if purpose_reworded else "input",
        reworded=purpose_reworded,
        note="Reworded to follow 'wish to explore'" if purpose_reworded else None,
    )

    # Special clause (raw preserved; evaluated in validate / clause_agent)
    fields["special_clause"] = FieldValue(
        name="special_clause",
        raw=inputs.special_clause,
        value=None,
        source="input",
    )

    return fields, meta
