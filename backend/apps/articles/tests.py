# backend/apps/articles/tests.py
"""Tests CRUD de l'API articles (unités, catégories, articles) + isolation tenant."""
from apps.core.tests.crud_base import CompanyAPITestCase
from apps.articles.models import Article, Category, Unit


class UnitCRUDTests(CompanyAPITestCase):
    BASE = '/api/v1/articles/units/'

    def test_unit_crud_lifecycle(self):
        # Nom absent de DEFAULT_UNITS : chaque société est seedée à sa création
        # (companies.signals), un nom courant entrerait en collision.
        self.assert_crud_lifecycle(
            self.BASE,
            create_payload={'name': 'Barquette', 'category': 'Volume', 'type': 'reference'},
            update_payload={'name': 'Barquette 500g'},
        )

    def test_duplicate_unit_name_returns_400(self):
        """Un doublon (name, company) doit remonter en 400, pas en 500."""
        payload = {'name': 'Litre', 'category': 'Volume', 'type': 'reference'}
        # 'Litre' fait partie des unités seedées par défaut.
        self.assertTrue(Unit.objects.filter(company=self.company, name='Litre').exists())
        response = self.client.post(self.BASE, payload, format='json')
        self.assertEqual(response.status_code, 400, response.content)

    def test_default_units_seeded_for_new_company(self):
        """La création d'une société provisionne les unités par défaut."""
        from apps.articles.defaults import DEFAULT_UNITS

        self.assertEqual(
            Unit.objects.filter(company=self.company).count(), len(DEFAULT_UNITS),
        )

    def test_unit_tenant_isolation(self):
        foreign = Unit.objects.create(
            company=self.other_company, name='Kg', category='Poids', type='reference',
        )
        self.assert_tenant_isolated(self.BASE, foreign.id)


class CategoryCRUDTests(CompanyAPITestCase):
    BASE = '/api/v1/articles/categories/'

    def test_category_crud_lifecycle(self):
        self.assert_crud_lifecycle(
            self.BASE,
            create_payload={'name': 'Consommables'},
            update_payload={'name': 'Consommables Nettoyage'},
        )

    def test_category_tenant_isolation(self):
        foreign = Category.objects.create(company=self.other_company, name='Cat B')
        self.assert_tenant_isolated(self.BASE, foreign.id)


class ArticleCRUDTests(CompanyAPITestCase):
    BASE = '/api/v1/articles/articles/'

    def test_article_crud_lifecycle(self):
        self.assert_crud_lifecycle(
            self.BASE,
            create_payload={
                'name': 'Détergent sol',
                'article_type': 'consumable',
                'sale_price': '12.50',
                'cost': '7.00',
                'can_be_sold': True,
                'can_be_purchased': True,
            },
            update_payload={'name': 'Détergent sol 5L', 'sale_price': '15.000'},
        )

    def test_article_created_in_request_company(self):
        response = self.client.post(
            self.BASE, {'name': 'Article scopé', 'article_type': 'consumable'}, format='json',
        )
        self.assertEqual(response.status_code, 201, response.content)
        article = Article.objects.get(pk=response.data['id'])
        self.assertEqual(article.company_id, self.company.id)

    def test_article_tenant_isolation(self):
        foreign = Article.objects.create(company=self.other_company, name='Article B')
        self.assert_tenant_isolated(self.BASE, foreign.id)
