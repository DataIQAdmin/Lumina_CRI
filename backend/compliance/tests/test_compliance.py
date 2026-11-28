from datetime import date

import pytest

from compliance.models import ConsentRecord, KycRecord
from compliance.services import ConsentError, current_consents, import_feed, record_consent
from security.crypto import fingerprint

PAN = "EHJPS5678K"


def kyc(risk, last_kyc, **extra):
    return KycRecord(pan_hash="x", risk=risk, last_kyc=last_kyc, **extra)


@pytest.mark.parametrize(
    "risk, last_kyc, today, due, status",
    [
        ("high", date(2024, 1, 10), date(2026, 10, 9), date(2026, 1, 10), "overdue"),  # every 2 years
        ("medium", date(2018, 11, 1), date(2026, 10, 9), date(2026, 11, 1), "due_soon"),  # every 8 years
        ("low", date(2022, 8, 19), date(2026, 10, 9), date(2032, 8, 19), "verified"),  # every 10 years
        ("low", date(2016, 2, 29), date(2026, 10, 9), date(2026, 2, 28), "overdue"),  # leap day
    ],
)
def test_re_kyc_due_follows_risk(risk, last_kyc, today, due, status):
    k = kyc(risk, last_kyc)
    assert k.re_kyc_due == due
    assert k.status(today) == status


def test_consent_history_is_append_only(db):
    key = fingerprint(PAN)
    record_consent(key, "marketing", "granted", "Branch", "", "rm")
    record_consent(key, "marketing", "revoked", "Call", "Asked us to stop", "agent")
    assert current_consents(key)["marketing"].status == "revoked"
    assert ConsentRecord.objects.filter(pan_hash=key, purpose="marketing").count() == 2  # history kept
    with pytest.raises(ConsentError, match="already revoked"):
        record_consent(key, "marketing", "revoked", "Call", "", "agent")
    with pytest.raises(ConsentError, match="cannot be revoked"):
        record_consent(key, "servicing", "revoked", "Call", "", "agent")
    with pytest.raises(ValueError):
        row = ConsentRecord.objects.first()
        row.note = "edited"
        row.save()


def test_feed_import_links_by_pan_and_is_safe_to_rerun(db):
    kyc_rows, changes = import_feed()
    assert kyc_rows == 34 and changes > 0
    assert KycRecord.objects.filter(pan_hash=fingerprint(PAN), risk="high", pep=True).exists()
    assert not KycRecord.objects.filter(pan_hash=PAN).exists()  # never the readable PAN
    assert import_feed() == (34, 0)  # unchanged consent is not duplicated
