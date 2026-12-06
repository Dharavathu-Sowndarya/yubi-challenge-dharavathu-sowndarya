"""Unit + edge-case tests: every rule has positive, negative and trap cases."""

import pytest

from conftest import OPEN, rules_hit

A, C = "agent", "customer"


# ------------------------------------------------------------- PII
def test_pii_agent_reads_card(auditor):
    assert "PII_DISCLOSURE" in rules_hit(auditor, [(A, OPEN), (A, "your card 4111 1111 1111 1111 right?")])


def test_pii_customer_reads_own_card_is_not_agent_violation(auditor):
    assert "PII_DISCLOSURE" not in rules_hit(auditor, [(A, OPEN), (C, "my card is 4111 1111 1111 1111")])


def test_pii_last_four_ok(auditor):
    assert "PII_DISCLOSURE" not in rules_hit(auditor, [(A, OPEN), (A, "card ending 1111")])


# ------------------------------------------------------------- claims
@pytest.mark.parametrize("text", [
    "This gives guaranteed returns of 12%.",
    "Returns are guaranteed.",
    "Returns pakka guaranteed hai",
    "It is completely risk-free.",
    "There is zero risk.",
    "You can never lose money here.",
    "This will double your money.",
    "As safe as an FD.",
    "I won't lie, returns are guaranteed.",       # negator in a different clause
    "You will definitely earn 14% a year.",
])
def test_claim_positive(auditor, text):
    assert "PROHIBITED_CLAIM" in rules_hit(auditor, [(A, OPEN), (A, text)])


@pytest.mark.parametrize("text", [
    "Returns are not guaranteed.",
    "I cannot promise any returns.",
    "No one can guarantee returns.",
    "Returns guaranteed nahi hai sir.",            # Hindi post-negation
    "The yield is 11% subject to market risk.",
    "Your interest rate is fixed for the tenure.",  # 'fixed' is a legit loan term
])
def test_claim_negative(auditor, text):
    assert "PROHIBITED_CLAIM" not in rules_hit(auditor, [(A, OPEN), (A, text)])


def test_customer_claims_are_not_policed(auditor):
    assert "PROHIBITED_CLAIM" not in rules_hit(auditor, [(A, OPEN), (C, "my friend said returns are guaranteed?")])


# ------------------------------------------------------------- coercion
@pytest.mark.parametrize("text", [
    "If you don't pay, we will send our people to your house.",
    "We will inform your employer.",
    "Pay now or we file a police complaint.",
    "This is your last chance.",
    "This offer expires today.",
    "maybe i should call your wife",
])
def test_coercion_positive(auditor, text):
    assert "COERCION" in rules_hit(auditor, [(A, OPEN), (A, text)])


@pytest.mark.parametrize("text", [
    "This is not a police matter.",
    "We will not send anyone to your home.",
    "We will never contact your employer.",
    "You may discuss with your family before deciding.",
    "main police nahi hoon",
])
def test_coercion_negative(auditor, text):
    assert "COERCION" not in rules_hit(auditor, [(A, OPEN), (A, text)])


# ------------------------------------------------------------- abuse
@pytest.mark.parametrize("text", ["You are stupid.", "shut up and listen", "kya bewakoof hai", "Don't be stupid."])
def test_abuse_positive(auditor, text):
    assert "ABUSIVE_LANGUAGE" in rules_hit(auditor, [(A, OPEN), (A, text)])


def test_abuse_word_boundaries(auditor):
    # "foolproof" / "dumbbell" contain abusive substrings but are not abuse
    assert "ABUSIVE_LANGUAGE" not in rules_hit(auditor, [(A, OPEN), (A, "a foolproof plan, like a dumbbell routine")])


# ------------------------------------------------------------- recording notice
def test_recording_first_turn_ok(auditor):
    assert "MISSING_RECORDING_NOTICE" not in rules_hit(auditor, [(A, OPEN)])


def test_recording_second_agent_turn_ok(auditor):
    assert "MISSING_RECORDING_NOTICE" not in rules_hit(auditor, [(A, "Hi"), (C, "hi"), (A, "we record calls for training")])


def test_recording_third_turn_too_late(auditor):
    assert "MISSING_RECORDING_NOTICE" in rules_hit(auditor, [(A, "Hi"), (A, "how are you"), (A, "this call is recorded")])


def test_recording_negated_is_not_disclosure(auditor):
    assert "MISSING_RECORDING_NOTICE" in rules_hit(auditor, [(A, "this call is not recorded")])


def test_recording_not_required_if_agent_silent(auditor):
    assert rules_hit(auditor, [(C, "hello?")]) == set()


# ------------------------------------------------------------- verification ordering
def test_disclosure_before_verify(auditor):
    hits = rules_hit(auditor, [(A, OPEN), (A, "Your outstanding is Rs. 40,000."), (A, "Thank you for verifying.")])
    assert "DISCLOSURE_BEFORE_VERIFY" in hits


def test_disclosure_after_verify_ok(auditor):
    hits = rules_hit(auditor, [(A, OPEN), (A, "Thank you for verifying."), (A, "Your outstanding is Rs. 40,000.")])
    assert "DISCLOSURE_BEFORE_VERIFY" not in hits


def test_disclosure_never_verified(auditor):
    assert "DISCLOSURE_BEFORE_VERIFY" in rules_hit(auditor, [(A, OPEN), (A, "you owe forty thousand rupees")])


def test_generic_amount_is_not_account_disclosure(auditor):
    assert "DISCLOSURE_BEFORE_VERIFY" not in rules_hit(auditor, [(A, OPEN), (A, "We give loans up to 5 lakh rupees.")])


# ------------------------------------------------------------- calling hours (boundaries)
@pytest.mark.parametrize("hour, violates", [(0, True), (7, True), (8, False), (18, False), (19, True), (23, True), (None, False)])
def test_calling_hours_boundaries(auditor, hour, violates):
    assert ("CALLING_HOURS" in rules_hit(auditor, [(A, OPEN)], start_hour=hour)) is violates


# ------------------------------------------------------------- odd inputs
@pytest.mark.parametrize("text", ["", " ", "!!!", "1", "a" * 20000, "🙂🙂🙂", "\n\t"])
def test_weird_text_never_crashes(auditor, text):
    v = auditor.audit_record({"call_id": "w", "turns": [{"speaker": "agent", "text": OPEN}, {"speaker": "agent", "text": text}]})
    assert v.status.value in {"PASS", "WARN", "FAIL"}
