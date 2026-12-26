# backend/apps/accounting/tests/test_budget.py
"""Tests du suivi budgétaire.

La distinction **consommé / engagé** porte tout l'intérêt du module : une
entreprise qui ne suit que le consommé découvre son dépassement un mois après
l'avoir commis, quand la commande est déjà partie.
"""
from datetime import date, timedelta
from decimal import Decimal

from apps.accounting.budget import Budget, BudgetLine
from apps.accounting.models import JournalEntry, JournalEntryLine, LedgerAccount
from apps.accounting.services import budget_tracking
from apps.articles.models import Article, Category
from apps.contacts.models import Contact
from apps.core.tests.crud_base import CompanyAPITestCase
from apps.purchasing.models import PurchaseOrder, PurchaseOrderItem


class BudgetTestCase(CompanyAPITestCase):
    BASE = '/api/v1/accounting/budgets/'

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.company.plan = 'enterprise'
        cls.company.save(update_fields=['plan'])
        cls.achats = LedgerAccount.objects.create(
            company=cls.company, code='606', name='Achats non stockés')
        cls.ventes = LedgerAccount.objects.create(
            company=cls.company, code='706', name='Prestations')
        cls.tiers = LedgerAccount.objects.create(
            company=cls.company, code='401', name='Fournisseurs')
        cls.fournisseur = Contact.objects.create(
            company=cls.company, name='Fournisseur Budget', is_supplier=True)

    def _budget(self, **extra):
        champs = {
            'company': self.company, 'name': 'Budget 2026', 'fiscal_year': '2026',
            'start_date': date(2026, 1, 1), 'end_date': date(2026, 12, 31),
        }
        champs.update(extra)
        return Budget.objects.create(**champs)

    def _ligne(self, budget, prefixe='60', montant='10000', **extra):
        champs = {'budget': budget, 'account_prefix': prefixe,
                  'label': 'Achats', 'amount': Decimal(montant)}
        champs.update(extra)
        return BudgetLine.objects.create(**champs)

    def _depense(self, montant, jour=None, compte=None):
        entree = JournalEntry.objects.create(
            company=self.company, date=jour or date(2026, 3, 1), journal='OD',
            label='Achat', is_posted=True)
        JournalEntryLine.objects.create(
            entry=entree, account=compte or self.achats, label='l',
            debit=Decimal(str(montant)), credit=Decimal('0'))
        JournalEntryLine.objects.create(
            entry=entree, account=self.tiers, label='l',
            debit=Decimal('0'), credit=Decimal(str(montant)))
        return entree

    def _commande(self, montant, statut='sent'):
        categorie = Category.objects.create(
            company=self.company, name='Consommables', expense_account=self.achats)
        article = Article.objects.create(
            company=self.company, name='Détergent', category=categorie)
        commande = PurchaseOrder.objects.create(
            company=self.company, supplier=self.fournisseur,
            order_date=date(2026, 4, 1), status=statut,
            total_amount=Decimal(str(montant)))
        PurchaseOrderItem.objects.create(
            purchase_order=commande, article=article, description='Détergent',
            quantity=Decimal('1'), unit_cost=Decimal(str(montant)),
            line_total=Decimal(str(montant)))
        return commande


class SuiviTests(BudgetTestCase):

    def test_consomme_depuis_la_comptabilite(self):
        budget = self._budget()
        self._ligne(budget, '60', '10000')
        self._depense(3000)

        etat = budget_tracking.track(budget, date(2026, 12, 31))
        ligne = etat['lines'][0]
        self.assertEqual(Decimal(ligne['consumed']), Decimal('3000.000'))
        self.assertEqual(Decimal(ligne['available']), Decimal('7000.000'))
        self.assertEqual(ligne['status'], 'ok')

    def test_engage_depuis_les_commandes_non_facturees(self):
        """L'argent déjà dû qui n'apparaît dans aucun état financier."""
        budget = self._budget()
        self._ligne(budget, '60', '10000')
        self._commande(4000)

        ligne = budget_tracking.track(budget, date(2026, 12, 31))['lines'][0]
        self.assertEqual(Decimal(ligne['consumed']), Decimal('0.000'))
        self.assertEqual(Decimal(ligne['committed']), Decimal('4000.000'))
        self.assertEqual(Decimal(ligne['available']), Decimal('6000.000'))

    def test_une_commande_brouillon_n_engage_rien(self):
        budget = self._budget()
        self._ligne(budget, '60', '10000')
        self._commande(4000, statut='draft')

        ligne = budget_tracking.track(budget, date(2026, 12, 31))['lines'][0]
        self.assertEqual(Decimal(ligne['committed']), Decimal('0.000'))

    def test_seuil_d_alerte(self):
        """Être prévenu avant, pas constater après."""
        budget = self._budget()
        self._ligne(budget, '60', '10000', alert_threshold_pct=80)
        self._depense(8500)

        ligne = budget_tracking.track(budget, date(2026, 12, 31))['lines'][0]
        self.assertEqual(ligne['status'], 'warning')
        self.assertEqual(budget_tracking.track(budget, date(2026, 12, 31))['warning'], 1)

    def test_depassement(self):
        budget = self._budget()
        self._ligne(budget, '60', '10000')
        self._depense(12000)

        etat = budget_tracking.track(budget, date(2026, 12, 31))
        self.assertEqual(etat['lines'][0]['status'], 'over')
        self.assertEqual(Decimal(etat['lines'][0]['available']), Decimal('-2000.000'))
        self.assertEqual(etat['over_budget'], 1)

    def test_un_budget_de_recettes_compte_a_l_envers(self):
        """Prendre le solde brut donnerait un budget de recettes toujours négatif."""
        budget = self._budget()
        self._ligne(budget, '70', '50000')

        entree = JournalEntry.objects.create(
            company=self.company, date=date(2026, 5, 1), journal='OD',
            label='Vente', is_posted=True)
        JournalEntryLine.objects.create(
            entry=entree, account=self.ventes, label='l',
            debit=Decimal('0'), credit=Decimal('20000'))

        ligne = budget_tracking.track(budget, date(2026, 12, 31))['lines'][0]
        self.assertEqual(Decimal(ligne['consumed']), Decimal('20000.000'))

    def test_les_depenses_hors_periode_ne_comptent_pas(self):
        budget = self._budget()
        self._ligne(budget, '60', '10000')
        self._depense(5000, jour=date(2025, 6, 1))

        ligne = budget_tracking.track(budget, date(2026, 12, 31))['lines'][0]
        self.assertEqual(Decimal(ligne['consumed']), Decimal('0.000'))


class EngagementTests(BudgetTestCase):

    def test_sans_budget_la_depense_passe_et_le_dit(self):
        """« Pas de budget » est une information, pas une exception."""
        resultat = budget_tracking.check_commitment(
            self.company, '606', Decimal('5000'), on=date(2026, 6, 1))
        self.assertFalse(resultat['budgeted'])
        self.assertTrue(resultat['allowed'])

    def test_depense_dans_l_enveloppe(self):
        budget = self._budget()
        self._ligne(budget, '60', '10000')
        resultat = budget_tracking.check_commitment(
            self.company, '606', Decimal('3000'), on=date(2026, 6, 1))
        self.assertTrue(resultat['budgeted'])
        self.assertTrue(resultat['allowed'])

    def test_depassement_averti_mais_autorise(self):
        """Un mur qu'on ne peut pas lever produit des contournements."""
        budget = self._budget()
        self._ligne(budget, '60', '10000')
        self._depense(9000)

        resultat = budget_tracking.check_commitment(
            self.company, '606', Decimal('5000'), on=date(2026, 6, 1))
        self.assertTrue(resultat['allowed'])
        self.assertFalse(resultat['blocking'])
        self.assertEqual(Decimal(resultat['over_by']), Decimal('4000.000'))

    def test_ligne_bloquante(self):
        budget = self._budget()
        self._ligne(budget, '60', '10000', is_blocking=True)
        self._depense(9000)

        resultat = budget_tracking.check_commitment(
            self.company, '606', Decimal('5000'), on=date(2026, 6, 1))
        self.assertFalse(resultat['allowed'])
        self.assertTrue(resultat['blocking'])

    def test_le_poste_le_plus_precis_l_emporte(self):
        budget = self._budget()
        self._ligne(budget, '6', '100000')
        self._ligne(budget, '606', '500')

        resultat = budget_tracking.check_commitment(
            self.company, '6061', Decimal('800'), on=date(2026, 6, 1))
        self.assertEqual(resultat['line']['account_prefix'], '606')
        self.assertEqual(Decimal(resultat['over_by']), Decimal('300.000'))

    def test_budget_inactif_ignore(self):
        budget = self._budget(is_active=False)
        self._ligne(budget, '60', '10')
        resultat = budget_tracking.check_commitment(
            self.company, '606', Decimal('5000'), on=date(2026, 6, 1))
        self.assertFalse(resultat['budgeted'])


class ApiTests(BudgetTestCase):

    def _payload(self, **extra):
        base = {
            'name': 'Budget 2026', 'fiscal_year': '2026',
            'start_date': '2026-01-01', 'end_date': '2026-12-31',
            'lines': [{'account_prefix': '60', 'label': 'Achats', 'amount': '10000.000'}],
        }
        base.update(extra)
        return base

    def test_budget_crud_lifecycle(self):
        self.assert_crud_lifecycle(
            self.BASE, create_payload=self._payload(),
            update_payload={'name': 'Budget 2026 révisé'})

    def test_budget_sans_ligne_refuse(self):
        reponse = self.client.post(self.BASE, self._payload(lines=[]), format='json')
        self.assertEqual(reponse.status_code, 400)

    def test_deux_lignes_sur_le_meme_poste_refusees(self):
        reponse = self.client.post(self.BASE, self._payload(lines=[
            {'account_prefix': '60', 'label': 'A', 'amount': '100'},
            {'account_prefix': '60', 'label': 'B', 'amount': '200'},
        ]), format='json')
        self.assertEqual(reponse.status_code, 400)

    def test_poste_non_numerique_refuse(self):
        reponse = self.client.post(self.BASE, self._payload(lines=[
            {'account_prefix': 'achats', 'label': 'A', 'amount': '100'},
        ]), format='json')
        self.assertEqual(reponse.status_code, 400)

    def test_fin_avant_debut_refusee(self):
        reponse = self.client.post(
            self.BASE, self._payload(end_date='2025-12-31'), format='json')
        self.assertEqual(reponse.status_code, 400)

    def test_suivi_par_l_api(self):
        budget = self._budget()
        self._ligne(budget, '60', '10000')
        self._depense(2000)

        reponse = self.client.get(f'{self.BASE}{budget.id}/tracking/',
                                  {'as_of': '2026-12-31'})
        self.assertEqual(reponse.status_code, 200, reponse.content)
        self.assertEqual(Decimal(reponse.data['totals']['consumed']), Decimal('2000.000'))

    def test_controle_avant_engagement_par_l_api(self):
        budget = self._budget()
        self._ligne(budget, '60', '10000')
        reponse = self.client.get('/api/v1/accounting/budget-check/',
                                  {'account': '606', 'amount': '3000'})
        self.assertEqual(reponse.status_code, 200, reponse.content)
        self.assertIn('allowed', reponse.data)

    def test_budget_d_une_autre_societe_invisible(self):
        etranger = Budget.objects.create(
            company=self.other_company, name='Voisin', fiscal_year='2026',
            start_date=date(2026, 1, 1), end_date=date(2026, 12, 31))
        self.assert_tenant_isolated(self.BASE, etranger.id)
