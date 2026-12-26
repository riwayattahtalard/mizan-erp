"""
Garde-fou transverse : aucune route de lecture de l'API ne doit renvoyer 5xx.

Parcourt les URLs réellement enregistrées (routers DRF compris) et appelle
chaque route sans paramètre avec un admin authentifié sur une société. Une 404,
une 405 ou un 503 (capacité non installée) sont des réponses saines ; seules
les vraies erreurs serveur échouent.

Attrape les régressions qu'aucun test dédié ne couvre — un serializer qui
référence un champ absent du modèle, un `filterset_fields` obsolète, un import
cassé. Les routes à paramètre (`/{id}/`) restent du ressort des tests métier.
"""
from django.urls import get_resolver, URLPattern, URLResolver

from apps.core.tests.crud_base import CompanyAPITestCase


def _collect(resolver=None, prefix=''):
    """Aplatit l'arbre des URLs en une liste de motifs."""
    resolver = resolver or get_resolver()
    routes = []
    for entry in resolver.url_patterns:
        if isinstance(entry, URLResolver):
            routes += _collect(entry, prefix + str(entry.pattern))
        elif isinstance(entry, URLPattern):
            routes.append(prefix + str(entry.pattern))
    return routes


def _to_url(pattern):
    """Convertit un motif Django/DRF en URL appelable, ou None si paramétré."""
    if not pattern.startswith('api/'):
        return None
    # Routes à paramètre : on ne peut pas deviner d'identifiant valide.
    if '<' in pattern:
        return None
    # Les routers DRF exposent des regex : on retire les ancres et l'échappement.
    url = pattern.replace('\\.', '.').replace('\\Z', '').replace('$', '')
    return '/' + url.replace('^', '').replace('\\', '')


class SmokeAllEndpoints(CompanyAPITestCase):
    """Aucun endpoint de lecture ne doit renvoyer 5xx."""

    def test_no_endpoint_returns_5xx(self):
        seen, failures, checked = set(), [], 0

        for pattern in _collect():
            url = _to_url(pattern)
            if url is None or url in seen:
                continue
            seen.add(url)
            checked += 1

            try:
                response = self.client.get(url)
            except Exception as exc:  # noqa: BLE001 — toute exception est un échec
                failures.append((url, f'{type(exc).__name__}: {exc}'))
                continue

            # 503 = capacité délibérément absente de cette instance (PDF sans
            # WeasyPrint, par exemple). C'est une réponse construite, pas un
            # plantage : la vue a détecté le manque et l'a annoncé. Les 500,
            # 502 et 504 restent des échecs.
            if response.status_code >= 500 and response.status_code != 503:
                failures.append((url, response.status_code))

        # Filet de sécurité : si la découverte casse, le test ne doit pas
        # passer en vert en n'ayant rien testé.
        self.assertGreater(checked, 100, 'découverte des routes anormalement basse')
        self.assertEqual(
            failures, [],
            f'{len(failures)}/{checked} endpoints en erreur serveur : {failures}',
        )


class PdfDegradationTests(CompanyAPITestCase):
    """Une dépendance PDF absente doit produire un 503, jamais un 500.

    WeasyPrint est volontairement hors de certaines images (Celery) pour les
    alléger. Répondre 500 laisserait croire à un bug là où il suffit
    d'installer un paquet — et masquerait les vraies pannes dans le bruit.
    """

    def test_generator_reports_its_availability(self):
        from apps.core.utils.pdf import PDFGenerator

        self.assertIsInstance(PDFGenerator.is_available(), bool)
        self.assertIn('WeasyPrint', PDFGenerator.unavailable_message())

    def test_monthly_tax_pdf_never_returns_500(self):
        response = self.client.get('/api/v1/accounting/reports/monthly-tax/pdf/')
        self.assertNotEqual(response.status_code, 500)
        self.assertIn(response.status_code, (200, 400, 503))
        if response.status_code == 503:
            self.assertIn('WeasyPrint', response.data['error'])
