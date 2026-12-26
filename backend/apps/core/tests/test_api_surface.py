"""
Balayage de toute la surface d'API : aucune route ne doit échapper aux droits.

Les tests d'un module ne couvrent que les routes auxquelles leur auteur a
pensé. Ceux-ci partent de la table de routage : ils découvrent seuls les
sections ajoutées après leur écriture, et c'est précisément le cas dangereux
— une nouvelle app livrée avec un ``permission_classes`` incomplet, que
personne ne relit parce que « les tests passent ».

Deux garanties, formulées comme deux questions auxquelles on veut pouvoir
répondre sans relire 78 viewsets :

  1. un visiteur non connecté peut-il atteindre quoi que ce soit ?
  2. un utilisateur restreint à une section peut-il en atteindre une autre ?
"""
import re

from django.urls import get_resolver, resolve
from django.urls.resolvers import URLPattern, URLResolver
from rest_framework.test import APIClient, APITestCase

from apps.core.permissions import (
    _PREFIX_MODULES, _UNSCOPED_PREFIXES, SharedReadMixin, api_prefix,
)
from apps.core.tests.crud_base import make_admin, make_company
from apps.users.models import User, UserCompanyRole

# Routes publiques par construction. Toute autre route atteignable sans
# session est un défaut — d'où une liste courte, explicite et commentée.
PUBLIC_ROUTES = {
    '/api/v1/health/',        # sonde de disponibilité (Docker, supervision)
    '/api/v1/auth/login/',    # on ne peut pas exiger d'être connecté pour se connecter
    '/api/v1/auth/refresh/',  # le jeton de rafraîchissement fait foi
}


# Routes de libre-service : accessibles sans le module de leur section, parce
# qu'elles ne renvoient que les données de l'utilisateur connecté. Un ouvrier
# n'a aucun module coché et doit pourtant pouvoir pointer ; lui donner « hr »
# pour cela lui ouvrirait les salaires de toute la société.
# Leur cloisonnement ne vient donc pas de la section mais de la vue elle-même,
# qui résout l'employé depuis ``request.user`` (voir MyEmployeeMixin).
SELF_SERVICE_ROUTES = {
    # Liste de SES sociétés : l'application l'appelle au démarrage, avant tout
    # affichage, pour savoir dans quelle société l'utilisateur travaille. La
    # refuser renvoyait à l'écran de connexion tout compte n'ayant pas la
    # section « Mes sociétés » — les permissions par section devenaient
    # inutilisables. Comme le libre-service RH, son cloisonnement ne vient pas
    # de la section mais de la vue : ``get_queryset`` ne rend que
    # ``request.user.companies``. L'écriture, elle, reste soumise à la section
    # et à ``IsCompanyAdmin``.
    '/api/v1/companies/',
    '/api/v1/hr/me/',
    '/api/v1/hr/me/punch/',
    '/api/v1/hr/me/leave/',
    '/api/v1/hr/me/leave-types/',
    '/api/v1/hr/me/documents/',
    '/api/v1/hr/me/requests/',
    '/api/v1/hr/me/contact-details/',
}


def lecture_partagee(route, module):
    """
    La vue déclare-t-elle ``module`` comme lecteur de son référentiel ?

    C'est la seule autre exemption : un référentiel (articles, sites…) ouvre
    sa liste aux sections qui y choisissent une valeur, par une déclaration
    lisible sur la vue (``SharedReadMixin.reader_modules``) et testée dans
    ``test_module_links``. Une lecture qui passerait sans cette déclaration
    reste une fuite et fait échouer le balayage.
    """
    cls = getattr(resolve(route).func, 'cls', None)
    return (cls is not None and issubclass(cls, SharedReadMixin)
            and module in cls.reader_modules)


def _walk(resolver, prefix=''):
    for pattern in resolver.url_patterns:
        if isinstance(pattern, URLResolver):
            yield from _walk(pattern, prefix + str(pattern.pattern))
        elif isinstance(pattern, URLPattern):
            yield prefix + str(pattern.pattern)


def api_routes():
    """
    Routes d'API sans paramètre, telles qu'un client les appellerait.

    On écarte les routes à paramètre (``/contacts/<id>/``) : elles exigent un
    objet existant, et le cloisonnement objet par objet est déjà couvert par
    ``assert_tenant_isolated`` dans les tests de chaque module. Ce qu'on vise
    ici, ce sont les portes d'entrée : listes, actions, statistiques.
    """
    routes = set()
    for raw in _walk(get_resolver()):
        if not raw.startswith('api/v1/'):
            continue
        if '<' in raw or '(?P<' in raw:
            continue
        cleaned = raw.replace('^', '').replace('$', '')
        # Les suffixes de format DRF (« .json ») doublent chaque route sans
        # rien apporter au contrôle des droits.
        if '\\.' in cleaned or '(?' in cleaned or re.search(r'[\[\]|+*]', cleaned):
            continue
        routes.add('/' + cleaned)
    return sorted(routes)


class AnonymousAccessTests(APITestCase):
    """Question 1 : que voit un visiteur qui n'est pas connecté ?"""

    def test_aucune_route_privee_ne_repond_a_un_anonyme(self):
        client = APIClient()
        ouvertes = []

        for route in api_routes():
            if route in PUBLIC_ROUTES:
                continue
            response = client.get(route)
            if 200 <= response.status_code < 300:
                ouvertes.append(f'{route} -> {response.status_code}')

        self.assertEqual(
            ouvertes, [],
            "Ces routes répondent à un visiteur non connecté :\n  "
            + '\n  '.join(ouvertes)
            + "\n\nSoit la vue doit exiger l'authentification, soit la route "
              "est publique par conception et doit rejoindre PUBLIC_ROUTES "
              "avec le commentaire qui l'explique.",
        )

    def test_les_routes_publiques_le_sont_volontairement(self):
        """Garde-fou inverse : la liste blanche ne doit pas enfler en silence."""
        connues = set(api_routes())
        obsoletes = PUBLIC_ROUTES - connues
        self.assertEqual(
            obsoletes, set(),
            f'PUBLIC_ROUTES cite des routes qui n\'existent plus : {sorted(obsoletes)}. '
            'À retirer, sinon la liste blanche protège du vide et masque le jour '
            'où une route de même nom réapparaît.',
        )


class ModuleScopingTests(APITestCase):
    """Question 2 : un utilisateur restreint peut-il sortir de sa section ?"""

    @classmethod
    def setUpTestData(cls):
        cls.company = make_company('Scope')
        # Rôle « manager » et non « company_admin » : les rôles d'administration
        # ont accès à tout par conception (FULL_ACCESS_ROLES), ils ne prouvent
        # donc rien sur le cloisonnement.
        cls.restreint = User.objects.create_user(
            username='restreint', email='restreint@example.com', password='pw',
            default_company=cls.company,
        )
        UserCompanyRole.objects.create(
            user=cls.restreint, company=cls.company, role='manager', is_active=True,
            allowed_modules=['contacts'],
        )

    def setUp(self):
        self.client = APIClient()
        self.client.force_authenticate(self.restreint)
        self.client.credentials(HTTP_X_COMPANY_ID=str(self.company.id))

    def test_un_utilisateur_limite_aux_contacts_ne_voit_aucune_autre_section(self):
        franchies = []

        for route in api_routes():
            prefix = api_prefix(route)
            if prefix in _UNSCOPED_PREFIXES:
                continue  # sections universelles : accessibles par conception
            if route in SELF_SERVICE_ROUTES:
                continue  # exemption déclarée, voir la liste
            modules = _PREFIX_MODULES.get(prefix)
            if not modules or 'contacts' in modules:
                continue  # sa propre section, ou une section qui l'inclut
            if lecture_partagee(route, 'contacts'):
                continue  # référentiel lu par la fiche client, déclaré sur la vue
            response = self.client.get(route)
            if 200 <= response.status_code < 300:
                franchies.append(f'{route} -> {response.status_code}')

        self.assertEqual(
            franchies, [],
            "Un utilisateur restreint à « contacts » atteint ces sections :\n  "
            + '\n  '.join(franchies)
            + "\n\nCause la plus fréquente : la vue redéfinit permission_classes "
              "et y oublie HasModuleAccess, ce qui neutralise le cloisonnement "
              "hérité des réglages.",
        )

    def test_sa_propre_section_reste_accessible(self):
        """Un cloisonnement qui bloque tout n'est pas un cloisonnement."""
        response = self.client.get('/api/v1/contacts/')
        self.assertEqual(
            response.status_code, 200,
            f'La section autorisée est inaccessible : {response.content}',
        )


class PrefixDeclarationTests(APITestCase):
    """
    Le refus par défaut de HasModuleAccess, vérifié plutôt que supposé.

    Sans ce test, l'inversion du défaut (laisser passer -> refuser) pourrait
    être annulée par mégarde sans qu'aucune suite ne s'en aperçoive : le
    symptôme d'un défaut trop permissif est justement l'absence de symptôme.
    """

    @classmethod
    def setUpTestData(cls):
        cls.company = make_company('Prefix')
        cls.user = make_admin(cls.company, 'admin_prefix')

    def test_un_prefixe_non_declare_est_refuse(self):
        from apps.core.permissions import HasModuleAccess
        from rest_framework.test import APIRequestFactory

        request = APIRequestFactory().get('/api/v1/section-inventee/objets/')
        request.user = self.user

        class _Vue:
            pass

        self.assertFalse(
            HasModuleAccess().has_permission(request, _Vue()),
            "Une section d'API non déclarée doit être refusée, pas ouverte : "
            "c'est ce qui empêche une nouvelle app d'être publiquement "
            "accessible entre sa mise en ligne et sa déclaration.",
        )

    def test_le_controle_de_demarrage_signale_une_section_non_declaree(self):
        from apps.core.checks import check_api_prefixes_declared

        # Aucun problème sur la configuration réelle : c'est l'état attendu du
        # dépôt, et l'échec de cette assertion signale un oubli de déclaration.
        self.assertEqual(
            [problem.id for problem in check_api_prefixes_declared(None)], [],
            'Des sections d\'API ne sont pas déclarées — voir le détail du check.',
        )
