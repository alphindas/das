"""What DAS never stores. Everything here is made up."""

import pytest

from backend.memory.sensitive import is_sensitive

REFUSED = [
    "My card number is 4111 1111 1111 1111",
    "card 4111-1111-1111-1111",
    "4111, 1111, 1111, 1111 is the card",
    "My Aadhaar is 1234 5678 9012",
    "Aadhaar 123456789012",
    "My PAN is ABCDE1234F",
    "pan abcde 1234 f",
    "Passport number K1234567",
    "Passport K 1234567",
    "Voter ID ABC1234567",
    "Licence KL07 20110012345",
    "Account number 50100123456789",
    "IFSC HDFC0001234",
    "My phone number is 98470 12345",
    "എന്റെ നമ്പർ ൯൮൪൭൦൧൨൩൪൫",                       # Malayalam digits
    "My ATM pin is 4829",
    "The wifi password is coconut",
    "wifi password: coconut",
    "coconut is my password",
    "My OTP is 482913",
    "Your verification code is 482913",
    "CVV 321",
    "എന്റെ പാസ്‌വേഡ് തേങ്ങ ആണ്",
    "എന്റെ പിൻ 4829",
]
KEPT = [
    "My sister's name is Anu",
    "I was born on 12 March 1998",
    "I live in Kochi 682001",
    "The pin code of my home is 680001",
    "I moved in 2019 and bought the bike in 2024",
    "My salary is 12,00,000 a year",
    "I paid a 1500000 down payment",
    "Amma's birthday is on 12 March",
    "The meeting is on 2026-12-04 15:00",
    "We were married on 12/05/2019, 10:30",
    "I like black coffee",
    "My car is KL 07 AB 1234",
    "എന്റെ സഹോദരിയുടെ പേര് അനു എന്നാണ്",
    "പണം പിൻവലിക്കാൻ വെള്ളിയാഴ്ച പോകും",
]


@pytest.mark.parametrize("text", REFUSED)
def test_refused(text):
    assert is_sensitive(text), text


@pytest.mark.parametrize("text", KEPT)
def test_kept(text):
    assert not is_sensitive(text), text
    assert not is_sensitive(text, strict=False), text


def test_naming_a_password_is_enough_for_what_would_be_stored_but_not_to_stop_a_request():
    for text in ("remember to change my password tomorrow", "remember I must reset my ATM pin"):
        assert is_sensitive(text) and not is_sensitive(text, strict=False)


@pytest.mark.parametrize("text", [
    "remember my password is coconut", "remember my card number 4111 1111 1111 1111",
    "remember that the ATM pin is 4829", "എന്റെ പാസ്‌വേഡ് coconut ആണെന്ന് ഓർത്തുവെക്കൂ"])
def test_a_request_with_the_secret_in_it_is_stopped_before_the_model(text):
    assert is_sensitive(text, strict=False)
