# backend/apps/projects/tests_client_profitability.py
"""Rentabilité par client.

La rentabilité par projet répond à « ce chantier a-t-il été rentable ». Celle-ci
répond à « ce client me rapporte-t-il quelque chose », qui est la question d'une
activité récurrente — un cabinet, un contrat de maintenance, un forfait mensuel.
Les tests portent sur ce qui distingue les deux lectures.
"""
from datetime import date, timedelta
from decimal import Decimal

from apps.billing.models import Invoice, InvoiceItem
from apps.contacts.models import Contact
from apps.core.money import get_tnd_currency
from apps.core.tests.crud_base import CompanyAPITestCase
from apps.projects import services
from apps.projects.models import Project, TimeEntry


class RentabiliteClientTestCase(CompanyAPITestCase):
    URL = '/api/v1/projects/client-profitability/'

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.company.plan = 'enterprise'
        cls.company.save(update_fields=['plan'])
        cls.rentable = Contact.objects.create(
            company=cls.company, name='Telecom', is_customer=True)
        cls.deficitaire = Contact.objects.create(
            company=cls.company, name='Clinique El Amen', is_customer=True)

    def _projet(self, client, code):
        return Project.objects.create(
            company=self.company, code=code, name=f'Dossier {code}', client=client)

    def _facturer(self, client, montant, jour=None):
        facture = Invoice.objects.create(
            company=self.company, contact=client, currency=get_tnd_currency(),
            invoice_date=jour or date.today(),
            due_date=(jour or date.today()) + timedelta(days=30), status='open')
        InvoiceItem.objects.create(
            invoice=facture, description='Honoraires', quantity=1,
            unit_price=Decimal(str(montant)), tax_rate=Decimal('0'))
        facture.save()
        return facture

    def _pointer(self, projet, minutes, cout_horaire, prix_horaire=0,
                 facturable=True, jour=None):
        return TimeEntry.objects.create(
            company=self.company, project=projet, user=self.user,
            date=jour or date.today(), minutes=minutes,
            cost_rate=Decimal(str(cout_horaire)),
            billing_rate=Decimal(str(prix_horaire)), is_billable=facturable)

    def rapport(self, **kwargs):
        return services.client_profitability(self.company.id, **kwargs)


class CalculTests(RentabiliteClientTestCase):

    def test_marge_par_client(self):
        projet = self._projet(self.rentable, 'P1')
        self._facturer(self.rentable, 6000)
        self._pointer(projet, minutes=1200, cout_horaire=50)   # 20 h × 50 = 1000

        ligne = next(l for l in self.rapport()['rows']
                     if l['contact_id'] == self.rentable.id)
        self.assertEqual(ligne['invoiced'], Decimal('6000.000'))
        self.assertEqual(ligne['labour_cost'], Decimal('1000.000'))
        self.assertEqual(ligne['margin'], Decimal('5000.000'))
        self.assertEqual(ligne['hours_total'], 20.0)

    def test_taux_horaire_reellement_obtenu(self):
        """Le seul chiffre qui compare deux dossiers de tailles différentes."""
        projet = self._projet(self.rentable, 'P1')
        self._facturer(self.rentable, 3000)
        self._pointer(projet, minutes=1800, cout_horaire=40)   # 30 h

        ligne = next(l for l in self.rapport()['rows']
                     if l['contact_id'] == self.rentable.id)
        self.assertEqual(ligne['effective_hourly_rate'], Decimal('100.000'))

    def test_un_avoir_vient_en_deduction(self):
        """Le compter positivement gonflerait le chiffre d'affaires au remboursement."""
        self._facturer(self.rentable, 5000)
        avoir = Invoice.objects.create(
            company=self.company, contact=self.rentable, currency=get_tnd_currency(),
            document_type='credit_note', invoice_date=date.today(),
            due_date=date.today(), status='open')
        InvoiceItem.objects.create(
            invoice=avoir, description='Avoir', quantity=1,
            unit_price=Decimal('1000.000'), tax_rate=Decimal('0'))
        avoir.save()

        ligne = next(l for l in self.rapport()['rows']
                     if l['contact_id'] == self.rentable.id)
        self.assertEqual(ligne['invoiced'], Decimal('4000.000'))

    def test_les_clients_deficitaires_sont_comptes_et_remontent_en_tete(self):
        """La seule chose qu'on lit vraiment en ouvrant l'écran."""
        rentable = self._projet(self.rentable, 'P1')
        self._facturer(self.rentable, 6000)
        self._pointer(rentable, minutes=600, cout_horaire=50)

        perdant = self._projet(self.deficitaire, 'P2')
        self._facturer(self.deficitaire, 800)
        self._pointer(perdant, minutes=3000, cout_horaire=60)   # 50 h × 60 = 3000

        rapport = self.rapport()
        self.assertEqual(rapport['losing_clients'], 1)
        self.assertEqual(rapport['rows'][0]['contact_id'], self.deficitaire.id)
        self.assertLess(rapport['rows'][0]['margin'], 0)

    def test_un_client_sans_projet_apparait_quand_meme(self):
        """Une relation peut coûter zéro heure suivie et rapporter des honoraires."""
        self._facturer(self.rentable, 2400)
        ligne = next(l for l in self.rapport()['rows']
                     if l['contact_id'] == self.rentable.id)
        self.assertEqual(ligne['invoiced'], Decimal('2400.000'))
        self.assertEqual(ligne['hours_total'], 0.0)
        self.assertIsNone(ligne['effective_hourly_rate'])

    def test_le_temps_non_affecte_est_isole_pas_reparti(self):
        """Une clé de répartition inventée donnerait un chiffre faux à chaque ligne."""
        interne = Project.objects.create(
            company=self.company, code='INT', name='Interne', client=None)
        self._pointer(interne, minutes=1200, cout_horaire=50, facturable=False)
        self._facturer(self.rentable, 6000)

        rapport = self.rapport()
        non_affecte = next(l for l in rapport['rows'] if l['contact_id'] is None)
        self.assertEqual(non_affecte['hours_total'], 20.0)
        self.assertEqual(non_affecte['margin'], Decimal('-1000.000'))

        # Le client facturé n'a pas hérité de ces heures.
        client = next(l for l in rapport['rows'] if l['contact_id'] == self.rentable.id)
        self.assertEqual(client['hours_total'], 0.0)

    def test_heures_facturables_distinguees(self):
        projet = self._projet(self.rentable, 'P1')
        self._pointer(projet, minutes=600, cout_horaire=50, prix_horaire=120)
        self._pointer(projet, minutes=300, cout_horaire=50, facturable=False)

        ligne = next(l for l in self.rapport()['rows']
                     if l['contact_id'] == self.rentable.id)
        self.assertEqual(ligne['hours_total'], 15.0)
        self.assertEqual(ligne['hours_billable'], 10.0)
        self.assertEqual(ligne['billable_value'], Decimal('1200.000'))

    def test_bornes_de_periode(self):
        projet = self._projet(self.rentable, 'P1')
        vieux = date.today() - timedelta(days=400)
        self._facturer(self.rentable, 9000, jour=vieux)
        self._pointer(projet, minutes=600, cout_horaire=50, jour=vieux)
        self._facturer(self.rentable, 1000)

        rapport = self.rapport(date_from=date.today() - timedelta(days=30),
                               date_to=date.today())
        ligne = next(l for l in rapport['rows'] if l['contact_id'] == self.rentable.id)
        self.assertEqual(ligne['invoiced'], Decimal('1000.000'))
        self.assertEqual(ligne['hours_total'], 0.0)

    def test_totaux(self):
        projet = self._projet(self.rentable, 'P1')
        self._facturer(self.rentable, 6000)
        self._pointer(projet, minutes=1200, cout_horaire=50)

        totaux = self.rapport()['totals']
        self.assertEqual(totaux['invoiced'], Decimal('6000.000'))
        self.assertEqual(totaux['labour_cost'], Decimal('1000.000'))
        self.assertEqual(totaux['margin'], Decimal('5000.000'))


class ApiTests(RentabiliteClientTestCase):

    def test_par_l_api(self):
        projet = self._projet(self.rentable, 'P1')
        self._facturer(self.rentable, 6000)
        self._pointer(projet, minutes=1200, cout_horaire=50)

        reponse = self.client.get(self.URL)
        self.assertEqual(reponse.status_code, 200, reponse.content)
        self.assertIn('rows', reponse.data)
        self.assertEqual(reponse.data['losing_clients'], 0)

    def test_filtre_sur_un_client(self):
        self._facturer(self.rentable, 6000)
        self._facturer(self.deficitaire, 800)

        reponse = self.client.get(self.URL, {'contacts': str(self.rentable.id)})
        ids = {l['contact_id'] for l in reponse.data['rows'] if l['contact_id']}
        self.assertEqual(ids, {self.rentable.id})

    def test_isolation_multi_societe(self):
        etranger = Contact.objects.create(
            company=self.other_company, name='Voisin', is_customer=True)
        Invoice.objects.create(
            company=self.other_company, contact=etranger, currency=get_tnd_currency(),
            invoice_date=date.today(), due_date=date.today(), status='open')

        reponse = self.client.get(self.URL)
        noms = {l['contact_name'] for l in reponse.data['rows']}
        self.assertNotIn('Voisin', noms)
