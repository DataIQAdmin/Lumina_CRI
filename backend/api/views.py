"""HTTP endpoints. Views stay thin: they check input, call a module's service, and return JSON."""

from django.contrib.auth import authenticate, login, logout
from django.db.models import Count, Q
from django.views.decorators.csrf import ensure_csrf_cookie
from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action, api_view, permission_classes, throttle_classes
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response

from accounts.pages import pages_of
from accounts.lockout import locked_message, org_lock_minutes
from accounts.models import must_change_password
from accounts.roles import LABELS, capabilities_of, role_of
from audit.models import AuditEvent
from audit.services import record
from ingestion.sync import sync_source
from sources.models import Source

from .breakdown import breakdown as customer_breakdown
from .permissions import HasRole, requires
from .throttles import LoginThrottle
from .serializers import (
    AuditEventSerializer,
    SourceSerializer,
)


# ---------- Login ----------

@api_view(["GET"])
@permission_classes([AllowAny])
@ensure_csrf_cookie
def csrf(request):
    """Sets the csrftoken cookie. The React app calls this once before logging in."""
    return Response({"detail": "ok"})


@api_view(["POST"])
@permission_classes([AllowAny])
@throttle_classes([LoginThrottle])
def login_view(request):
    username = str(request.data.get("username", ""))[:150]
    minutes = org_lock_minutes(username)
    if minutes:
        record(request, AuditEvent.LOGIN_FAILED, username=username, reason="locked")
        return Response({"detail": locked_message(minutes)}, status=status.HTTP_429_TOO_MANY_REQUESTS)
    user = authenticate(request, username=username, password=request.data.get("password"))
    if user is None:
        record(request, AuditEvent.LOGIN_FAILED, username=username)
        return Response({"detail": "Wrong username or password."}, status=status.HTTP_400_BAD_REQUEST)
    login(request, user)
    record(request, AuditEvent.LOGIN, user=user)
    return Response(_user_json(user))


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def logout_view(request):
    record(request, AuditEvent.LOGOUT)
    logout(request)
    return Response(status=status.HTTP_204_NO_CONTENT)


@api_view(["GET"])
@permission_classes([IsAuthenticated])  # works without a role, so the screen can say "no role yet"
def me(request):
    return Response(_user_json(request.user))


def _user_json(user):
    role = role_of(user)
    return {
        "username": user.username,
        "name": user.get_full_name() or user.username,
        "is_staff": user.is_staff,
        "role": role,
        "role_label": LABELS.get(role, "No role"),
        "capabilities": capabilities_of(user),
        # Menu pages this role may open (Studio > Tenant), or None for every page.
        "pages": pages_of(user),
        "must_change_password": must_change_password(user),
    }


# ---------- Sources (connectors) ----------

class SourceViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, mixins.UpdateModelMixin,
                    viewsets.GenericViewSet):
    """GET /api/sources/, GET|PATCH /api/sources/<code>/, POST /api/sources/<code>/sync/"""

    serializer_class = SourceSerializer
    lookup_field = "code"
    queryset = Source.objects.annotate(record_count=Count("records", filter=Q(records__active=True))).order_by("-trust", "name")

    def get_permissions(self):
        # Everyone with a role may look at sources; only stewards and admins may change or sync them.
        if self.action in ("update", "partial_update", "sync"):
            return [HasRole(), requires("manage_sources")()]
        return [HasRole()]

    def perform_update(self, serializer):
        # Turning a source on or off, or changing its trust, changes scores on the next matching run.
        source = serializer.save()
        record(self.request, AuditEvent.UPDATE_SOURCE, target=f"source {source.code}",
               changes=dict(self.request.data))

    @action(detail=True, methods=["post"])
    def sync(self, request, code=None):
        source = self.get_object()
        try:
            synced = sync_source(source.code, started_by=request.user.get_username())
        except (ValueError, RuntimeError) as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        record(request, AuditEvent.SYNC_SOURCE, target=f"source {source.code}", fetched=synced.fetched)
        return Response({
            "fetched": synced.fetched,
            "created": synced.created,
            "updated": synced.updated,
            "accounts": synced.accounts,
            "retired": synced.retired,
        })


# ---------- Customers ----------

@api_view(["GET"])
@permission_classes([HasRole, requires("view_breakdown")])
def breakdown(request):
    """GET /api/customers/breakdown/?by=score|kyc|country|residency|risk|source|gender|age&<filters>
    How many customers (people matching built) fall in each group, after the filters. Counts only."""
    return Response(customer_breakdown(request.query_params, request.user))


# ---------- Audit log ----------

class AuditEventViewSet(viewsets.ReadOnlyModelViewSet):
    """GET /api/audit/?action=&search=  (compliance officers and admins only)"""

    serializer_class = AuditEventSerializer

    def get_permissions(self):
        return [HasRole(), requires("view_audit")()]

    def get_queryset(self):
        qs = AuditEvent.objects.all()
        action_filter = self.request.query_params.get("action")
        if action_filter:
            qs = qs.filter(action=action_filter)
        search = self.request.query_params.get("search", "").strip()
        if search:
            qs = qs.filter(Q(actor_name__icontains=search) | Q(target__icontains=search))
        return qs
