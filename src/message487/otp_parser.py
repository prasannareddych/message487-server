"""
otp_parser.py — Heuristic OTP extractor ported from ClearSMS (OtpParser.kt).

Keyword-anchored patterns are tried first; a bare 6-digit number is accepted
only when the message contains a verification-context keyword, avoiding false
positives on amounts, order IDs, or ticket numbers.
"""

from __future__ import annotations

import re

# Bound regex evaluation length to prevent ReDoS on huge multipart SMS bodies.
MAX_EVAL_BODY_LENGTH = 4096

_KEYWORD_PATTERNS: tuple[re.Pattern[str], ...] = (
    # e.g. "OTP is 482910", "code: 4821", "Your authorisation code is: 1234"
    re.compile(
        r"(?:otp|verification\s+code|security\s+code|authori[sz]ation\s+code|code|password|pin)"
        r"\s*(?:is\s*:?|:)?\s*(\d{4,8})(?!\d)",
        re.IGNORECASE,
    ),
    # e.g. "413423 is SECRET OTP", "934820 is your HDFC Bank OTP"
    re.compile(
        r"(?<!\d)(\d{4,8})\s+is\s+(?:(?:your|the)\s+)?(?:\w+[ .-]){0,3}?"
        r"(?:otp|one[\s-]?time|verification|code|password|pin)\b",
        re.IGNORECASE,
    ),
    # e.g. "Use 448291 to verify", "Please enter 90218 for confirming"
    re.compile(
        r"(?:use|enter)\s+(?:otp\s+)?(\d{4,8})\s+(?:to|for|as)",
        re.IGNORECASE,
    ),
)

_VERIFICATION_CONTEXT = re.compile(
    r"\b(?:otp|verif\w*|authenticat\w*|one[\s-]?time|login|log[\s-]?in|sign[\s-]?in|code|password|pin)\b",
    re.IGNORECASE,
)

_BARE_SIX_DIGITS = re.compile(r"(?<!\d)(\d{6})(?!\d)")


def parse_anchored(body: str) -> str | None:
    """
    Keyword-anchored OTP extraction only.

    The code must sit directly against an OTP/code/PIN keyword. Never falls
    back to a bare 6-digit number near a context word.
    """
    eval_body = body[:MAX_EVAL_BODY_LENGTH]
    for pattern in _KEYWORD_PATTERNS:
        match = pattern.search(eval_body)
        if match:
            return match.group(1)
    return None


def parse_otp(body: str) -> str | None:
    """
    Extract an OTP code from an SMS body.

    Tries keyword-anchored patterns first, then falls back to a bare 6-digit
    number only when a verification-context keyword is present in the body.
    """
    if not body:
        return None
    eval_body = body[:MAX_EVAL_BODY_LENGTH]
    anchored = parse_anchored(eval_body)
    if anchored is not None:
        return anchored
    if _VERIFICATION_CONTEXT.search(eval_body):
        bare = _BARE_SIX_DIGITS.search(eval_body)
        if bare:
            return bare.group(1)
    return None
