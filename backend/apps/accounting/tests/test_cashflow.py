# backend/apps/accounting/tests/test_cashflow.py
"""Tests de la trésorerie prévisionnelle.

La prévision ne sert qu'à une chose : dire à quelle date l'argent manque. Les
tests portent donc sur ce qui rend cette date juste — le solde de départ, les
décaissements hors factures, et le découvert autorisé.
"""
from datetime import date, timedelta
from decimal import Decimal

from apps.accounting.cashflow import CashAccount, CashFlowEntry
from apps.accounting.services import reports
from apps.billing.models import Invoice, InvoiceItem
from apps.contacts.models import Contact
from apps.core.money import get_tnd_currency
from apps.core.tests.crud_base import CompanyAPITestCase


class TresorerieTestCase(CompanyAPITestCase):
    URL = '/api/v1/accounting/reports/cashflow-forecast/'

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.company.plan = 'enterprise'
        cls.company.save(update_fields=['plan'])
        cls.client_final = Contact.objects.create(
            company=cls.company, name='Client Tréso', is_customer=True)

    def _compte(self, solde='10000.000', **extra):
        champs = {'company': self.company, 'name': 'BIAT', 'balance': Decimal(solde),
                  'balance_date': date.today()}
        champs.update(extra)
        return CashAccount.objects.create(**champs)

    def _mouvement(self, **extra):
        champs = {'company': self.company, 'label': 'Salaires', 'direction': 'out',
                  'amount': Decimal('8000.000'), 'start_date': date.today(),
                  'recurrence': 'monthly'}
        champs.update(extra)
        return CashFlowEntry.objects.create(**champs)

    def previsions(self, weeks=12):
        return reports.cashflow_forecast(self.company, weeks)


class SoldeTests(TresorerieTestCase):

    def test_sans_compte_la_position_part_de_zero(self):
        rapport = self.previsions()
        self.assertEqual(rapport['opening_balance'], '0')

    def test_le_solde_de_depart_porte_la_courbe(self):
        """Une variation ne dit jamais si l'on va dans le mur."""
        self._compte('15000.000')
        rapport = self.previsions()
        self.assertEqual(Decimal(rapport['opening_balance']), Decimal('15000.000'))
        self.assertEqual(Decimal(rapport['series'][0]['cumulative']), Decimal('15000.000'))

    def test_plusieurs_comptes_s_additionnent(self):
        self._compte('10000.000', name='BIAT')
        self._compte('2500.000', name='Caisse', kind='cash')
        self.assertEqual(Decimal(self.previsions()['opening_balance']),
                         Decimal('12500.000'))

    def test_un_compte_inactif_est_ignore(self):
        self._compte('10000.000')
        self._compte('99999.000', name='Ancien', is_active=False)
        self.assertEqual(Decimal(self.previsions()['opening_balance']),
                         Decimal('10000.000'))

    def test_solde_perime_signale(self):
        """Une prévision bâtie sur un solde de deux mois est fausse ; le savoir vaut mieux."""
        self._compte('10000.000', balance_date=date.today() - timedelta(days=45))
        self.assertTrue(self.previsions()['balance_stale'])

    def test_solde_recent_non_signale(self):
        self._compte('10000.000', balance_date=date.today() - timedelta(days=3))
        self.assertFalse(self.previsions()['balance_stale'])


class MouvementsTests(TresorerieTestCase):

    def test_les_salaires_creusent_la_prevision(self):
        """Le plus gros décaissement du mois, absent des dettes fournisseurs."""
        self._compte('20000.000')
        sans = Decimal(self.previsions()['total_outflow'])

        self._mouvement()
        avec = Decimal(self.previsions()['total_outflow'])
        self.assertGreater(avec, sans)

    def test_recurrence_mensuelle_sur_l_horizon(self):
        self._mouvement(amount=Decimal('1000.000'))
        rapport = self.previsions(weeks=12)
        # Environ trois mois d'horizon : trois échéances attendues.
        self.assertGreaterEqual(Decimal(rapport['total_outflow']), Decimal('3000.000'))

    def test_mouvement_ponctuel(self):
        self._mouvement(recurrence='once', amount=Decimal('5000.000'),
                        start_date=date.today() + timedelta(days=10))
        rapport = self.previsions()
        self.assertEqual(Decimal(rapport['total_outflow']), Decimal('5000.000'))

    def test_encaissement_attendu(self):
        self._mouvement(direction='in', label='Subvention',
                        recurrence='once', amount=Decimal('7000.000'),
                        start_date=date.today() + timedelta(days=5))
        self.assertEqual(Decimal(self.previsions()['total_inflow']),
                         Decimal('7000.000'))

    def test_serie_terminee_ignoree(self):
        self._mouvement(end_date=date.today() - timedelta(days=1))
        self.assertEqual(Decimal(self.previsions()['total_outflow']), Decimal('0'))

    def test_mouvement_inactif_ignore(self):
        self._mouvement(is_active=False)
        self.assertEqual(Decimal(self.previsions()['total_outflow']), Decimal('0'))

    def test_le_pas_mensuel_se_cale_sur_le_dernier_jour(self):
        """Un salaire versé le 31 est versé le 28 en février, pas le 3 mars."""
        entree = self._mouvement(start_date=date(2026, 1, 31))
        dates = entree.occurrences(date(2026, 4, 30), depuis=date(2026, 1, 1))
        self.assertEqual(dates[:3],
                         [date(2026, 1, 31), date(2026, 2, 28), date(2026, 3, 31)])


class RuptureTests(TresorerieTestCase):

    def test_la_date_de_rupture_est_signalee(self):
        """La seule ligne du rapport qu'un dirigeant lit vraiment."""
        self._compte('1000.000')
        self._mouvement(recurrence='once', amount=Decimal('5000.000'),
                        start_date=date.today() + timedelta(days=3))

        rapport = self.previsions()
        self.assertIsNotNone(rapport['shortfall_week'])

    def test_pas_de_rupture_quand_la_position_tient(self):
        self._compte('50000.000')
        self._mouvement(recurrence='once', amount=Decimal('5000.000'),
                        start_date=date.today() + timedelta(days=3))
        self.assertIsNone(self.previsions()['shortfall_week'])

    def test_le_decouvert_autorise_recule_la_rupture(self):
        """Un solde négatif n'est une rupture que s'il dépasse ce que la banque accepte."""
        self._compte('1000.000', overdraft_limit=Decimal('10000.000'))
        self._mouvement(recurrence='once', amount=Decimal('5000.000'),
                        start_date=date.today() + timedelta(days=3))
        self.assertIsNone(self.previsions()['shortfall_week'])

    def test_les_creances_clients_alimentent_la_position(self):
        self._compte('0.000')
        facture = Invoice.objects.create(
            company=self.company, contact=self.client_final,
            currency=get_tnd_currency(), invoice_date=date.today(),
            due_date=date.today() + timedelta(days=20), status='open')
        InvoiceItem.objects.create(
            invoice=facture, description='Prestation', quantity=1,
            unit_price=Decimal('9000.000'), tax_rate=Decimal('0'))
        facture.save()

        self.assertGreater(Decimal(self.previsions()['total_inflow']), Decimal('0'))


class ApiTests(TresorerieTestCase):

    def test_compte_crud_lifecycle(self):
        self.assert_crud_lifecycle(
            '/api/v1/accounting/cash-accounts/',
            create_payload={'name': 'BIAT courant', 'kind': 'bank',
                            'balance': '12000.000',
                            'balance_date': date.today().isoformat()},
            update_payload={'balance': '11500.000'})

    def test_mouvement_crud_lifecycle(self):
        self.assert_crud_lifecycle(
            '/api/v1/accounting/cash-entries/',
            create_payload={'label': 'TVA mensuelle', 'direction': 'out',
                            'amount': '3200.000',
                            'start_date': date.today().isoformat(),
                            'recurrence': 'monthly'},
            update_payload={'amount': '3400.000'})

    def test_montant_negatif_refuse(self):
        """C'est le sens qui donne le signe, pas le montant."""
        reponse = self.client.post('/api/v1/accounting/cash-entries/', {
            'label': 'Erreur', 'direction': 'out', 'amount': '-500.000',
            'start_date': date.today().isoformat(),
        }, format='json')
        self.assertEqual(reponse.status_code, 400)

    def test_fin_avant_debut_refusee(self):
        reponse = self.client.post('/api/v1/accounting/cash-entries/', {
            'label': 'Incohérent', 'direction': 'out', 'amount': '500.000',
            'start_date': date.today().isoformat(),
            'end_date': (date.today() - timedelta(days=5)).isoformat(),
        }, format='json')
        self.assertEqual(reponse.status_code, 400)

    def test_le_rapport_sort_par_l_api(self):
        self._compte('10000.000')
        reponse = self.client.get(self.URL, {'weeks': 8})
        self.assertEqual(reponse.status_code, 200, reponse.content)
        self.assertEqual(reponse.data['opening_balance'], '10000.000')
        self.assertEqual(len(reponse.data['series']), 8)

    def test_isolation_des_comptes(self):
        etranger = CashAccount.objects.create(
            company=self.other_company, name='Voisin', balance=Decimal('999.000'))
        self.assert_tenant_isolated('/api/v1/accounting/cash-accounts/', etranger.id)
