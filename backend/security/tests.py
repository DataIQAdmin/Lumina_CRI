from datetime import date

import pytest

from ingestion.clean import clean_aadhaar, clean_gender, clean_pan
from ingestion.models import RawRecord, SourceRecord
from ingestion.sync import _protect_raw, _protect_record
from security import crypto
from security.fields import display, mask_pan


# ---------- cleaning ----------

@pytest.mark.parametrize("raw, expected", [
    (" abcpk 1234 f ", "ABCPK1234F"), ("ABCPK1234", ""), ("12345ABCDE", ""), (None, ""),
])
def test_clean_pan(raw, expected):
    assert clean_pan(raw) == expected


@pytest.mark.parametrize("raw, expected", [
    ("4821 7730 4521", "4521"), ("XXXX XXXX 9012", "9012"), ("12345", ""), ("", ""),
])
def test_aadhaar_keeps_only_last_four_digits(raw, expected):
    assert clean_aadhaar(raw) == expected


def test_clean_gender():
    assert [clean_gender(v) for v in ["M", "female", "x", None]] == ["Male", "Female", "", ""]


# ---------- encryption ----------

def test_encrypt_round_trip_and_fingerprint():
    token = crypto.encrypt("ABCPK1234F")
    assert token.startswith("enc:v1:") and "ABCPK1234F" not in token
    assert crypto.decrypt(token) == "ABCPK1234F"
    assert crypto.encrypt("ABCPK1234F") != token  # random each time, so ciphertexts cannot be compared
    assert crypto.fingerprint("ABCPK1234F") == crypto.fingerprint("ABCPK1234F")  # fingerprints can
    assert crypto.fingerprint("ABCPK1234F") != crypto.fingerprint("ABCPK1234G")


def test_raw_copy_never_holds_readable_identity_numbers():
    safe = _protect_raw({"PAN_NO": "ABCPK1234F", "AADHAAR_NO": "4821 7730 4521", "NAME": "Suresh"},
                        {"PAN_NO": "pan", "AADHAAR_NO": "aadhaar"})
    assert "ABCPK1234F" not in str(safe) and "4821" not in str(safe)
    assert safe["AADHAAR_NO"] == "XXXX XXXX 4521"
    assert crypto.decrypt(safe["PAN_NO"]) == "ABCPK1234F"


def test_cleaned_record_stores_pan_encrypted_with_fingerprint():
    std = _protect_record({"pan": "ABCPK1234F", "ckyc": ""})
    assert crypto.decrypt(std["pan"]) == "ABCPK1234F"
    assert std["pan_hash"] == crypto.fingerprint("ABCPK1234F")
    assert std["ckyc"] == "" and std["ckyc_hash"] == ""


def test_display_masks_identity_numbers():
    assert display("pan", crypto.encrypt("ABCPK1234F")) == mask_pan("ABCPK1234F") == "XXXXX1234X"
    assert display("aadhaar", "4521") == "XXXX XXXX 4521"
    assert display("name", "Suresh") == "Suresh"


def test_sync_keeps_raw_payload_safe(db, monkeypatch):
    from ingestion.connectors.flexcube import FlexcubeConnector
    from ingestion.sync import sync_source

    row = {"CUST_ID": "FX9", "CUST_NAME": "Test Person", "MOB_NO": "9822104521", "EMAIL_ID": None, "ADDR1": "Pune",
           "DOB": date(1990, 1, 1), "PAN_NO": "ABCPK1234F", "AADHAAR_NO": "1111 2222 3333", "CKYC_NO": "50012345678821",
           "LAST_UPD_DT": None}
    monkeypatch.setattr(FlexcubeConnector, "fetch", lambda self: [dict(row)])
    sync_source("flexcube")
    stored = str(RawRecord.objects.get().payload) + str(SourceRecord.objects.values().get())
    for secret in ["ABCPK1234F", "1111 2222", "111122223333", "50012345678821"]:
        assert secret not in stored
    assert SourceRecord.objects.get().aadhaar == "3333"
