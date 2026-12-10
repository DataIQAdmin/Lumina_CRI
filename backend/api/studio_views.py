"""Studio: the administrator's workspace. Tenant > Page access decides which menu pages each role can open."""

from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.response import Response

from accounts.models import RolePageAccess
from django.contrib.auth.models import User

from accounts.pages import EDITABLE_ROLES, PAGE_INFO, PAGES, role_can_open, role_pages
from accounts.roles import role_of
from accounts.roles import LABELS
from audit.models import AuditEvent
from audit.services import record

from .permissions import HasRole, requires


def _json():
    counts = {}
    for user in User.objects.filter(is_active=True).prefetch_related("groups"):
        counts[role_of(user)] = counts.get(role_of(user), 0) + 1
    return {
        "pages": [{"key": k, "label": label, "needs": need} for k, (label, need) in PAGE_INFO.items()],
        "roles": [
            {
                "role": r,
                "label": LABELS[r],
                "pages": role_pages(r),
                "users": counts.get(r, 0),
                # Pages this role's capabilities let it open; a tick on any other page does nothing.
                "allowed": [k for k in PAGES if role_can_open(r, k)],
            }
            for r in EDITABLE_ROLES
        ],
    }


@api_view(["GET", "PUT"])
@permission_classes([HasRole, requires("manage_users")])
def page_access(request):
    """GET the page list and each role's pages. PUT {role, pages: [keys] | null} (null = every page)."""
    if request.method == "GET":
        return Response(_json())
    role, pages = request.data.get("role"), request.data.get("pages")
    if role not in EDITABLE_ROLES:
        return Response({"detail": "Unknown role, or a role that cannot be limited."}, status=status.HTTP_400_BAD_REQUEST)
    if pages is None:
        RolePageAccess.objects.filter(role=role).delete()
    else:
        if not isinstance(pages, list) or any(p not in PAGES for p in pages):
            return Response({"detail": "Pages must be a list of known page keys."}, status=status.HTTP_400_BAD_REQUEST)
        if not pages:
            return Response({"detail": "Leave at least one page on."}, status=status.HTTP_400_BAD_REQUEST)
        RolePageAccess.objects.update_or_create(role=role, defaults={"pages": pages, "updated_by": request.user.username})
    record(request, AuditEvent.SETTINGS_CHANGED, target=f"page-access:{role}", pages=pages)
    return Response(_json())
