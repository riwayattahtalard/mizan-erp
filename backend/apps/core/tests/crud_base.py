# backend/apps/core/tests/crud_base.py
"""
Base commune des tests CRUD d'API.

Fournit deux sociétés (la nôtre + une société tierce), un admin authentifié
avec toutes les permissions métier, et un helper ``assert_crud_lifecycle``
qui déroule le cycle complet create -> list -> retrieve -> update -> delete
sur un endpoint DRF, plus un helper d'isolation multi-tenant.
"""
from rest_framework.test import APIClient, APITestCase

from apps.companies.models import Company
from apps.users.models import User, UserCompanyRole


def make_company(suffix):
    return Company.objects.create(
        name=f'Company {suffix}',
        legal_name=f'Company {suffix} SARL',
        registration_number=f'RC-{suffix}',
        tax_id=f'TAX-{suffix}',
    )


def make_admin(company, username):
    user = User.objects.create_user(
        username=username, email=f'{username}@example.com', password='pw',
        default_company=company,
    )
    UserCompanyRole.objects.create(
        user=user, company=company, role='company_admin', is_active=True,
        can_create_contacts=True, can_edit_contacts=True, can_delete_contacts=True,
        can_manage_users=True, can_view_financials=True, can_export_data=True,
        can_manage_sites=True, can_manage_contracts=True,
        can_see_all_contacts=True, can_assign_contacts=True,
    )
    return user


class CompanyAPITestCase(APITestCase):
    """Deux tenants + client API authentifié sur ``self.company``."""

    @classmethod
    def setUpTestData(cls):
        cls.company = make_company('A')
        cls.other_company = make_company('B')
        cls.user = make_admin(cls.company, 'admin_a')
        cls.other_user = make_admin(cls.other_company, 'admin_b')

    def setUp(self):
        self.client = APIClient()
        self.client.force_authenticate(self.user)
        self.client.credentials(HTTP_X_COMPANY_ID=str(self.company.id))

    # ---- Helpers génériques --------------------------------------------

    @staticmethod
    def _results(data):
        """Supporte les réponses paginées ({results: []}) et non paginées."""
        return data['results'] if isinstance(data, dict) and 'results' in data else data

    def assert_crud_lifecycle(self, base_url, create_payload, update_payload,
                              deletable=True):
        """Déroule le cycle CRUD complet et retourne l'id de l'objet créé."""
        # CREATE
        response = self.client.post(base_url, create_payload, format='json')
        self.assertEqual(response.status_code, 201,
                         f'POST {base_url} -> {response.status_code}: {response.content}')
        obj_id = response.data['id']

        # LIST
        response = self.client.get(base_url)
        self.assertEqual(response.status_code, 200,
                         f'GET {base_url} -> {response.status_code}: {response.content}')
        ids = [row['id'] for row in self._results(response.data)]
        self.assertIn(obj_id, ids)

        # RETRIEVE
        detail_url = f'{base_url}{obj_id}/'
        response = self.client.get(detail_url)
        self.assertEqual(response.status_code, 200,
                         f'GET {detail_url} -> {response.status_code}: {response.content}')

        # UPDATE (partial)
        response = self.client.patch(detail_url, update_payload, format='json')
        self.assertEqual(response.status_code, 200,
                         f'PATCH {detail_url} -> {response.status_code}: {response.content}')
        for field, expected in update_payload.items():
            if field in response.data:
                self.assertEqual(str(response.data[field]), str(expected),
                                 f'{field} non mis à jour sur {detail_url}')

        if not deletable:
            return obj_id

        # DELETE
        response = self.client.delete(detail_url)
        self.assertIn(response.status_code, (200, 204),
                      f'DELETE {detail_url} -> {response.status_code}: {response.content}')

        # L'objet ne doit plus exister.
        response = self.client.get(detail_url)
        self.assertEqual(response.status_code, 404)
        return obj_id

    def assert_tenant_isolated(self, base_url, foreign_obj_id):
        """Un objet d'une autre société n'apparaît ni en liste ni en détail."""
        response = self.client.get(base_url)
        self.assertEqual(response.status_code, 200)
        ids = [row['id'] for row in self._results(response.data)]
        self.assertNotIn(foreign_obj_id, ids,
                         f'{base_url} expose un objet du tenant B')

        response = self.client.get(f'{base_url}{foreign_obj_id}/')
        self.assertEqual(response.status_code, 404,
                         f'{base_url}{foreign_obj_id}/ accessible depuis le tenant A')
