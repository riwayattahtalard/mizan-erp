# backend/apps/contracts/tests.py
"""Tests CRUD de l'API contrats + isolation tenant.

Le catalogue « produits » a été fusionné dans les articles : ses tests
CRUD vivent désormais dans apps/articles/tests.py, sur l'unique
catalogue.
"""
from datetime import date

from apps.core.tests.crud_base import CompanyAPITestCase
from apps.contacts.models import Contact
from apps.contracts.models import Contract


class ContractCRUDTests(CompanyAPITestCase):
    BASE = '/api/v1/contracts/'

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.contact = Contact.objects.create(company=cls.company, name='Client Contrat')

    def test_contract_crud_lifecycle(self):
        self.assert_crud_lifecycle(
            self.BASE,
            create_payload={
                'contact': self.contact.id,
                'contract_number': 'CT-2026-001',
                'title': 'Contrat de nettoyage annuel',
                'contract_type': 'cleaning',
                'start_date': '2026-01-01',
                'end_date': '2026-12-31',
                'total_value': '12000.000',
                'payment_frequency': 'monthly',
            },
            update_payload={'title': 'Contrat de nettoyage annuel (révisé)', 'status': 'active'},
        )

    def test_contract_created_in_request_company(self):
        response = self.client.post(self.BASE, {
            'contact': self.contact.id,
            'contract_number': 'CT-2026-002',
            'title': 'Contrat scopé',
            'start_date': '2026-02-01',
        }, format='json')
        self.assertEqual(response.status_code, 201, response.content)
        contract = Contract.objects.get(pk=response.data['id'])
        self.assertEqual(contract.company_id, self.company.id)
        self.assertEqual(contract.created_by_id, self.user.id)

    def test_contract_tenant_isolation(self):
        foreign_contact = Contact.objects.create(company=self.other_company, name='Client B')
        foreign = Contract.objects.create(
            company=self.other_company, contact=foreign_contact,
            contract_number='CT-B-001', title='Contrat B', start_date=date(2026, 1, 1),
        )
        self.assert_tenant_isolated(self.BASE, foreign.id)


class ContractActivationTests(CompanyAPITestCase):
    """
    Un point d'entrée qui n'a jamais fonctionné, et que rien ne testait.

    ``activate`` levait un NameError (``timezone`` non importé) et renvoyait
    500 : la fonction n'était couverte par aucun test, d'où sa survie.

    Un second défaut du même genre a été trouvé puis rendu sans objet : le
    routeur enregistrait son catch-all ``r''`` avant ``passage-configs``, qui
    devenait injoignable. Le calendrier de passages a depuis été supprimé, ses
    données reversées dans les conventions client — le seul modèle que le
    planning et la facturation lisent réellement.
    """

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.contact = Contact.objects.create(company=cls.company, name='Client activation')

    def test_activer_un_contrat_brouillon(self):
        contrat = Contract.objects.create(
            company=self.company, contact=self.contact, contract_number='CT-ACT-1',
            title='À activer', start_date=date(2026, 1, 1), status='draft')

        response = self.client.post(f'/api/v1/contracts/{contrat.id}/activate/')

        self.assertEqual(response.status_code, 200, response.content)
        contrat.refresh_from_db()
        self.assertEqual(contrat.status, 'active')
        self.assertEqual(contrat.approved_by_id, self.user.id)
        self.assertIsNotNone(
            contrat.approved_at,
            "La date d'approbation doit être posée : c'est elle qui date "
            "l'engagement.",
        )

    def test_seul_un_brouillon_peut_etre_active(self):
        contrat = Contract.objects.create(
            company=self.company, contact=self.contact, contract_number='CT-ACT-2',
            title='Déjà actif', start_date=date(2026, 1, 1), status='active')

        response = self.client.post(f'/api/v1/contracts/{contrat.id}/activate/')

        self.assertEqual(response.status_code, 400, response.content)


class ContractLinesTests(CompanyAPITestCase):
    """L'écran Contrats écrit l'en-tête et les lignes en un seul appel."""

    BASE = '/api/v1/contracts/'

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        from apps.articles.models import Article
        cls.contact = Contact.objects.create(company=cls.company, name='Client Lignes')
        cls.article = Article.objects.create(company=cls.company, name='Nettoyage bureaux')
        cls.foreign_article = Article.objects.create(company=cls.other_company, name='Article B')

    def _create(self, **extra):
        payload = {
            'contact': self.contact.id, 'title': 'Entretien', 'start_date': '2026-01-01',
            'lines': [{'article': self.article.id, 'quantity': '2', 'unit_price': '150.00'}],
        }
        payload.update(extra)
        return self.client.post(self.BASE, payload, format='json')

    def test_lignes_ecrites_et_total_recalcule(self):
        response = self._create()
        self.assertEqual(response.status_code, 201, response.content)
        contract = Contract.objects.get(pk=response.data['id'])
        self.assertEqual(contract.lines.count(), 1)
        self.assertEqual(contract.total_value, 300)

        # La liste précharge les lignes : elle tombait sur l'ancien « product ».
        listing = self.client.get(self.BASE)
        self.assertEqual(listing.status_code, 200, listing.content)

    def test_mise_a_jour_remplace_les_lignes(self):
        contract_id = self._create().data['id']
        line_id = Contract.objects.get(pk=contract_id).lines.get().id
        response = self.client.patch(f'{self.BASE}{contract_id}/', {'lines': [
            {'id': line_id, 'article': self.article.id, 'quantity': '1', 'unit_price': '100.00'},
            {'article': self.article.id, 'quantity': '1', 'unit_price': '50.00'},
        ]}, format='json')
        self.assertEqual(response.status_code, 200, response.content)
        contract = Contract.objects.get(pk=contract_id)
        self.assertEqual(contract.lines.count(), 2)
        self.assertEqual(contract.total_value, 150)

        self.client.patch(f'{self.BASE}{contract_id}/', {'lines': []}, format='json')
        self.assertEqual(Contract.objects.get(pk=contract_id).lines.count(), 0)

    def test_numero_attribue_si_vide(self):
        response = self._create()
        self.assertRegex(response.data['contract_number'], r'^CTR\d{2}/0001$')

    def test_references_d_une_autre_societe_refusees(self):
        foreign_contact = Contact.objects.create(company=self.other_company, name='Client B')
        self.assertEqual(self._create(contact=foreign_contact.id).status_code, 400)
        response = self._create(lines=[
            {'article': self.foreign_article.id, 'quantity': '1', 'unit_price': '1'}])
        self.assertEqual(response.status_code, 400)
