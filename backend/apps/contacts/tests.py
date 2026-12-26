# backend/apps/contacts/tests.py
"""Tests CRUD de l'API contacts (contacts, catégories, tags) + isolation tenant."""
from apps.core.tests.crud_base import CompanyAPITestCase
from apps.contacts.models import Contact, ContactCategory


class ContactCRUDTests(CompanyAPITestCase):
    BASE = '/api/v1/contacts/'

    def test_contact_crud_lifecycle(self):
        self.assert_crud_lifecycle(
            self.BASE,
            create_payload={
                'name': 'Client Alpha',
                'email': 'alpha@example.com',
                'phone': '71000000',
                'is_customer': True,
                'client_type': 'societe',
            },
            update_payload={'name': 'Client Alpha Modifié', 'city': 'Tunis'},
        )

    def test_contact_created_in_request_company(self):
        response = self.client.post(self.BASE, {'name': 'Scopé'}, format='json')
        self.assertEqual(response.status_code, 201, response.content)
        contact = Contact.objects.get(pk=response.data['id'])
        self.assertEqual(contact.company_id, self.company.id)
        self.assertEqual(contact.created_by_id, self.user.id)

    def test_contact_tenant_isolation(self):
        foreign = Contact.objects.create(company=self.other_company, name='Client B')
        self.assert_tenant_isolated(self.BASE, foreign.id)


    def test_new_contact_defaults_to_active_customer(self):
        response = self.client.post(self.BASE, {'name': 'Sans statut'}, format='json')
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(response.data['status'], 'customer')

    def test_prospect_statuses_rejected(self):
        for status in ('lead', 'prospect'):
            response = self.client.post(self.BASE, {'name': 'X', 'status': status}, format='json')
            self.assertEqual(response.status_code, 400, status)

    def test_search_ignores_spaces_and_dots_in_acronyms(self):
        for name in ('A B C D', 'X.Y.Z', 'XYZ SERVICES', 'Autre'):
            Contact.objects.create(company=self.company, name=name)

        def names(term):
            response = self.client.get(self.BASE, {'search': term})
            self.assertEqual(response.status_code, 200, response.content)
            return [c['name'] for c in response.data['results']]

        self.assertEqual(names('abcd'), ['A B C D'])
        self.assertEqual(sorted(names('XYZ')), ['X.Y.Z', 'XYZ SERVICES'])
        self.assertEqual(names('Xyzserv'), ['XYZ SERVICES'])
        # Le sigle exact passe devant : le panneau du planning n'affiche que
        # les premiers résultats, et « A B C D » / « X Y Z » y étaient noyés
        # (chaque lettre isolée matche presque tout le répertoire).
        self.assertEqual(names('A B C D')[0], 'A B C D')
        self.assertEqual(names('x y z')[0], 'X.Y.Z')
        self.assertEqual(names('xyz')[:2], ['X.Y.Z', 'XYZ SERVICES'])

    def test_search_keeps_requested_ordering_within_rank(self):
        for name in ('Pharma B', 'Pharma A', 'Pharma C'):
            Contact.objects.create(company=self.company, name=name)
        response = self.client.get(self.BASE, {'search': 'pharma', 'ordering': 'name'})
        self.assertEqual([c['name'] for c in response.data['results']],
                         ['Pharma A', 'Pharma B', 'Pharma C'])

    def test_customer_code_numbered_automatically(self):
        Contact.objects.create(company=self.company, name='Ancien', is_customer=True,
                               customer_code='411101143')
        r = self.client.post(self.BASE, {'name': 'Nouveau client', 'is_customer': True}, format='json')
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(r.data['customer_code'], '411101144')
        r = self.client.post(self.BASE, {'name': 'Suivant', 'is_customer': True}, format='json')
        self.assertEqual(r.data['customer_code'], '411101145')

    def test_customer_code_kept_when_typed_and_absent_for_suppliers(self):
        r = self.client.post(self.BASE, {'name': 'Saisi', 'is_customer': True,
                                         'customer_code': 'C-01'}, format='json')
        self.assertEqual(r.data['customer_code'], 'C-01')
        r = self.client.post(self.BASE, {'name': 'Fournisseur', 'is_supplier': True}, format='json')
        self.assertEqual(r.data['customer_code'], '')

    def test_customer_code_given_when_contact_becomes_customer(self):
        c = Contact.objects.create(company=self.company, name='Prospect devenu client')
        self.assertEqual(c.customer_code, '')
        c.is_customer = True
        c.save(update_fields=['is_customer'])
        c.refresh_from_db()
        self.assertEqual(c.customer_code, '411100001')

class ContactCategoryCRUDTests(CompanyAPITestCase):
    BASE = '/api/v1/contacts/categories/'

    def test_category_crud_lifecycle(self):
        self.assert_crud_lifecycle(
            self.BASE,
            create_payload={'name': 'VIP', 'color': '#FF0000'},
            update_payload={'name': 'VIP Or'},
        )

    def test_category_tenant_isolation(self):
        foreign = ContactCategory.objects.create(company=self.other_company, name='Cat B')
        self.assert_tenant_isolated(self.BASE, foreign.id)


class ContactTagCRUDTests(CompanyAPITestCase):
    BASE = '/api/v1/contacts/tags/'

    def test_tag_crud_lifecycle(self):
        self.assert_crud_lifecycle(
            self.BASE,
            create_payload={'name': 'Prioritaire'},
            update_payload={'name': 'Urgent'},
        )
