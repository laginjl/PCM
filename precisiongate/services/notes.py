"""Free text is where personal data slips in (Article 32).

This finds numbers and addresses that may point to one person. It cannot find a name, and a long case
number can look like a phone number, so a person may send the text again after reading the warning.
"""
from __future__ import annotations

import re

FOUND = [
    (re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+"), "an email address"),
    (re.compile(r"(?<!\d)[2-9]\d{3}[ -]?\d{4}[ -]?\d{4}(?!\d)"), "an Aadhaar number"),
    (re.compile(r"(?<!\d)(?:\+?91[ -]?|0)?[6-9]\d{4}[ -]?\d{5}(?!\d)"), "a phone number"),
    (re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b"), "a PAN number"),
    (re.compile(r"\b\d{2}-\d{4}-\d{4}-\d{4}\b"), "an ABHA number"),
]


def found(text: str) -> str | None:
    """What the text seems to hold, in words, or nothing."""
    return next((what for pattern, what in FOUND if pattern.search(text)), None)
