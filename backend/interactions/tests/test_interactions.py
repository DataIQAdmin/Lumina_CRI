"""Card and identity numbers in conversation notes are masked before saving. Logging, closing and the briefing
on a person are tested in matching/tests/test_person_service.py."""

import pytest

from interactions.services import mask_numbers


@pytest.mark.parametrize("text, expected", [
    ("Card 4111 1111 1111 1234 was blocked", "Card XXXX1234 was blocked"),
    ("account 912010045671234 debited", "account XXXX1234 debited"),
    ("PAN abcpk1234f given", "PAN [PAN hidden] given"),
    ("Aadhaar 2345 6789 0123 shown", "Aadhaar XXXX0123 shown"),
    ("Call back on 9822104521 after 5", "Call back on 9822104521 after 5"),  # a phone number stays
])
def test_numbers_are_masked(text, expected):
    assert mask_numbers(text) == expected
