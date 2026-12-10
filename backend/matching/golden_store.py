"""Saving golden records (matching/golden.py builds them; this keeps them).

Each person's golden record is saved as a version. A new version is saved only when what the record says changes
(its fingerprint): running matching again over the same data adds nothing. When a new version replaces an approved
one, the approved one becomes "stale", so a person checks the new one before it counts as approved again.
A person who no longer exists (their records were regrouped or removed) has their last version retired.

Approvals made before golden records were saved (GoldenApproval) carry over: a person's first saved version is
approved if it says exactly what was approved.
"""

from collections import defaultdict

from django.db import transaction
from django.utils import timezone

from . import golden, quality
from .models import GoldenApproval, GoldenRecord, GoldenValue, PersonCorrection, Profile
from .settings import current

LIVE = (GoldenRecord.DRAFT, GoldenRecord.APPROVED)
AUTO = "auto-approve"  # approved_by of a golden record the auto_approve setting approved, not a person


class ApprovalError(ValueError):
    pass


def _side(r):
    return {"profile": r.id, "source": r.source.name, "key": r.key} if r else None


def _values(record, rows):
    out = []
    for i, x in enumerate(rows):
        chosen = x["record"]
        out.append(GoldenValue(
            record=record, field=x["field"], position=i, label=x["label"], value=x["value"] or "",
            profile_id=chosen.id if chosen else None, source_name=chosen.source.name if chosen else "",
            source_key=chosen.key if chosen else "", rule=x["rule"], why=x["why"], conflict=x["conflict"],
            correction=x.get("correction"),
            others=[{**_side(o["record"]), "value": o["value"], "why": o["why"], "same": o["same"]} for o in x["others"]]))
    return out


def approved_corrections(person):
    """{field: the newest approved correction} of a person."""
    out = {}
    for c in PersonCorrection.objects.filter(person=person, status=PersonCorrection.APPROVED).order_by("decided_at", "id"):
        out[c.field] = c
    return out


def pan_hash_of(person, profiles=None):
    """The fingerprint of the person's golden PAN (compliance keys KYC and consent by it), or "" when none."""
    from security import crypto
    from security.fields import reveal

    from . import normalize

    record = latest(person)
    value = record.items.filter(field="pan").first() if record and record.status in LIVE else None
    if value and value.correction_id:
        return normalize.identity(reveal("pan", value.correction.value))
    if value and value.profile_id:
        return Profile.objects.filter(id=value.profile_id).values_list("keys", flat=True).first().get("pan", "")
    profiles = profiles if profiles is not None else Profile.objects.filter(person=person)
    return next((p.keys["pan"] for p in profiles if p.keys.get("pan")), "")


def pan_hashes(profiles_by_person):
    """pan_hash_of for many people at once: {person: PAN fingerprint or ""} from {person: [their profiles]}.
    A few queries in all instead of a few per person (the customer breakdown reads every person)."""
    from security.fields import reveal

    from . import normalize

    newest = {}
    for r in GoldenRecord.objects.filter(person__in=list(profiles_by_person)).order_by("person", "-version"
                                                                                     ).values("id", "person", "status"):
        newest.setdefault(r["person"], r)
    live = {r["id"]: person for person, r in newest.items() if r["status"] in LIVE}
    pans = {live[v.record_id]: v
            for v in GoldenValue.objects.filter(record_id__in=list(live), field="pan").select_related("correction")}
    wanted = {v.profile_id for v in pans.values() if v.profile_id and not v.correction_id}
    keys = dict(Profile.objects.filter(id__in=wanted).values_list("id", "keys")) if wanted else {}

    out = {}
    for person, profiles in profiles_by_person.items():
        value = pans.get(person)
        if value and value.correction_id:
            out[person] = normalize.identity(reveal("pan", value.correction.value))
        elif value and value.profile_id:
            out[person] = (keys.get(value.profile_id) or {}).get("pan", "")
        else:
            out[person] = next((p.keys["pan"] for p in profiles if p.keys.get("pan")), "")
    return out


def reveal_value(person, field):
    """The full PAN or CKYC number of the person's golden record, or "" when none. From an approved correction, or
    from the encrypted copy of the source row the golden value came from (matching never keeps it readable)."""
    from ingestion.models import FieldMap, RawRow
    from security import crypto
    from security.fields import reveal

    record = latest(person)
    value = record.items.filter(field=field).first() if record and record.status in LIVE else None
    if value is None or not value.value:
        return ""
    if value.correction_id:
        return reveal(field, value.correction.value)
    profile = Profile.objects.filter(id=value.profile_id).first()
    table_name = profile.tables.get(field) if profile else None
    if not table_name:
        return ""
    columns = dict(FieldMap.objects.filter(source_id=profile.source_id, table=table_name).values_list("field", "column"))
    from ingestion.models import RawTable

    table = RawTable.objects.filter(source_id=profile.source_id, name=table_name).first()
    if table is None or columns.get("customer_id") not in table.columns or columns.get(field) not in table.columns:
        return ""
    at = table.columns.index(columns["customer_id"])
    for values, protected in RawRow.objects.filter(table=table).values_list("values", "protected"):
        if str(values[at]).strip() == profile.key and columns[field] in (protected or {}):
            return crypto.decrypt(protected[columns[field]][2])
    return ""


def latest(person):
    """The newest version of a person's golden record, or None."""
    return GoldenRecord.objects.filter(person=person).order_by("-version").first()


def save_person(person, profiles, settings=None, newest=..., corrections=None):
    """Save the person's golden record if it changed. Returns (newest version, whether a version was added).
    Its quality scores (matching/quality.py) are kept up to date on the newest version either way: a duplicate
    waiting for review or a held-back row changes them without changing what the record says."""
    rows = golden.build(profiles, settings or current(),
                        approved_corrections(person) if corrections is None else corrections)
    fingerprint = golden.fingerprint(rows)
    dq = quality.score(rows, profiles)
    newest = latest(person) if newest is ... else newest
    if newest and newest.fingerprint == fingerprint and newest.status in LIVE:
        if newest.dq != dq:
            newest.dq = dq
            newest.save(update_fields=["dq"])
        return newest, False
    if newest and newest.status in LIVE:
        newest.status = GoldenRecord.STALE if newest.status == GoldenRecord.APPROVED else GoldenRecord.SUPERSEDED
        newest.save(update_fields=["status"])
    record = GoldenRecord.objects.create(person=person, version=(newest.version + 1) if newest else 1,
                                         fingerprint=fingerprint, conflicts=sum(1 for x in rows if x["conflict"]),
                                         dq=dq)
    if newest is None:
        carried = GoldenApproval.objects.filter(person=person, fingerprint=fingerprint).first()
        if carried and not record.conflicts:
            record.status, record.approved_by, record.approved_at = (GoldenRecord.APPROVED, carried.approved_by,
                                                                     carried.approved_at)
            record.save(update_fields=["status", "approved_by", "approved_at"])
    GoldenValue.objects.bulk_create(_values(record, rows))
    return record, True


@transaction.atomic
def save_all(persons=None):
    """Save the golden record of every person (or only of these persons), and retire the people who are gone.
    Returns how many versions were added."""
    settings = current()
    found = Profile.objects.select_related("source").exclude(person="")
    if persons is not None:
        found = found.filter(person__in=set(persons))
    groups = defaultdict(list)
    for p in found:
        groups[p.person].append(p)
    # One query each for everyone's newest version and approved corrections, not one per person.
    newest = {}
    records = GoldenRecord.objects.order_by("person", "-version").distinct("person")
    for r in (records.filter(person__in=list(groups)) if persons is not None else records):
        newest[r.person] = r
    fixes = defaultdict(dict)
    approved = PersonCorrection.objects.filter(status=PersonCorrection.APPROVED).order_by("decided_at", "id")
    for c in (approved.filter(person__in=list(groups)) if persons is not None else approved):
        fixes[c.person][c.field] = c
    # Work out every change first, then write them in a few batches: one query per person is slow when each query is
    # a trip to the database server. Same outcome as save_person for each person.
    dq_changed, retired, fresh, rows_of = [], [], [], {}
    for person, profiles in groups.items():
        rows = golden.build(profiles, settings, fixes[person])
        fingerprint, dq, last = golden.fingerprint(rows), quality.score(rows, profiles), newest.get(person)
        if last and last.fingerprint == fingerprint and last.status in LIVE:
            if last.dq != dq:
                last.dq = dq
                dq_changed.append(last)
            continue
        if last and last.status in LIVE:
            last.status = GoldenRecord.STALE if last.status == GoldenRecord.APPROVED else GoldenRecord.SUPERSEDED
            retired.append(last)
        record = GoldenRecord(person=person, version=(last.version + 1) if last else 1, fingerprint=fingerprint,
                              conflicts=sum(1 for x in rows if x["conflict"]), dq=dq)
        fresh.append((record, last is None))
        rows_of[person] = rows
    firsts = {r.person: r.fingerprint for r, first in fresh if first}
    carried = {(a.person, a.fingerprint): a for a in GoldenApproval.objects.filter(person__in=list(firsts))}
    for record, first in fresh:
        approval = carried.get((record.person, record.fingerprint)) if first else None
        if approval and not record.conflicts:
            record.status, record.approved_by, record.approved_at = (GoldenRecord.APPROVED, approval.approved_by,
                                                                     approval.approved_at)
    GoldenRecord.objects.bulk_update(dq_changed, ["dq"], batch_size=1000)
    GoldenRecord.objects.bulk_update(retired, ["status"], batch_size=1000)
    made = GoldenRecord.objects.bulk_create([r for r, _ in fresh], batch_size=1000)
    GoldenValue.objects.bulk_create([v for r in made for v in _values(r, rows_of[r.person])], batch_size=2000)
    added = len(made)
    gone = GoldenRecord.objects.filter(status__in=LIVE).exclude(person__in=Profile.objects.values("person"))
    if persons is not None:
        gone = gone.filter(person__in=set(persons))
    gone.update(status=GoldenRecord.RETIRED)
    auto_approve(settings, persons)
    return added


def auto_approve(settings=None, persons=None):
    """With the auto_approve setting on, approve the drafts that need nobody's look (of every person, or only of
    these persons): no field in conflict, overall data quality at or above quality_min, no correction waiting and
    no possible duplicate waiting for review. Recorded in the audit log as one event. Returns the people approved."""
    from audit.models import AuditEvent

    from .models import MatchPair

    settings = settings or current()
    if not settings.get("auto_approve"):
        return []
    drafts = GoldenRecord.objects.filter(status=GoldenRecord.DRAFT, conflicts=0)
    if persons is not None:
        drafts = drafts.filter(person__in=set(persons))
    waiting = set(PersonCorrection.objects.filter(status=PersonCorrection.PENDING).values_list("person", flat=True))
    for a, b in MatchPair.objects.filter(status=MatchPair.REVIEW).values_list("a__person", "b__person"):
        waiting |= {a, b}
    floor = settings["quality_min"]
    chosen = [r for r in drafts.only("id", "person", "dq")
              if r.person not in waiting and (r.dq or {}).get("overall") is not None and r.dq["overall"] >= floor]
    if not chosen:
        return []
    now = timezone.now()
    GoldenRecord.objects.filter(id__in=[r.id for r in chosen]).update(
        status=GoldenRecord.APPROVED, approved_by=AUTO, approved_at=now)
    people = sorted(r.person for r in chosen)
    AuditEvent.objects.create(actor=None, actor_name="system", action=AuditEvent.MERGE, target="golden auto-approve",
                              detail={"approved": len(people), "quality_min": floor, "people": people})
    return people


@transaction.atomic
def approve(person, user):
    """Approve the newest version of a person's golden record. Refused while any field has a conflict."""
    record = latest(person)
    if record is None or record.status == GoldenRecord.RETIRED:
        raise LookupError(person)
    if record.conflicts:
        raise ApprovalError("Some identity details differ between sources. Settle them first: keep a record "
                            "apart, or fix the value at its source.")
    record.status, record.approved_by, record.approved_at = GoldenRecord.APPROVED, user, timezone.now()
    record.save(update_fields=["status", "approved_by", "approved_at"])
    return record
