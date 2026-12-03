"""
tests/test_otp_parser.py — Unit tests for otp_parser.py (ported from ClearSMS OtpParserTest).
"""

from __future__ import annotations

import pytest

from message487.otp_parser import parse_anchored, parse_otp


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        ("482910 OTP is 482910 for your login. Do not share it with anyone.", "482910"),
        ("Your OTP: 7391 for transaction at merchant.", "7391"),
        ("Your verification code is 55391 to complete signup.", "55391"),
        ("934820 is your OTP for HDFC Bank NetBanking login.", "934820"),
        ("558123 is the verification code for your account.", "558123"),
        ("Use 448291 to verify your mobile number.", "448291"),
        ("Please enter 90218 for confirming your booking.", "90218"),
        ("Your one time password is 66502. Valid for 10 minutes.", "66502"),
        ("Your PIN is 4432 for card activation.", "4432"),
        ("293841 - complete your login within 5 minutes.", "293841"),
        ("OTP 8821 for payment of Rs.150 at Metro. Do not share.", "8821"),
        ("Your OTP is 48291045 for Aadhaar authentication.", "48291045"),
        ("Your authorisation code is: 1234", "1234"),
        ("Your authorization code is: 987654", "987654"),
    ],
)
def test_parse_otp_extracts_valid_codes(body: str, expected: str):
    assert parse_otp(body) == expected


@pytest.mark.parametrize(
    "body",
    [
        "",
        "Your order 293841 has been shipped and will arrive tomorrow.",
        "Rs.2500.00 debited from A/c XX1234 on 15-07-26. Avl Bal Rs.10000.",
        "Hey, are we still meeting at 6 today?",
        "Get flat 50% off! Shop for Rs.1999 or more. T&C apply.",
        "Your bill of 1234 is generated for this month.",
        "Never share any code with anyone. Ticket 1234 raised.",
    ],
)
def test_parse_otp_rejects_non_otp_messages(body: str):
    assert parse_otp(body) is None


def test_parse_anchored_strict_vs_contextual():
    assert parse_anchored("Your authorisation code is: 1234") == "1234"
    assert parse_anchored("Your authorization code is: 5678") == "5678"
    # Contextual bare 6-digit number should NOT match parse_anchored
    assert parse_anchored("293841 - complete your login within 5 minutes.") is None
    assert parse_otp("293841 - complete your login within 5 minutes.") == "293841"
