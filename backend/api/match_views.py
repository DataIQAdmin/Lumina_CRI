"""Matching API (matching/service.py): run matching, see the summary and the pairs, decide the uncertain ones.

Stewards, compliance and admins see matches; stewards and admins run matching and decide.
"""

from django.db.models import Q
from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.response import Response

from accounts.roles import can
from audit.models import AuditEvent
from audit.services import record
from matching import jobs, service
from matching import golden_store
from matching.settings import SettingsError, current, clean as clean_settings, GOLDEN_FIELDS, GOLDEN_LABELS, RULES
from matching.models import GoldenRecord, GoldenValue, MatchPair, MatchRun, PersonCorrection, Profile
from matching.score import LABELS as MATCH_LABELS
from matching.trust import person_score

from .permissions import HasRole, requires

PAGE = 20
VIEW = [HasRole, requires("view_matches")]


def _side(p):
    return {"id": p.id, "source": p.source.name, "source_code": p.source.code, "key": p.key,
            "name": p.values.get("name", ""), "person": p.person}


def _pair(p, full=False):
    out = {"id": p.id, "score": p.score, "status": p.status, "conflicts": p.conflicts, "a": _side(p.a), "b": _side(p.b),
           "same": [r["label"] for r in p.points if r["result"] == "same"], "decided_by": p.decided_by,
           "decided_at": p.decided_at}
    if full:
        out["points"] = p.points
        out["a"]["updated_at"] = p.a.updated_at
        out["b"]["updated_at"] = p.b.updated_at
    return out


@api_view(["GET"])
@permission_classes(VIEW)
def summary(request):
    """GET /api/match/  What the last matching run found, and the scoring rules."""
    last = MatchRun.objects.first()
    settings = current()
    # Sources switched on but with no field mapping: matching cannot read them, so their customers are missing.
    from sources.models import Source

    unmapped = Source.objects.filter(enabled=True, field_maps__isnull=True).order_by("name")
    return Response({"summary": service.summarize(), "ran_at": last.ran_at if last else None,
                     "unmapped": [{"code": x.code, "name": x.name} for x in unmapped],
                     "ran_by": last.ran_by if last else "", "points": settings["points"], "auto": settings["auto"],
                     "review": settings["review"],
                     "can_run": can(request.user, "manage_sources"), "can_decide": can(request.user, "decide_matches")})


def _audit_when_done(request, action, target, **extra):
    """An after() for jobs.start: the audit event, written when matching is done (the request is long gone)."""
    from accounts.roles import role_of
    from audit.services import _client_ip

    user, ip = request.user, _client_ip(request)

    def after(summary):
        detail = {**{k: v for k, v in summary.items() if k != "per_source"}, **extra}
        AuditEvent.objects.create(actor=user, actor_name=user.get_username(), role=role_of(user) or "",
                                  action=action, target=target, detail=detail, ip=ip)
    return after


def _job_response(job, started, **extra):
    """The job, and what matching found once it is done (at once when matching does not run in the background)."""
    body = {**(job.summary if job.status == job.DONE else {}), **extra, "job": jobs.as_json(job), "started": started}
    return Response(body, status=status.HTTP_200_OK if job.status != job.RUNNING else status.HTTP_202_ACCEPTED)


@api_view(["POST"])
@permission_classes([HasRole, requires("manage_sources")])
def run(request):
    """POST /api/match/run/  Rebuild profiles from every source's clean rows and match them again, in the
    background (matching/jobs.py): 202 with the job while it runs; GET /api/match/job/ says when it is done.
    Already running: the running job, started false."""
    job, started = jobs.start(request.user.username, "run",
                              after=_audit_when_done(request, AuditEvent.SYNC_SOURCE, "matching"))
    return _job_response(job, started)


@api_view(["GET"])
@permission_classes([HasRole])
def job(request):
    """GET /api/match/job/  The newest matching job: running, done (with what matching found) or failed."""
    return Response({"job": jobs.as_json(jobs.running() or jobs.latest())})


@api_view(["GET"])
@permission_classes(VIEW)
def pairs(request):
    """GET /api/match/pairs/?show=matched|review|conflicts|rejected&q=&page=1  Pairs, highest score first."""
    show = request.query_params.get("show", "review")
    found = MatchPair.objects.select_related("a__source", "b__source")
    if show == "matched":
        found = found.filter(status__in=[MatchPair.MATCHED, MatchPair.CONFIRMED])
    elif show == "conflicts":
        found = found.filter(status=MatchPair.REVIEW).exclude(conflicts=[])
    elif show == "rejected":
        found = found.filter(status=MatchPair.REJECTED)
    else:
        found = found.filter(status=MatchPair.REVIEW, conflicts=[])
    q = request.query_params.get("q", "").strip()
    if q:
        found = found.filter(Q(a__key__icontains=q) | Q(b__key__icontains=q) | Q(a__values__name__icontains=q)
                             | Q(b__values__name__icontains=q))
    try:
        page = max(int(request.query_params.get("page", 1)), 1)
    except ValueError:
        page = 1
    total = found.count()
    return Response({"count": total, "page": page, "page_size": PAGE,
                     "results": [_pair(p) for p in found[(page - 1) * PAGE: page * PAGE]]})


@api_view(["GET"])
@permission_classes(VIEW)
def pair(request, pk):
    """GET /api/match/pairs/<id>/  One pair with every field side by side and the points behind its score."""
    found = MatchPair.objects.select_related("a__source", "b__source").filter(pk=pk).first()
    if found is None:
        return Response({"detail": "No such pair."}, status=status.HTTP_404_NOT_FOUND)
    return Response(_pair(found, full=True))


@api_view(["POST"])
@permission_classes([HasRole, requires("decide_matches")])
def decide(request, pk):
    """POST /api/match/pairs/<id>/decide/  {same: true|false}  A person's decision; kept across runs."""
    found = MatchPair.objects.select_related("a__source", "b__source").filter(pk=pk).first()
    if found is None:
        return Response({"detail": "No such pair."}, status=status.HTTP_404_NOT_FOUND)
    same = request.data.get("same")
    if not isinstance(same, bool):
        return Response({"detail": "Say whether they are the same person."}, status=status.HTTP_400_BAD_REQUEST)
    service.decide(found, same, request.user.username)
    record(request, AuditEvent.MERGE if same else AuditEvent.KEEP_APART, target=f"match {found.id}",
           a=str(found.a), b=str(found.b), score=found.score)
    return Response(_pair(found, full=True))


# ---------------- trust scores of people ----------------

def _people():
    """{person: [profiles]} with their sources. Only what the list and export show is read (person, key, trust,
    band, holds, the name and the source name): full profiles carry large JSON columns and take seconds to load."""
    from types import SimpleNamespace

    from django.db.models.fields.json import KeyTextTransform

    out = {}
    found = (Profile.objects.annotate(name=KeyTextTransform("name", "values")).order_by("person", "-trust")
             .values_list("person", "key", "trust", "band", "holds", "name", "source__name"))
    for person, key, trust, band, holds, name, source in found:
        out.setdefault(person, []).append(SimpleNamespace(
            key=key, trust=trust, band=band, holds=holds or [], values={"name": name or ""},
            source=SimpleNamespace(name=source)))
    return out


def _person(person, profiles, pii, bands=None):
    score, band, holds = person_score(profiles, bands)
    named = next((p.values.get("name") for p in profiles if p.values.get("name")), "")
    return {"person": person, "name": named, "score": score, "band": band, "holds": holds,
            "sources": [{"source": p.source.name, "key": p.key, "score": p.trust, "band": p.band} for p in profiles]}


@api_view(["GET"])
@permission_classes([HasRole])
def people(request):
    """GET /api/people/?band=High|Good|Review|Low&q=&dim=&below=&page=1  Every person with their trust score and the
    data quality of their golden record, lowest score first. dim (a quality dimension or "overall") with below
    keeps those scoring under it; below defaults to the setting quality_min."""
    groups = _people()
    settings = current()
    everyone = [_person(k, v, True, settings["bands"]) for k, v in groups.items()]
    newest = {}
    for r in GoldenRecord.objects.filter(person__in=groups).only("person", "version", "status", "dq").order_by("person", "-version"):
        newest.setdefault(r.person, r)
    from matching.quality import DIMENSIONS

    for x in everyone:
        x["approved"] = getattr(newest.get(x["person"]), "status", "") == GoldenRecord.APPROVED
        dq = getattr(newest.get(x["person"]), "dq", None) or {}
        x["quality"] = dq.get("overall")
        x["dq"] = {d: dq.get(d) for d in DIMENSIONS}
    bands = {b: sum(1 for x in everyone if x["band"] == b) for b in ("High", "Good", "Review", "Low")}
    band = request.query_params.get("band", "")
    q = request.query_params.get("q", "").strip().lower()
    # ?dim=accuracy&below=70: only people whose golden record scores below 70 on that dimension
    dim = request.query_params.get("dim", "")
    dim = dim if dim in DIMENSIONS or dim == "overall" else ""
    try:
        below = int(request.query_params.get("below", "")) if dim else None
    except ValueError:
        below = None
    below = settings["quality_min"] if dim and below is None else below

    def low(x):
        value = x["quality"] if dim == "overall" else x["dq"].get(dim)
        return value is not None and value < below

    shown = [x for x in everyone if (not band or x["band"] == band) and (not dim or low(x))
             and (not q or q in x["name"].lower() or any(q in s["key"].lower() for s in x["sources"]))]
    shown.sort(key=lambda x: (x["score"] if x["score"] is not None else -1, x["name"]))
    try:
        page = max(int(request.query_params.get("page", 1)), 1)
    except ValueError:
        page = 1
    return Response({"bands": bands, "count": len(shown), "weights": settings["weights"], "limits": settings["bands"], "page": page, "page_size": PAGE,
                     "quality_min": settings["quality_min"],
                     "average": round(sum(x["score"] or 0 for x in everyone) / len(everyone)) if everyone else None,
                     "results": shown[(page - 1) * PAGE: page * PAGE]})


def _record(p, pii):
    return {"id": p.id, "source": p.source.name, "key": p.key, "trust": p.trust, "band": p.band, "parts": p.parts,
            "holds": p.holds, "rows": p.rows, "updated_at": p.updated_at,
            "values": p.values if pii else {"name": p.values.get("name", "")}}


def _golden_json(record, pii):
    """The saved golden record, field by field, as the screens show it."""
    hide = lambda field, value: value if pii or field == "name" else "Hidden"  # noqa: E731
    side = lambda o: {"id": o["profile"], "source": o["source"], "key": o["key"]}  # noqa: E731
    return [{"field": v.field, "label": v.label, "rule": v.rule, "value": hide(v.field, v.value) if v.value else "",
             "record": {"id": v.profile_id, "source": v.source_name, "key": v.source_key} if v.source_key else None,
             "why": v.why, "conflict": v.conflict,
             "others": [{"record": side(o), "value": hide(v.field, o["value"]), "why": o["why"], "same": o["same"]}
                        for o in v.others]} for v in record.items.all()]


def _versions(person):
    """Every saved version, newest first, with the fields that changed from the version before it."""
    from matching.models import GoldenValue

    records = list(GoldenRecord.objects.filter(person=person).order_by("version"))
    values = {}
    for record_id, field, label, value in GoldenValue.objects.filter(record__in=records).values_list(
            "record_id", "field", "label", "value"):
        values.setdefault(record_id, {})[field] = (label, value)
    out, before = [], None
    for r in records:
        now = values.get(r.id, {})
        changed = [] if before is None else [now.get(f, before.get(f))[0] for f in sorted(set(now) | set(before))
                                             if (now.get(f) or ("", ""))[1] != (before.get(f) or ("", ""))[1]]
        out.append({"version": r.version, "status": r.status, "built_at": r.built_at, "approved_by": r.approved_by,
                    "approved_at": r.approved_at, "changed": changed, "quality": (r.dq or {}).get("overall")})
        before = now
    return out[::-1]


def _approval(person, newest):
    """{by, at, current} of the last approval of this person's golden record; current: it still says the same."""
    if newest.status == GoldenRecord.APPROVED:
        return {"by": newest.approved_by, "at": newest.approved_at, "current": True}
    last = GoldenRecord.objects.filter(person=person).exclude(approved_by="").order_by("-version").first()
    return {"by": last.approved_by, "at": last.approved_at, "current": False} if last else None


@api_view(["GET"])
@permission_classes([HasRole])
def person(request, person):
    """GET /api/people/<person>/  One person: the golden record field by field (chosen value, source, why, and the
    values not chosen with why), their trust score, and each record with the five rules."""
    found = list(Profile.objects.select_related("source").filter(person=person).order_by("-trust"))
    if not found:
        return Response({"detail": "No such person."}, status=status.HTTP_404_NOT_FOUND)
    pii = can(request.user, "view_pii")
    settings = current()
    newest = golden_store.latest(person)
    if newest is None or newest.status == GoldenRecord.RETIRED:  # saved before golden records were kept
        newest, _ = golden_store.save_person(person, found, settings)
    out = _person(person, found, pii, settings["bands"])
    out["weights"] = settings["weights"]
    out["records"] = [_record(p, pii) for p in found]
    out["golden"] = _golden_json(newest, pii)
    out["version"] = newest.version
    out["status"] = newest.status
    out["dq"] = newest.dq  # the six data quality dimensions, 0-100 (matching/quality.py)
    out["versions"] = _versions(person)
    out["approval"] = _approval(person, newest)
    out["compliance"] = _compliance(person, request.user)
    out["can_decide"] = can(request.user, "decide_matches")
    return Response(out)


@api_view(["POST"])
@permission_classes([HasRole, requires("decide_matches")])
def approve(request, person):
    """POST /api/people/<person>/approve/  Approve the golden record as it stands now."""
    found = list(Profile.objects.select_related("source").filter(person=person))
    if not found:
        return Response({"detail": "No such person."}, status=status.HTTP_404_NOT_FOUND)
    golden_store.save_person(person, found)  # approve what the record says now
    try:
        approved = golden_store.approve(person, request.user.username)
    except golden_store.ApprovalError as exc:
        return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
    record(request, AuditEvent.MERGE, target=f"golden {person}", approved=True, version=approved.version)
    return Response({"approved": True})


@api_view(["POST"])
@permission_classes([HasRole, requires("decide_matches")])
def keep_apart(request, person):
    """POST /api/people/<person>/keep-apart/  {record: id}  Take one record out of this person."""
    found = Profile.objects.filter(person=person, id=request.data.get("record")).first()
    if found is None:
        return Response({"detail": "That record is not part of this person."}, status=status.HTTP_404_NOT_FOUND)
    if not Profile.objects.filter(person=person).exclude(id=found.id).exists():
        return Response({"detail": "This person has only that record."}, status=status.HTTP_400_BAD_REQUEST)
    others = list(Profile.objects.filter(person=person).exclude(id=found.id).values_list("id", flat=True))
    count = service.keep_apart(found, request.user.username)
    record(request, AuditEvent.KEEP_APART, target=f"golden {person}", record=str(found), links=count)
    stays = Profile.objects.filter(id__in=others).values_list("person", flat=True).first()
    return Response({"moved_to": found.person, "stays": stays, "links": count})


@api_view(["GET", "PUT"])
@permission_classes([HasRole])
def settings_view(request):
    """GET /api/settings/matching/  Matching, trust score and golden record settings, with the defaults.
    PUT  the same shape: checked, saved, and matching runs again so everything follows them."""
    from matching.models import MatchSettings
    from matching.settings import DEFAULTS
    from sources.models import Source

    if request.method == "PUT":
        if not can(request.user, "manage_settings"):
            return Response({"detail": "Only administrators change these settings."}, status=status.HTTP_403_FORBIDDEN)
        try:
            values = clean_settings(request.data)
        except SettingsError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        MatchSettings.objects.update_or_create(pk=1, defaults={"values": values, "updated_by": request.user.username})
        record(request, AuditEvent.SETTINGS_CHANGED, target="matching settings", **values)
        # Matching runs again in the background so every score and golden record follows the new settings. If a
        # run is already going, it read the old settings: the screen offers to run again once it is done.
        job, started = jobs.start(request.user.username, "settings")
        return Response({"settings": values, "summary": job.summary if job.status == job.DONE else None,
                         "job": jobs.as_json(job), "started": started})
    saved = MatchSettings.objects.filter(pk=1).first()
    settings = current()
    order = settings["source_order"]
    sources = sorted(Source.objects.filter(enabled=True), key=lambda x: (order.index(x.code) if x.code in order else len(order),
                                                                         -float(x.trust), x.name))
    return Response({"settings": settings, "defaults": DEFAULTS, "rules": RULES,
                     "sources": [{"code": x.code, "name": x.name} for x in sources],
                     "golden_fields": [{"key": f, "label": GOLDEN_LABELS[f]} for f in GOLDEN_FIELDS],
                     "match_fields": [{"key": f, "label": MATCH_LABELS[f]} for f in DEFAULTS["points"]],
                     "updated_by": saved.updated_by if saved else "", "updated_at": saved.updated_at if saved else None,
                     "can_edit": can(request.user, "manage_settings")})


def _correction_json(c):
    from security.fields import display

    return {"id": c.id, "person": c.person, "field": c.field, "value": display(c.field, c.value),
            "previous_value": c.previous_value, "evidence_ref": c.evidence_ref, "reason": c.reason, "status": c.status,
            "proposed_by": c.proposed_by_name, "proposed_at": c.proposed_at, "decided_by": c.decided_by_name,
            "decided_at": c.decided_at, "decision_note": c.decision_note}


@api_view(["GET", "POST"])
@permission_classes([HasRole])
def corrections(request, person):
    """GET  /api/people/<person>/corrections/  Every proposed fix to this customer's golden record, newest first.
    POST {field, value, evidence_ref, reason}  Propose a fix; a different person approves or rejects it."""
    from stewardship.services import CorrectionError, propose_for_person

    if request.method == "GET":
        return Response([_correction_json(c) for c in PersonCorrection.objects.filter(person=person)])
    if not can(request.user, "propose_corrections"):
        return Response({"detail": "Your role cannot propose corrections."}, status=status.HTTP_403_FORBIDDEN)
    try:
        c = propose_for_person(person, request.data.get("field"), request.data.get("value"),
                               request.data.get("evidence_ref"), request.data.get("reason"), request.user)
    except CorrectionError as exc:
        return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
    record(request, AuditEvent.CORRECTION_PROPOSED, target=person, field=c.field, evidence=c.evidence_ref,
           correction=c.id)
    return Response(_correction_json(c), status=status.HTTP_201_CREATED)


@api_view(["POST"])
@permission_classes([HasRole, requires("approve_corrections")])
def decide_correction(request, pk, approve):
    """POST /api/people/corrections/<id>/approve/ or /reject/ {note}  Never your own (maker-checker)."""
    from stewardship.services import CorrectionError, decide_for_person

    found = PersonCorrection.objects.filter(pk=pk).first()
    if found is None:
        return Response({"detail": "No such correction."}, status=status.HTTP_404_NOT_FOUND)
    try:
        c = decide_for_person(found, approve, request.user, request.data.get("note", ""))
    except CorrectionError as exc:
        return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
    record(request, AuditEvent.CORRECTION_APPROVED if approve else AuditEvent.CORRECTION_REJECTED, target=c.person,
           field=c.field, correction=c.id, proposed_by=c.proposed_by_name)
    return Response(_correction_json(c))


def _found(person):
    return Profile.objects.filter(person=person).exists()


@api_view(["GET", "POST"])
@permission_classes([HasRole])
def person_interactions(request, person):
    """GET  /api/people/<person>/interactions/  newest first (50)
    POST /api/people/<person>/interactions/  {channel, kind, summary, outcome, inbound?, follow_up_on?}"""
    from interactions.models import Interaction
    from interactions.services import InteractionError, log_interaction

    from .interaction_views import interaction_json

    if not _found(person):
        return Response({"detail": "No such person."}, status=status.HTTP_404_NOT_FOUND)
    if request.method == "GET":
        return Response([interaction_json(i) for i in Interaction.objects.filter(person=person)[:50]])
    d = request.data
    try:
        item = log_interaction(person, request.user, d.get("channel"), d.get("kind"), d.get("summary"),
                               d.get("outcome"), inbound=d.get("inbound", True), follow_up_on=d.get("follow_up_on"))
    except InteractionError as exc:
        return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
    record(request, AuditEvent.INTERACTION_LOGGED, target=person, channel=item.channel, kind=item.kind,
           outcome=item.outcome, interaction=item.id)
    return Response(interaction_json(item), status=status.HTTP_201_CREATED)


@api_view(["GET"])
@permission_classes([HasRole])
def person_briefing(request, person):
    """GET /api/people/<person>/briefing/  What to know before speaking to this customer."""
    from interactions.briefing import PersonSubject, build_briefing

    if not _found(person):
        return Response({"detail": "No such person."}, status=status.HTTP_404_NOT_FOUND)
    return Response(build_briefing(PersonSubject(person), request.user))


def _compliance(person, user):
    """KYC status and consent of a person, found by their golden PAN. AML risk only for compliance roles."""
    from compliance.services import current_consents, kyc_for, today
    from matching.golden_store import pan_hash_of

    pan = pan_hash_of(person)
    kyc = kyc_for(pan)
    out = {"has_pan": bool(pan), "kyc": None,
           "consents": {p: ({"status": c.status, "channel": c.channel, "at": c.recorded_at} if c else None)
                        for p, c in current_consents(pan).items()}}
    if kyc:
        out["kyc"] = {"status": kyc.status(today()), "last_kyc": kyc.last_kyc, "re_kyc_due": kyc.re_kyc_due}
        if can(user, "view_compliance"):
            out["kyc"].update(risk=kyc.risk, risk_reason=kyc.risk_reason, pep=kyc.pep, sanctions=kyc.sanctions)
    return out


@api_view(["POST"])
@permission_classes([HasRole, requires("record_consent")])
def person_consent(request, person):
    """POST /api/people/<person>/consent/  {purpose, status, channel, note}  Linked to the customer by their PAN."""
    from compliance.services import ConsentError, record_consent
    from matching.golden_store import pan_hash_of

    if not _found(person):
        return Response({"detail": "No such person."}, status=status.HTTP_404_NOT_FOUND)
    try:
        c = record_consent(pan_hash_of(person), request.data.get("purpose"), request.data.get("status"),
                           request.data.get("channel"), request.data.get("note"), request.user.get_username())
    except ConsentError as exc:
        return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
    record(request, AuditEvent.CONSENT, target=person, purpose=c.purpose, status=c.status, channel=c.channel)
    return Response({"purpose": c.purpose, "status": c.status}, status=status.HTTP_201_CREATED)


@api_view(["POST"])
@permission_classes([HasRole, requires("reveal_identity")])
def person_reveal(request, person):
    """POST /api/people/<person>/reveal/  {field: "pan" | "ckyc", reason}
    Returns the full number once. The reason, who asked and when are written to the audit log."""
    field = request.data.get("field")
    reason = str(request.data.get("reason", "")).strip()
    if field not in ("pan", "ckyc"):
        return Response({"detail": "Only PAN and CKYC number can be revealed."}, status=status.HTTP_400_BAD_REQUEST)
    if len(reason) < 5:
        return Response({"detail": "Give a reason for viewing the full number."}, status=status.HTTP_400_BAD_REQUEST)
    value = golden_store.reveal_value(person, field)
    if not value:
        return Response({"detail": "No value on file."}, status=status.HTTP_404_NOT_FOUND)
    record(request, AuditEvent.REVEAL, target=person, field=field, reason=reason)
    return Response({"field": field, "value": value})


@api_view(["GET"])
@permission_classes([HasRole, requires("export")])
def people_export(request):
    """GET /api/people/export/?band=&q=  CSV of the people list: IDs, names, scores and sources, no contact data."""
    import csv

    from django.http import HttpResponse
    from django.utils import timezone

    groups = _people()
    settings = current()
    everyone = [_person(k, v, True, settings["bands"]) for k, v in groups.items()]
    band = request.query_params.get("band", "")
    q = request.query_params.get("q", "").strip().lower()
    shown = [x for x in everyone if (not band or x["band"] == band) and (not q or q in x["name"].lower())]
    shown.sort(key=lambda x: x["person"])
    response = HttpResponse(content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="lumina-customers-{timezone.localdate()}.csv"'
    response.write("﻿")  # lets Excel open the file as UTF-8
    writer = csv.writer(response)
    writer.writerow(["Customer ID", "Name", "Trust score", "Band", "Sources", "Held for review"])
    def cell(value):  # a spreadsheet runs a cell starting with = + - @ as a formula: open it as plain text
        text = "" if value is None else str(value)
        return "'" + text if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text

    for x in shown:
        writer.writerow([cell(v) for v in [x["person"], x["name"], x["score"], x["band"],
                                           "; ".join(s["source"] for s in x["sources"]), "; ".join(x["holds"])]])
    record(request, AuditEvent.EXPORT, target="customers", rows=len(shown), filters=dict(request.query_params))
    return response


@api_view(["GET"])
@permission_classes(VIEW)
def review_queue(request):
    """GET /api/people/review/?reason=conflict|quality|correction
    The steward's work queue: golden records a person must look at before they count. A record is here while it
    is not approved and a field has a conflict or a data quality dimension scores below the setting quality_min;
    or while a proposed correction waits for a second person. Conflicts first, then the lowest quality."""
    from matching.golden_store import LIVE
    from matching.quality import DIMENSIONS

    floor = current()["quality_min"]
    pending = {}
    for c in PersonCorrection.objects.filter(status=PersonCorrection.PENDING):
        pending.setdefault(c.person, []).append(c)
    newest = {}
    for r in GoldenRecord.objects.order_by("person", "-version").only("id", "person", "version", "status", "conflicts",
                                                                      "dq"):
        newest.setdefault(r.person, r)
    found = []
    for person, r in newest.items():
        if r.status not in LIVE:
            continue
        open_record = r.status != GoldenRecord.APPROVED
        low = [d for d in DIMENSIONS if open_record and (r.dq or {}).get(d) is not None and r.dq[d] < floor]
        conflict = open_record and r.conflicts > 0
        fixes = pending.get(person, [])
        if conflict or low or fixes:
            found.append((person, r, low, conflict, fixes))
    # Names and conflicting fields of every record in the queue in two queries, not two per record.
    ids = [r.id for _, r, _, _, _ in found]
    names = dict(GoldenValue.objects.filter(record_id__in=ids, field="name").values_list("record_id", "value"))
    clashes = {}
    for record_id, label in GoldenValue.objects.filter(record_id__in=ids, conflict=True).order_by(
            "record_id", "position").values_list("record_id", "label"):
        clashes.setdefault(record_id, []).append(label)
    items = []
    for person, r, low, conflict, fixes in found:
        items.append({
            "person": person, "name": names.get(r.id) or "", "version": r.version, "status": r.status,
            "reasons": [x for x, on in (("conflict", conflict), ("quality", bool(low)), ("correction", bool(fixes))) if on],
            "conflicts": clashes.get(r.id, []) if conflict else [],
            "low": {d: r.dq[d] for d in low},
            "quality": (r.dq or {}).get("overall"),
            "corrections": [_correction_json(c) for c in fixes],
        })
    counts = {k: sum(1 for x in items if k in x["reasons"]) for k in ("conflict", "quality", "correction")}
    reason = request.query_params.get("reason", "")
    shown = [x for x in items if not reason or reason in x["reasons"]]
    shown.sort(key=lambda x: ("conflict" not in x["reasons"], x["quality"] if x["quality"] is not None else 101,
                              x["person"]))
    return Response({"quality_min": floor, "count": len(items), "counts": counts, "results": shown})


@api_view(["GET"])
@permission_classes([HasRole, requires("approve_corrections")])
def pending_corrections(request):
    """GET /api/people/corrections/  Every proposed fix waiting for a second person, oldest first."""
    found = PersonCorrection.objects.filter(status=PersonCorrection.PENDING).order_by("proposed_at", "id")
    return Response({"count": found.count(), "results": [_correction_json(c) for c in found]})


@api_view(["GET"])
@permission_classes([HasRole])
def quality_summary(request):
    """GET /api/people/quality/  The data quality dashboard: the average of each dimension across every live golden
    record, how many records fall below quality_min on each, and the fields that most often pull scores down.
    Counts and field names only: no customer data."""
    return Response(quality_data())


def quality_data():
    """The data quality dashboard's figures (see quality_summary). Also used by Lumina Assistant."""
    from collections import Counter

    from matching.golden_store import LIVE
    from matching.quality import DIMENSIONS
    from matching.settings import GOLDEN_LABELS

    floor = current()["quality_min"]
    newest = {}
    for r in GoldenRecord.objects.only("person", "version", "status", "dq").order_by("person", "-version"):
        newest.setdefault(r.person, r)
    live = [r.dq for r in newest.values() if r.status in LIVE and r.dq]
    out = {"records": len(live), "quality_min": floor, "dimensions": [], "fields": []}
    for d in [*DIMENSIONS, "overall"]:
        values = [x[d] for x in live if x.get(d) is not None]
        out["dimensions"].append({"key": d, "average": round(sum(values) / len(values)) if values else None,
                                  "scored": len(values), "below": sum(1 for v in values if v < floor)})
    worst = {k: Counter() for k in ("missing", "unconfirmed", "disagree", "conflicts")}
    for x in live:
        for k in worst:
            worst[k].update((x.get("detail") or {}).get(k) or [])
    fields = set().union(*worst.values()) if live else set()
    rows = [{"field": f, "label": GOLDEN_LABELS.get(f, f), **{k: worst[k][f] for k in worst}} for f in fields]
    rows.sort(key=lambda r: (-(r["missing"] + r["unconfirmed"] + r["disagree"] + r["conflicts"]), r["field"]))
    out["fields"] = rows[:10]
    return out
