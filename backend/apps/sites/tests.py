# backend/apps/sites/tests.py
"""Tests CRUD de l'API sites (sites, catégories de sites) + isolation tenant."""
from apps.core.tests.crud_base import CompanyAPITestCase
from apps.sites.models import Site, SiteCategory


class SiteCRUDTests(CompanyAPITestCase):
    BASE = '/api/v1/sites/'

    def test_site_crud_lifecycle(self):
        self.assert_crud_lifecycle(
            self.BASE,
            create_payload={
                'code': 'S001',
                'designation': 'Agence Tunis Centre',
                'city': 'Tunis',
                'site_type': 'office',
            },
            update_payload={'designation': 'Agence Tunis Lac', 'city': 'Les Berges du Lac'},
        )

    def test_site_created_in_request_company(self):
        response = self.client.post(
            self.BASE, {'code': 'S002', 'designation': 'Site scopé'}, format='json',
        )
        self.assertEqual(response.status_code, 201, response.content)
        site = Site.objects.get(pk=response.data['id'])
        self.assertEqual(site.company_id, self.company.id)

    def test_site_tenant_isolation(self):
        foreign = Site.objects.create(
            company=self.other_company, code='SB01', designation='Site B',
        )
        self.assert_tenant_isolated(self.BASE, foreign.id)


class SiteCategoryCRUDTests(CompanyAPITestCase):
    BASE = '/api/v1/sites/categories/'

    def test_site_category_crud_lifecycle(self):
        self.assert_crud_lifecycle(
            self.BASE,
            create_payload={'name': 'Agences', 'color': '#00FF00'},
            update_payload={'name': 'Agences bancaires'},
        )

    def test_site_category_tenant_isolation(self):
        foreign = SiteCategory.objects.create(company=self.other_company, name='Cat B')
        self.assert_tenant_isolated(self.BASE, foreign.id)
