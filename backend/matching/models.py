from django.conf import settings
from django.db import models

from sources.models import Source


class Person(models.Model):
    """One real customer's stable ID, shown as "C-10001". It stays with the person when matching runs again, when
    records are linked or kept apart, and when a source is added: regrouping keeps each group on the ID most of its
    records already had (matching/service.py, regroup). A person whose records are all gone keeps their row, so an ID
    is never given to someone else."""

    FIRST = 10001

    number = models.PositiveIntegerField(unique=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["number"]

    @property
    def code(self):
        return f"C-{self.number}"

    def __str__(self):
        return self.code


class Profile(models.Model):
    """One customer as one source system knows them, built from the source's clean rows and its field mapping
    (matching/profiles.py). Several profiles of the same real person are linked by MatchPairs into one person."""

    source = models.ForeignKey(Source, on_delete=models.CASCADE, related_name="profiles")
    key = models.CharField(max_length=200)  # the source's Customer ID, e.g. a CIF or an app user ID
    # What the screens show, field by field: {"name": "Rohan Kumar", "pan": "XXXXXX234F", ...} (identity masked).
    values = models.JSONField(default=dict)
    # What matching compares, cleaned up: names in lower case, dates as YYYY-MM-DD, mobiles as 10 digits, PAN and
    # Aadhaar only as fingerprints (never readable).
    keys = models.JSONField(default=dict)
    # Where each field came from: {"name": "core.customer_master", ...}
    tables = models.JSONField(default=dict)
    updated_at = models.DateTimeField(null=True, blank=True)  # newest "Last updated" of its rows
    person = models.CharField(max_length=20, blank=True, db_index=True)  # the person it belongs to: Person.code, e.g. "C-10001"
    rows = models.JSONField(default=dict)  # {"total": 3, "clean": 2}: the customer's rows in mapped tables
    held = models.JSONField(default=list)  # fields with a value only in held-back rows, e.g. ["pan"]
    # Trust score (matching/trust.py): 0-100 from the five rules, its band, each rule's score and why, and what
    # keeps the band at Review whatever the score.
    trust = models.PositiveSmallIntegerField(null=True, blank=True)
    band = models.CharField(max_length=10, blank=True)
    parts = models.JSONField(default=dict)
    holds = models.JSONField(default=list)
    built_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["source", "key"]
        constraints = [models.UniqueConstraint(fields=["source", "key"], name="unique_profile_per_source")]

    def __str__(self):
        return f"{self.source.code}:{self.key}"


class MatchPair(models.Model):
    """Two profiles that may be the same person, with the score and every point behind it."""

    MATCHED, REVIEW, CONFIRMED, REJECTED = "matched", "review", "confirmed", "rejected"
    STATUS_CHOICES = [(MATCHED, "Matched automatically"), (REVIEW, "To review"), (CONFIRMED, "Same person"),
                      (REJECTED, "Not the same")]

    a = models.ForeignKey(Profile, on_delete=models.CASCADE, related_name="+")
    b = models.ForeignKey(Profile, on_delete=models.CASCADE, related_name="+")
    score = models.PositiveSmallIntegerField()
    # [{field, label, result: same|similar|different|missing, points, a, b}]
    points = models.JSONField(default=list)
    conflicts = models.JSONField(default=list)  # ["PAN differs", ...]: never matched automatically
    status = models.CharField(max_length=10, choices=STATUS_CHOICES)
    decided_by = models.CharField(max_length=150, blank=True)
    decided_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-score"]
        constraints = [models.UniqueConstraint(fields=["a", "b"], name="one_pair_per_two_profiles")]

    def __str__(self):
        return f"{self.a} ~ {self.b} ({self.score}, {self.status})"


class MatchRun(models.Model):
    """When matching last ran and what it found, for the summary on screen."""

    ran_at = models.DateTimeField(auto_now_add=True)
    ran_by = models.CharField(max_length=150, blank=True)
    summary = models.JSONField(default=dict)

    class Meta:
        ordering = ["-ran_at"]


class GoldenApproval(models.Model):
    """Someone approved a person's golden record as it stood. It stays approved only while the record says the same
    thing (fingerprint); a change after matching again shows as changed since approval."""

    person = models.CharField(max_length=20, unique=True)
    fingerprint = models.TextField()
    approved_by = models.CharField(max_length=150)
    approved_at = models.DateTimeField(auto_now=True)


class MatchSettings(models.Model):
    """The one row of this organization's matching, trust and golden record settings (matching/settings.py)."""

    values = models.JSONField(default=dict)
    updated_by = models.CharField(max_length=150, blank=True)
    updated_at = models.DateTimeField(auto_now=True)


class GoldenRecord(models.Model):
    """One saved version of a person's golden record (matching/golden_store.py). A new version is saved only when
    what the record says changes (its fingerprint), so the versions are the record's history.

    Status of a version:
      draft       the newest version, not approved yet
      approved    the newest version, approved by a person as it stands
      stale       was approved, but a newer version replaced it: someone should check the new one
      superseded  an older draft that a newer version replaced
      retired     the person no longer exists (their records were regrouped or removed)
    """

    DRAFT, APPROVED, STALE, SUPERSEDED, RETIRED = "draft", "approved", "stale", "superseded", "retired"
    STATUS_CHOICES = [(DRAFT, "Draft"), (APPROVED, "Approved"), (STALE, "Changed since approval"),
                      (SUPERSEDED, "Replaced"), (RETIRED, "Retired")]

    person = models.CharField(max_length=20, db_index=True)  # e.g. "C-10001", as on Profile.person
    version = models.PositiveIntegerField()
    status = models.CharField(max_length=12, choices=STATUS_CHOICES, default=DRAFT, db_index=True)
    fingerprint = models.TextField()
    conflicts = models.PositiveSmallIntegerField(default=0)  # fields whose sources hold a differing identity detail
    # Data quality per dimension (completeness, validity, accuracy, consistency, uniqueness, integrity): filled later.
    dq = models.JSONField(default=dict)
    built_at = models.DateTimeField(auto_now_add=True)
    approved_by = models.CharField(max_length=150, blank=True)
    approved_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["person", "-version"]
        constraints = [models.UniqueConstraint(fields=["person", "version"], name="one_golden_version_per_person")]

    def __str__(self):
        return f"{self.person} v{self.version} ({self.status})"


class GoldenValue(models.Model):
    """One field of one golden record version: the chosen value, the record it came from, the rule that chose it
    and why, and every other value with why it was not chosen."""

    record = models.ForeignKey(GoldenRecord, on_delete=models.CASCADE, related_name="items")
    field = models.CharField(max_length=20)
    position = models.PositiveSmallIntegerField(default=0)  # display order
    label = models.CharField(max_length=60)
    value = models.TextField(blank=True)  # as shown on screens: PAN and Aadhaar stay masked
    # The winning record. Kept as source and key too, so the history still reads after the record is gone.
    profile = models.ForeignKey(Profile, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    source_name = models.CharField(max_length=100, blank=True)
    source_key = models.CharField(max_length=200, blank=True)
    rule = models.CharField(max_length=40)
    why = models.TextField(blank=True)
    conflict = models.BooleanField(default=False)
    others = models.JSONField(default=list)  # [{profile, source, key, value, why, same}]
    correction = models.ForeignKey("PersonCorrection", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")

    class Meta:
        ordering = ["record", "position"]
        constraints = [models.UniqueConstraint(fields=["record", "field"], name="one_value_per_golden_field")]

    def __str__(self):
        return f"{self.record} {self.field}={self.value}"


class PersonCorrection(models.Model):
    """A person's fix to one field of one customer's golden record, backed by evidence.

    Maker-checker: one person proposes, a different person approves or rejects (stewardship/services.py). An approved
    correction wins over every source in the golden record until a newer approved correction replaces it.
    PAN and CKYC are stored encrypted; screens only ever see them masked.
    """

    PENDING, APPROVED, REJECTED = "pending", "approved", "rejected"
    STATUS_CHOICES = [(PENDING, "Pending"), (APPROVED, "Approved"), (REJECTED, "Rejected")]

    person = models.CharField(max_length=20, db_index=True)  # the customer ID, e.g. "C-10001"
    field = models.CharField(max_length=20)
    value = models.TextField()  # cleaned; PAN and CKYC encrypted
    previous_value = models.TextField(blank=True)  # the golden value when the fix was proposed, as shown (masked)
    evidence_ref = models.CharField(max_length=120)  # e.g. "KYC form #4471" or "call recording 2026-10-09"
    reason = models.TextField()
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default=PENDING, db_index=True)
    proposed_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    proposed_by_name = models.CharField(max_length=150)
    proposed_at = models.DateTimeField(auto_now_add=True)
    decided_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="+")
    decided_by_name = models.CharField(max_length=150, blank=True)
    decided_at = models.DateTimeField(null=True, blank=True)
    decision_note = models.TextField(blank=True)

    class Meta:
        ordering = ["-proposed_at", "-id"]

    def __str__(self):
        return f"{self.person} {self.field} ({self.status})"


class MatchJob(models.Model):
    """One matching run started from a screen (matching/jobs.py). Matching takes minutes on a large bank, longer
    than a web request may wait, so it runs in the background and the screen asks how it is going."""

    RUNNING, DONE, FAILED = "running", "done", "failed"
    STATUS_CHOICES = [(RUNNING, "Running"), (DONE, "Done"), (FAILED, "Failed")]

    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default=RUNNING, db_index=True)
    reason = models.CharField(max_length=20)  # "run" (Run matching) or "settings" (settings saved)
    started_by = models.CharField(max_length=150, blank=True)
    started_at = models.DateTimeField(auto_now_add=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    summary = models.JSONField(default=dict, blank=True)  # what matching found, as service.run returns it
    error = models.TextField(blank=True)  # a short message for the screen when it failed

    class Meta:
        ordering = ["-started_at"]
