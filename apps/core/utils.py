"""Domain utilities and formatting helpers for Kenyan clinical & operational data."""

from __future__ import annotations

import re
from decimal import Decimal


def format_kenyan_phone(raw_phone: str | None) -> str:
    """
    Normalizes a Kenyan phone number into standardized international format (+254XXXXXXXXX)
    or returns cleaned local format if invalid/non-standard.

    Examples:
        "0712345678" -> "+254712345678"
        "254712345678" -> "+254712345678"
        "+254 712 345 678" -> "+254712345678"
        "0112345678" -> "+254112345678"
    """
    if not raw_phone:
        return ""

    cleaned = re.sub(r"[\s\-\(\)\.]+", "", str(raw_phone).strip())
    if not cleaned:
        return ""

    if cleaned.startswith("+254"):
        digits = cleaned[4:]
        if len(digits) == 9 and digits.isdigit():
            return f"+254{digits}"
    elif cleaned.startswith("254"):
        digits = cleaned[3:]
        if len(digits) == 9 and digits.isdigit():
            return f"+254{digits}"
    elif cleaned.startswith("0") and len(cleaned) == 10 and cleaned.isdigit():
        return f"+254{cleaned[1:]}"

    return cleaned


def format_currency_kes(amount: Decimal | float | int | str | None) -> str:
    """
    Formats a numeric amount into Kenyan Shillings (KES) representation.

    Examples:
        1500 -> "KES 1,500.00"
        2500000.5 -> "KES 2,500,000.50"
    """
    if amount is None or amount == "":
        return "KES 0.00"

    try:
        val = Decimal(str(amount))
        return f"KES {val:,.2f}"
    except Exception:
        return f"KES {amount}"


def render_full_name(first_name: str | None, last_name: str | None, other_names: str | None = None) -> str:
    """
    Renders patient/staff full name handling optional middle/other names and extra whitespace.
    """
    parts = [p.strip() for p in [first_name, other_names, last_name] if p and p.strip()]
    return " ".join(parts)
