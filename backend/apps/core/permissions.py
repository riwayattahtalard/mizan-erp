# backend/apps/core/permissions.py
import logging

from rest_framework.permissions import SAFE_METHODS, BasePermission, IsAuthenticated
from apps.users.models import UserCompanyRole
from apps.core.tenant import get_request_company_id, user_has_company_access

logger = logging.getLogger(__name__)


class HasCompanyAccess(BasePermission):
    """
    Permission that checks if user has access to the current company.

    Resolution and membership validation are delegated to the shared tenant
    helper so the company context can never be spoofed via the request body or
    the ``X-Company-ID`` header.
    """

    def has_permission(self, request, view):
        if not request.user.is_authenticated:
            return False

        return get_request_company_id(request) is not None

    def has_object_permission(self, request, view, obj):
        # The object must belong to a company the user is a member of.
        company_id = getattr(obj, 'company_id', None)
        if company_id is None and hasattr(obj, 'company'):
            company_id = getattr(obj.company, 'id', None)

        # Objects without a company field are scoped by their parent queryset.
        if company_id is None:
            return True

        return user_has_company_access(request.user, company_id)


def _get_active_role(request):
    """Return the requesting user's active role in their validated company, or None."""
    company_id = get_request_company_id(request)
    if not company_id:
        return None
    try:
        return UserCompanyRole.objects.get(
            user=request.user,
            company_id=company_id,
            is_active=True,
        )
    except UserCompanyRole.DoesNotExist:
        return None


class CanManageContacts(BasePermission):
    """Permission for contact management based on role."""

    def has_permission(self, request, view):
        if not request.user.is_authenticated:
            return False
        if request.user.is_superuser:
            return True

        role = _get_active_role(request)
        if role is None:
            return False

        if view.action == 'create':
            return role.can_create_contacts
        elif view.action in ['update', 'partial_update']:
            return role.can_edit_contacts
        elif view.action == 'destroy':
            return role.can_delete_contacts
        return True  # list, retrieve

    def has_object_permission(self, request, view, obj):
        # Object must belong to the user's validated company.
        company_id = get_request_company_id(request)
        if company_id is None or getattr(obj, 'company_id', None) != company_id:
            return False

        role = _get_active_role(request)
        if role is None:
            return False
        if role.can_see_all_contacts:
            return True
        # Otherwise only assigned/created contacts are visible.
        return (
            getattr(obj, 'assigned_user_id', None) == request.user.id or
            getattr(obj, 'created_by_id', None) == request.user.id
        )


class CanManageUsers(BasePermission):
    """Permission for user management."""

    def has_permission(self, request, view):
        if not request.user.is_authenticated:
            return False
        if request.user.is_superuser:
            return True
        role = _get_active_role(request)
        return bool(role and role.can_manage_users)


class CanManageSites(BasePermission):
    """Permission for site management.

    « Gérer » s'entend de l'écriture, comme pour ``CanManageContacts`` : la
    lecture est cloisonnée par section (``HasModuleAccess``). Exiger le
    drapeau pour lire empêchait un planificateur de choisir le site d'une
    affectation, et un rôle « lecteur » de consulter la section Sites.
    """

    def has_permission(self, request, view):
        if not request.user.is_authenticated:
            return False
        if request.method in SAFE_METHODS:
            return True
        if request.user.is_superuser:
            return True
        role = _get_active_role(request)
        return bool(role and role.can_manage_sites)


class CanManageContracts(BasePermission):
    """Permission for contract management.

    Même règle que ``CanManageSites`` : le drapeau garde l'écriture, la
    section garde la lecture. Sans quoi un comptable ou un rôle « lecteur »
    ne voyait ni la page Contrats ni les contrats d'une fiche client.
    """

    def has_permission(self, request, view):
        if not request.user.is_authenticated:
            return False
        if request.method in SAFE_METHODS:
            return True
        if request.user.is_superuser:
            return True
        role = _get_active_role(request)
        return bool(role and role.can_manage_contracts)


class CanViewFinancials(BasePermission):
    """Permission for viewing financial data."""

    def has_permission(self, request, view):
        if not request.user.is_authenticated:
            return False
        if request.user.is_superuser:
            return True
        role = _get_active_role(request)
        return bool(role and role.can_view_financials)


class CanExportData(BasePermission):
    """Permission for data export."""

    def has_permission(self, request, view):
        if not request.user.is_authenticated:
            return False
        if request.user.is_superuser:
            return True
        role = _get_active_role(request)
        return bool(role and role.can_export_data)


class IsCompanyAdmin(BasePermission):
    """Permission that checks if user is a company admin."""

    def has_permission(self, request, view):
        if not request.user.is_authenticated:
            return False
        if request.user.is_superuser:
            return True
        role = _get_active_role(request)
        return bool(role and role.role in ['super_admin', 'company_admin'])


# Préfixe d'URL d'API -> module(s) requis (au moins un suffit pour l'accès).
_PREFIX_MODULES = {
    'dashboard': {'dashboard'},
    # « Entreprises » est une section distincte de « Contacts » mais lit la
    # même table : ContactViewSet la restreint aux personnes morales.
    'contacts': {'contacts', 'companies'},
    'sites': {'sites'},
    'articles': {'articles'},
    'billing': {'billing'},
    'purchasing': {'purchasing'},
    'accounting': {'accounting'},
    'inventory': {'stock'},
    'scheduling': {'planning', 'passages', 'scan'},
    'messaging': {'messaging'},
    'crm': {'crm'},
    'projects': {'projects'},
    'hr': {'hr'},
    # GED centrale : la recherche traverse toutes les fiches, donc elle a sa
    # propre section — un utilisateur restreint à la facturation n'a pas à
    # parcourir les pièces des ressources humaines.
    'documents': {'documents'},
    'helpdesk': {'helpdesk'},
    'fleet': {'fleet'},
    'pos': {'pos'},
    # Clés d'API et webhooks : un accès permanent à la société, donc la
    # même section que la gestion des comptes.
    'platform': {'users'},
    # Recrutement : rattaché aux RH, pas une section à part — c'est la même
    # personne qui recrute et qui gère les dossiers du personnel.
    'recruitment': {'hr'},
    # Rapports : l'écran s'ouvre largement, mais chaque jeu de données
    # vérifie la section dont il dépend (apps.reporting.views).
    'reporting': {'dashboard', 'analytics'},
    # Les sociétés du locataire, et elles seules : « Mes sociétés ». La
    # section « Entreprises » (clé ``companies``) est l'annuaire des clients
    # personnes morales, servi par /contacts/ — elle n'a pas à modifier la
    # fiche légale ou les réglages de la société qui utilise le logiciel.
    'companies': {'my_companies'},
    # Les contrats n'ont pas de section propre : on y accède depuis la fiche
    # client (Contacts ou Entreprises) ou depuis la facturation.
    'contracts': {'contacts', 'companies', 'billing'},
    # Idem pour le fiscal : matricule sur la fiche client, déclarations en compta.
    'fiscal': {'contacts', 'accounting'},
}

# Préfixes délibérément hors du cloisonnement par section.
#
# Cette liste est le pendant obligatoire du refus par défaut ci-dessous : une
# route qui n'est ni ici ni dans _PREFIX_MODULES est refusée. Y inscrire un
# préfixe est donc une décision explicite, relue en revue de code — et non un
# oubli qui ouvre silencieusement une section à tout le monde.
_UNSCOPED_PREFIXES = {
    'auth',           # connexion, rafraîchissement de jeton, profil courant
    'ai',             # assistant : suit les droits de l'utilisateur sur chaque action
    'currencies',     # référentiel commun, sans donnée métier
    'health',         # sonde de disponibilité
    'media',          # fichiers servis derrière authentification (droits à la source)
    'portal',         # portail client public, authentifié par jeton
    'signature',      # lien de signature de devis, authentifié par jeton
    # Notifications et appareils : personnels, jamais rattachés à une section.
    'notifications',
    'notification-settings',
    'notification-templates',
    'push-devices',
    'jobs',           # annonce publique, authentifiée par le jeton de l'offre
    # Validations : file de travail personnelle, comme les notifications. Le
    # cloisonnement se fait à l'objet — on ne voit que ses propres demandes et
    # celles qu'on doit trancher (voir ApprovalRequestViewSet.get_queryset) —
    # et la configuration des circuits exige d'être administrateur de la
    # société. En faire une section obligerait à l'accorder à tout approbateur,
    # donc à ouvrir l'écran des politiques bien plus largement que nécessaire.
    'approvals',
    # Champs personnalisés : écran de paramétrage réservé aux administrateurs
    # de la société (IsCompanyAdmin sur le viewset). En faire une section
    # obligerait à créer un module que personne ne cocherait, pour un écran
    # visité trois fois par an.
    'custom-fields',
    # Automatisations : même statut que les champs personnalisés — paramétrage
    # de structure réservé aux administrateurs (IsCompanyAdmin sur les vues).
    'automations',
    # Tarification : la configuration est réservée aux administrateurs, mais la
    # résolution d'un prix est appelée par tout écran de saisie commerciale.
    # En faire une section obligerait à l'accorder à chaque commercial pour
    # qu'il obtienne le bon prix — et lui ouvrirait l'édition des grilles.
    'pricing',
    # Discussions : le cloisonnement ne vient pas d'une section mais de l'objet
    # commenté. apps.comments.access vérifie, à chaque appel, que l'utilisateur
    # a bien accès au module dont dépend la fiche visée — un contrôle plus
    # précis que le préfixe d'URL ne saurait l'exprimer.
    'comments',
}


def api_prefix(path):
    """Segment de section d'une URL d'API : /api/v1/<prefix>/... -> '<prefix>'."""
    parts = path.strip('/').split('/')
    if len(parts) > 2 and parts[0] == 'api':
        return parts[2]
    return None


def modules_for_path(path):
    """
    Sections dont dépend une URL d'API.

    Renvoie ``None`` quand le préfixe est hors cloisonnement (connexion,
    portail…) ou inconnu : l'appelant décide alors, plutôt que de recevoir un
    ensemble vide qu'il confondrait avec « aucune section autorisée ».
    """
    prefix = api_prefix(path)
    if prefix is None or prefix in _UNSCOPED_PREFIXES:
        return None
    return _PREFIX_MODULES.get(prefix)


class HasModuleAccess(BasePermission):
    """
    Restreint l'accès aux utilisateurs autorisés sur le module de la section.

    Le module est déterminé via ``required_modules`` sur le viewset, sinon déduit
    du préfixe d'URL (``/api/v1/<prefix>/...``). Les rôles admin et les comptes
    non restreints (``allowed_modules`` nul) ont accès à tout.

    **Refus par défaut.** Un préfixe d'API qui n'est déclaré ni dans
    ``_PREFIX_MODULES`` ni dans ``_UNSCOPED_PREFIXES`` est refusé. La version
    précédente laissait passer, ce qui rendait toute nouvelle section ouverte à
    tous jusqu'à ce que quelqu'un pense à la déclarer. Une section injoignable
    se voit et se corrige en cinq minutes ; une section ouverte ne se voit pas.
    Le contrôle de démarrage ``core.E007`` signale le cas avant la mise en
    ligne, pour que personne ne le découvre en production.
    """

    message = "Vous n'avez pas accès à cette section."

    def has_permission(self, request, view):
        required = getattr(view, 'required_modules', None)
        if required is None:
            prefix = api_prefix(request.path)
            if prefix in _UNSCOPED_PREFIXES:
                return True
            required = _PREFIX_MODULES.get(prefix)
            if required is None:
                # Hors /api/ (admin Django, documentation) : ces vues portent
                # déjà leurs propres permissions, on ne s'y substitue pas.
                if not request.path.strip('/').startswith('api/'):
                    return True
                logger.error(
                    "Préfixe d'API non déclaré : %r (%s). Ajoutez-le à "
                    "_PREFIX_MODULES ou à _UNSCOPED_PREFIXES dans "
                    "apps/core/permissions.py.", prefix, request.path,
                )
                return False
        if not required:
            # ``required_modules = set()`` posé explicitement sur une vue :
            # décision assumée, on laisse passer.
            return True
        if not request.user.is_authenticated:
            return False
        from apps.users.modules import get_user_modules
        company_id = get_request_company_id(request)
        allowed = get_user_modules(request.user, company_id)
        if allowed is None:
            return True
        return bool(set(required) & allowed)


class SharedReadMixin:
    """
    Référentiel lu par d'autres sections que la sienne.

    Choisir le client d'une facture, l'article d'un passage ou le site d'une
    affectation passe par la liste des contacts, des articles ou des sites.
    Exiger la section propriétaire pour cette simple lecture rendait la
    facturation inutilisable à qui n'avait que la facturation : la liste de
    choix répondait 403. On ne veut pas pour autant ouvrir l'écran de gestion
    du référentiel — d'où la distinction :

    - ``owner_modules`` : la section qui gère le référentiel, seule à écrire ;
    - ``reader_modules`` : les sections qui le consultent, en lecture seule et
      sur ``reader_actions`` uniquement (la liste et la fiche, pas les
      pièces jointes ni les exports).
    """

    owner_modules = frozenset()
    reader_modules = frozenset()
    reader_actions = frozenset({'list', 'retrieve'})

    def is_shared_read(self):
        return (self.request.method in SAFE_METHODS
                and getattr(self, 'action', None) in self.reader_actions)

    @property
    def required_modules(self):
        if self.is_shared_read():
            return set(self.owner_modules) | set(self.reader_modules)
        return set(self.owner_modules)


def module_access(*modules):
    """
    ``required_modules`` pour une vue fonction (``@api_view``), qui n'a pas
    d'attribut de classe où le poser. À placer au-dessus de ``@api_view``.
    """
    def decorate(view):
        view.cls.required_modules = set(modules)
        return view
    return decorate


class HasFeatureAccess(BasePermission):
    """
    Vérifie que la société a souscrit aux fonctionnalités exigées par la vue.

    Déclaratif : une vue pose ``required_features = ['billing.esign']`` (ou
    ``{'POST': ['projects.time']}`` pour ne restreindre que l'écriture) et la
    permission fait le reste. Sans attribut, la vue passe — cette classe peut
    donc rester dans les permissions par défaut sans rien casser.

    Les fonctionnalités en mode ``readonly`` laissent passer les lectures : une
    rétrogradation de plan ne doit jamais rendre les données inaccessibles.
    """

    message = "Votre abonnement n'inclut pas cette fonctionnalité."

    SAFE_METHODS = ('GET', 'HEAD', 'OPTIONS')

    def _required(self, request, view):
        required = getattr(view, 'required_features', None)
        if isinstance(required, dict):
            return required.get(request.method) or required.get('*') or []
        if isinstance(required, str):
            return [required]
        return required or []

    def has_permission(self, request, view):
        required = self._required(request, view)
        if not required:
            return True
        if not request.user.is_authenticated:
            return False
        if request.user.is_superuser:
            return True

        from apps.companies.features import FEATURES, READONLY, get_company_features
        company_id = get_request_company_id(request)
        if not company_id:
            return True  # c'est HasCompanyAccess qui tranche

        active = get_company_features(company_id)
        for key in required:
            if key in active:
                continue
            feature = FEATURES.get(key)
            if feature and feature.mode == READONLY and request.method in self.SAFE_METHODS:
                continue
            self.message = (
                f"Votre abonnement n'inclut pas « {feature.label} »." if feature
                else self.message
            )
            return False
        return True


def HasFeature(*keys):
    """
    Permission ponctuelle pour une vue qui ne peut pas porter d'attribut.

        @permission_classes([IsAuthenticated, HasFeature('accounting.bank')])

    Préférer ``required_features`` sur les viewsets : c'est lisible depuis la
    définition de la vue et ça évite de multiplier les classes.
    """
    class _HasFeature(HasFeatureAccess):
        def _required(self, request, view):
            return list(keys)

    _HasFeature.__name__ = 'HasFeature_' + '_'.join(k.replace('.', '_') for k in keys)
    return _HasFeature


class HasAppAccess(BasePermission):
    """
    Vérifie que la société a souscrit à l'application cliente qui appelle.

    L'app s'identifie via l'en-tête ``X-App-ID`` (``web`` par défaut, pour le
    navigateur et les clients antérieurs). Une société sans restriction
    (``enabled_apps`` nul) a accès à tout.

    C'est une application du contrat commercial, pas une frontière de sécurité :
    la valeur vient du client. Le cloisonnement des données reste assuré par
    ``HasCompanyAccess`` et ``HasModuleAccess``.
    """

    message = "Votre abonnement n'inclut pas cette application."

    def has_permission(self, request, view):
        if not request.user.is_authenticated:
            return False
        if request.user.is_superuser:
            return True

        from apps.companies.entitlements import company_has_app, get_request_app
        company_id = get_request_company_id(request)
        # Sans société résolue, c'est HasCompanyAccess qui tranche.
        if not company_id:
            return True
        return company_has_app(company_id, get_request_app(request))


# Socle de permissions à composer plutôt qu'à remplacer.
#
# ``permission_classes`` (attribut de vue comme décorateur) **écrase** les
# réglages par défaut : y écrire ``[IsAuthenticated, CanViewFinancials]``
# retire silencieusement le cloisonnement par section. C'est exactement ainsi
# que /api/v1/billing/reminders/preview/ a exposé numéros de facture, noms de
# clients et montants à un utilisateur limité aux contacts.
#
# Une vue qui a besoin d'un droit supplémentaire l'ajoute au socle :
#
#     permission_classes = BASE_PERMISSIONS + [CanViewFinancials]
#
class ApiKeyScope(BasePermission):
    """
    Portée d'une clé d'API : lecture seule, et sections couvertes.

    Vit dans le socle plutôt que dans ``apps.publicapi`` pour deux raisons :
    la table des préfixes est ici, et surtout cette règle doit s'appliquer à
    **toutes** les vues. Posée vue par vue, elle serait oubliée sur la
    moitié — et une clé en lecture seule pourrait écrire quelque part.

    Une requête humaine n'a pas de clé et passe sans effet.
    """

    message = "Cette clé d'API n'autorise pas cette opération."

    def has_permission(self, request, view):
        cle = getattr(request, 'api_key', None)
        if cle is None:
            return True

        if cle.scope == 'read' and request.method not in SAFE_METHODS:
            self.message = "Cette clé d'API est en lecture seule."
            return False

        autorises = cle.allowed_modules or []
        if not autorises:
            return True

        modules = modules_for_path(request.path)
        if modules is None:          # préfixe hors cloisonnement
            return True
        if not (set(modules) & set(autorises)):
            self.message = "Cette clé d'API ne couvre pas cette section."
            return False
        return True


# ``apps/core/tests/test_api_surface.py`` échoue si une vue s'en écarte.
BASE_PERMISSIONS = [
    IsAuthenticated,
    HasCompanyAccess,
    HasModuleAccess,
    HasAppAccess,
    HasFeatureAccess,
    ApiKeyScope,
]
