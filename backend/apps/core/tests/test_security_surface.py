"""
Surface d'attaque de l'API et secrets dans le code (TUNTRUST_TTN.md, E6 / E7).

Ces tests transforment deux revues manuelles en garde-fous permanents :

* toute route d'API exige une authentification, sauf une liste fermée de
  routes publiques — chacune protégée autrement (jeton porté par le lien,
  signature du webhook, formulaire public) ;
* aucune vue ne lit l'en-tête X-Company-ID elle-même : la société se résout
  par ``get_request_company_id``, qui vérifie l'appartenance ;
* aucun secret en dur (clé privée, clé AWS, mot de passe littéral) n'entre
  dans le dépôt.

Ajouter une route publique est donc un geste explicite : l'ajouter ici, avec
la raison.
"""
import re
from pathlib import Path

from django.test import RequestFactory, SimpleTestCase
from django.urls import get_resolver
from rest_framework.permissions import IsAuthenticated

BACKEND = Path(__file__).resolve().parents[3]

# Vue publique -> ce qui la protège.
PUBLIC_VIEWS = {
    'apps.users.views.CompanyTokenObtainPairView': 'connexion (django-axes + limitation de débit)',
    'rest_framework_simplejwt.views.TokenRefreshView': 'jeton de rafraîchissement signé',
    'apps.recruitment.views.public_job': 'jeton d’offre dans l’URL',
    'apps.portal.views.portal_tickets': 'jeton de portail client',
    'apps.portal.views.portal_ticket_detail': 'jeton de portail client',
    'apps.portal.views.portal_ticket_reply': 'jeton de portail client',
    'apps.portal.views.portal_contracts': 'jeton de portail client',
    'apps.portal.views.portal_interventions': 'jeton de portail client',
    'apps.portal.views.portal_documents': 'jeton de portail client',
    'apps.billing.portal.portal_summary': 'jeton de portail client',
    'apps.billing.portal.portal_invoice_pdf': 'jeton de portail client',
    'apps.billing.portal.portal_quotes': 'jeton de portail client',
    'apps.billing.portal.portal_quote_pdf': 'jeton de portail client',
    'apps.billing.portal.portal_quote_accept': 'jeton de portail client',
    'apps.billing.portal.portal_pay_invoice': 'jeton de portail client',
    'apps.billing.portal.signature_view': 'jeton de signature du devis',
    'apps.billing.portal.signature_pdf': 'jeton de signature du devis',
    'apps.billing.portal.signature_sign': 'jeton de signature du devis',
    'apps.billing.portal.signature_refuse': 'jeton de signature du devis',
    'apps.billing.portal.konnect_webhook': 'paiement revérifié auprès de Konnect',
    'apps.billing.portal.paymee_webhook': 'checksum Paymee',
    'apps.crm.views.lead_form_public': 'jeton de formulaire public',
    'apps.crm.views.lead_form_submit': 'jeton de formulaire public + limitation de débit',
    'apps.crm.views.email_open_pixel': 'jeton du pixel de suivi',
}
PUBLIC_PLAIN_DJANGO_ROUTES = {'api/v1/health/'}


def _walk(patterns, prefix=''):
    for pattern in patterns:
        if hasattr(pattern, 'url_patterns'):
            yield from _walk(pattern.url_patterns, prefix + str(pattern.pattern))
        else:
            yield prefix + str(pattern.pattern), pattern.callback


def _effective_permissions(cls, method):
    view = cls()
    view.request = RequestFactory().generic(method, '/')
    view.args, view.kwargs = (), {}
    view.action = None
    view.format_kwarg = None
    return view.get_permissions()


class ApiSurfaceTests(SimpleTestCase):
    def test_toute_route_d_api_exige_une_authentification_sauf_les_publiques(self):
        unprotected, seen = [], set()
        for route, callback in _walk(get_resolver().url_patterns):
            if not route.startswith('api/'):
                continue
            cls = getattr(callback, 'cls', None) or getattr(callback, 'view_class', None)
            if cls is None:
                if route not in PUBLIC_PLAIN_DJANGO_ROUTES:
                    unprotected.append(f'{route} (vue Django sans DRF)')
                continue
            name = f'{cls.__module__}.{cls.__name__}'
            if name in PUBLIC_VIEWS or name in seen:
                continue
            seen.add(name)
            for method in ('GET', 'POST'):
                permissions = _effective_permissions(cls, method)
                if not any(isinstance(p, IsAuthenticated) for p in permissions):
                    unprotected.append(f'{route} [{method}] -> {name}')
        self.assertEqual(unprotected, [], 'Routes sans authentification hors liste publique')

    def test_la_liste_publique_ne_contient_que_des_routes_existantes(self):
        existing = set()
        for _, callback in _walk(get_resolver().url_patterns):
            cls = getattr(callback, 'cls', None) or getattr(callback, 'view_class', None)
            if cls is not None:
                existing.add(f'{cls.__module__}.{cls.__name__}')
        self.assertEqual(set(PUBLIC_VIEWS) - existing, set())

    def test_aucune_vue_ne_lit_l_en_tete_societe_directement(self):
        allowed = {BACKEND / 'apps/core/tenant.py', BACKEND / 'apps/core/middleware.py'}
        pattern = re.compile(r"HTTP_X_COMPANY_ID|headers\.get\(\s*['\"]X-Company-ID", re.I)
        offenders = [
            str(path.relative_to(BACKEND))
            for path in (BACKEND / 'apps').rglob('*.py')
            if path not in allowed and 'tests' not in path.parts and not path.name.startswith('tests')
            and pattern.search(path.read_text(encoding='utf-8'))
        ]
        self.assertEqual(offenders, [], 'Utiliser get_request_company_id() (vérifie l’appartenance)')


class SecretsTests(SimpleTestCase):
    # Fichier -> raison. Seulement des valeurs de test, jamais un secret réel.
    ALLOWED = {
        'apps/core/management/commands/seed_e2e.py': 'mot de passe du compte de recette Cypress (données de test)',
    }
    PATTERNS = {
        'clé privée': re.compile(r'-----BEGIN (?:RSA |EC |ENCRYPTED |OPENSSH )?PRIVATE KEY-----'),
        'clé AWS': re.compile(r'\bAKIA[0-9A-Z]{16}\b'),
        'secret littéral': re.compile(
            r'''^\s*(?:SECRET_KEY|[A-Z_]*(?:PASSWORD|API_KEY|TOKEN))\s*=\s*['"][^'"\s]{12,}['"]''', re.M),
    }

    def test_aucun_secret_en_dur_dans_le_code(self):
        findings = []
        for path in list((BACKEND / 'apps').rglob('*.py')) + list((BACKEND / 'config').rglob('*.py')):
            if 'tests' in path.parts or path.name.startswith('tests') or path.name == 'testing.py' \
                    or str(path.relative_to(BACKEND)) in self.ALLOWED:
                continue
            text = path.read_text(encoding='utf-8')
            for label, pattern in self.PATTERNS.items():
                for match in pattern.finditer(text):
                    findings.append(f'{path.relative_to(BACKEND)} : {label} « {match.group(0).strip()[:40]} »')
        self.assertEqual(findings, [])

    def test_la_cle_de_production_ne_vient_que_de_l_environnement(self):
        for name in ('production.py', 'pi.py'):
            text = (BACKEND / 'config/settings' / name).read_text(encoding='utf-8')
            self.assertIn("SECRET_KEY = env('SECRET_KEY')", text, name)
