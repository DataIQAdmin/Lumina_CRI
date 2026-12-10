"""Menu pages an administrator can switch on or off per role (Studio > Tenant > Page access)."""

from .roles import ADMIN, LABELS

# Menu pages a profile can switch on or off: page key -> (label, capability needed or None).
# Keys match the frontend paths without the leading slash. Studio pages (sources, rules, settings, audit…) are
# not here: Studio is for administrators only, and administrators always see everything.
PAGE_INFO = {
    "home": ("Home", None),
    "customers": ("Customers", None),
    "approvals": ("Review queue", "view_matches"),
    "data-quality": ("Data quality", None),
    "customers-data-visual": ("Customers data visual", "view_breakdown"),
}
PAGES = {k: label for k, (label, _) in PAGE_INFO.items()}


def role_can_open(role, key):
    """Whether the role's capabilities let it open the page at all (whatever the profile ticks)."""
    from .roles import CAPABILITIES

    need = PAGE_INFO[key][1]
    return need is None or role in CAPABILITIES[need]


# Roles an administrator can limit. Administrators always see every page, so they cannot lock themselves out.
EDITABLE_ROLES = [r for r in LABELS if r != ADMIN]


def role_pages(role, rows=None):
    """Page keys this role (profile) may open, or None for every page.
    rows: optional {role: pages} already read, to avoid one query per user in lists."""
    from .models import RolePageAccess

    if role is None or role == ADMIN:
        return None
    if rows is None:
        row = RolePageAccess.objects.filter(role=role).first()
        pages = None if row is None else row.pages
    else:
        pages = rows.get(role)
    return None if pages is None else [p for p in pages if p in PAGES]


def role_page_rows():
    from .models import RolePageAccess

    return dict(RolePageAccess.objects.values_list("role", "pages"))


def extra_pages_of(user):
    profile = getattr(user, "lumina_profile", None) if user and user.is_authenticated else None
    return [p for p in (profile.extra_pages if profile else []) if p in PAGES]


def pages_of(user, rows=None):
    """Page keys this person may open: their role's pages plus their own extra pages. None = every page."""
    from .roles import role_of

    base = role_pages(role_of(user), rows)
    if base is None:
        return None
    return [p for p in PAGES if p in base or p in extra_pages_of(user)]
