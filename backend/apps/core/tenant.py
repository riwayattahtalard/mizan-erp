# backend/apps/core/tenant.py
"""
Single source of truth for resolving the current company (tenant) of a request.

All tenant scoping must go through ``get_request_company_id`` so that a company
id is *never* trusted without verifying the requesting user actually belongs to
that company. This closes the cross-tenant data access that occurs when the
``X-Company-ID`` header is read directly.
"""
from rest_framework.exceptions import PermissionDenied


def _coerce_int(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def user_has_company_access(user, company_id):
    """Return True if ``user`` is an active member of ``company_id``."""
    if not user or not getattr(user, 'is_authenticated', False):
        return False

    if user.is_superuser:
        # Superusers may act on any existing company.
        from apps.companies.models import Company
        return Company.objects.filter(id=company_id).exists()

    return user.companies.filter(
        id=company_id,
        usercompanyrole__is_active=True,
    ).exists()


def get_request_company_id(request, raise_exception=False):
    """
    Resolve the company id for this request and verify membership.

    Candidates are tried in priority order (explicit header, middleware-set
    context, then the user's default company). The first candidate the user is
    actually a member of is returned. An unauthorized candidate is skipped
    rather than trusted, so a forged ``X-Company-ID`` falls back to the user's
    own default instead of leaking another tenant's data.

    Returns the validated company id, or ``None`` if the user has no valid
    company (unless ``raise_exception`` is set, in which case ``PermissionDenied``
    is raised).
    """
    user = getattr(request, 'user', None)

    candidates = (
        request.META.get('HTTP_X_COMPANY_ID'),
        getattr(user, 'current_company_id', None),
        getattr(user, 'default_company_id', None),
    )

    for raw in candidates:
        company_id = _coerce_int(raw)
        if company_id and user_has_company_access(user, company_id):
            return company_id

    if raise_exception:
        raise PermissionDenied('You do not have access to this company.')
    return None


def get_request_company(request):
    """La société validée de la requête (instance), ou ``None``."""
    from apps.companies.models import Company

    company_id = get_request_company_id(request)
    if not company_id:
        return None
    return Company.objects.filter(id=company_id).first()
