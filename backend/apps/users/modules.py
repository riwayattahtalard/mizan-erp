"""
Sections (modules) de l'application pour les permissions par section.

Chaque utilisateur (via son UserCompanyRole) peut se voir attribuer la liste des
modules auxquels il a accès. ``allowed_modules = None`` signifie « accès complet »
(rôles admin ou comptes hérités). Une liste restreint l'accès à ces seuls modules.
"""

APP_MODULES = [
    'dashboard', 'analytics', 'my_companies', 'companies', 'contacts', 'articles', 'sites',
    'planning', 'passages', 'scan', 'users', 'accounting', 'billing', 'purchasing', 'stock',
    'messaging', 'crm', 'projects', 'hr', 'documents', 'helpdesk', 'fleet', 'pos',
]

# Rôles qui ont toujours accès à tout, quelle que soit la liste.
FULL_ACCESS_ROLES = ('super_admin', 'company_admin')


def get_user_modules(user, company_id):
    """
    Modules autorisés pour un utilisateur dans une société.
    Retourne ``None`` si accès complet, sinon un ``set`` de clés de modules.
    """
    if not user or not getattr(user, 'is_authenticated', False):
        return set()
    if getattr(user, 'is_superuser', False):
        return None

    from apps.users.models import UserCompanyRole
    role = UserCompanyRole.objects.filter(
        user=user, company_id=company_id, is_active=True,
    ).only('role', 'allowed_modules').first()
    if not role:
        return set()
    if role.role in FULL_ACCESS_ROLES:
        return None
    if role.allowed_modules is None:
        return None
    return set(role.allowed_modules)
