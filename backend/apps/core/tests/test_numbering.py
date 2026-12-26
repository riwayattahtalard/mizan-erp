"""Numérotation commune des pièces (apps.core.numbering)."""
from django.test import TestCase

from apps.contacts.models import Contact
from apps.core.numbering import next_number
from apps.core.tests.crud_base import make_company
from apps.helpdesk.models import Ticket


class NextNumberTestCase(TestCase):

    @classmethod
    def setUpTestData(cls):
        cls.company = make_company('A')
        cls.other = make_company('B')
        cls.contact = Contact.objects.create(company=cls.company, name='Client')

    def _tickets(self, *numbers, company=None):
        company = company or self.company
        # bulk_create contourne save() : on pose les numéros tels quels.
        Ticket.objects.bulk_create([
            Ticket(company=company, contact=self.contact, number=n, subject='x')
            for n in numbers])

    def _next(self, company=None):
        return next_number(Ticket, 'number', 'TK25/',
                           company_id=(company or self.company).id, width=4)

    def test_premier_numero(self):
        self.assertEqual(self._next(), 'TK25/0001')

    def test_suite_numerique_et_non_alphabetique(self):
        # En tri alphabétique, « TK25/9999 » passe devant « TK25/10000 ».
        self._tickets('TK25/9999', 'TK25/10000')
        self.assertEqual(self._next(), 'TK25/10001')

    def test_numero_mal_forme_ignore(self):
        # Avant, un numéro illisible relançait la série à 1 (doublon assuré).
        self._tickets('TK25/0007', 'TK25/7bis')
        self.assertEqual(self._next(), 'TK25/0008')

    def test_serie_propre_a_chaque_societe(self):
        self._tickets('TK25/0041')
        self.assertEqual(self._next(self.other), 'TK25/0001')

    def test_save_attribue_le_numero(self):
        ticket = Ticket.objects.create(
            company=self.company, contact=self.contact, subject='Panne')
        self.assertRegex(ticket.number, r'^TK\d{2}/0001$')
