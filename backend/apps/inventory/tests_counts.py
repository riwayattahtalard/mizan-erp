# backend/apps/inventory/tests_counts.py
"""Tests des inventaires physiques.

Trois comportements décident si un inventaire vaut quelque chose : le comptage
est aveugle, rien ne s'écrit avant validation, et une ligne non comptée n'est
jamais traitée comme un zéro. Les trois sont verrouillés ici.
"""
from datetime import date
from decimal import Decimal

from apps.articles.models import Article
from apps.core.tests.crud_base import CompanyAPITestCase
from apps.inventory.counts import StockCountError, open_count, validate_count
from apps.inventory.models import StockCount, StockCountLine, StockMove, Warehouse
from apps.inventory.services import stock_levels


class InventaireTestCase(CompanyAPITestCase):
    BASE = '/api/v1/inventory/counts/'

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.company.plan = 'enterprise'
        cls.company.save(update_fields=['plan'])
        cls.depot = Warehouse.objects.create(
            company=cls.company, name='Dépôt central', code='D1')
        cls.detergent = Article.objects.create(
            company=cls.company, name='Détergent 5L',
            article_type='stockable_product', sale_price=Decimal('100.000'))
        cls.balai = Article.objects.create(
            company=cls.company, name='Balai',
            article_type='stockable_product', sale_price=Decimal('20.000'))

        # Stock théorique : 40 détergents, 10 balais.
        for article, quantite in ((cls.detergent, 40), (cls.balai, 10)):
            StockMove.objects.create(
                company=cls.company, article=article, warehouse=cls.depot,
                move_type='in', quantity=Decimal(quantite),
                unit_cost=Decimal('50.000'), date=date.today())

    def _inventaire(self, **extra):
        champs = {'company': self.company, 'warehouse': self.depot,
                  'date': date.today()}
        champs.update(extra)
        return StockCount.objects.create(**champs)

    def _niveau(self, article):
        for ligne in stock_levels(self.company.id):
            if ligne['article_id'] == article.pk:
                return Decimal(str(ligne['quantity']))
        return Decimal('0')


class OuvertureTests(InventaireTestCase):

    def test_l_ouverture_fige_le_theorique(self):
        inventaire = self._inventaire()
        open_count(inventaire)

        inventaire.refresh_from_db()
        self.assertEqual(inventaire.status, 'counting')
        ligne = inventaire.lines.get(article=self.detergent)
        self.assertEqual(ligne.expected_quantity, Decimal('40.000'))

    def test_le_theorique_ne_bouge_plus_apres_ouverture(self):
        """Sinon l'écart mesurerait le trafic de la journée, pas la réalité du rayon."""
        inventaire = self._inventaire()
        open_count(inventaire)

        StockMove.objects.create(
            company=self.company, article=self.detergent, warehouse=self.depot,
            move_type='out', quantity=Decimal('15'), date=date.today())

        ligne = inventaire.lines.get(article=self.detergent)
        self.assertEqual(ligne.expected_quantity, Decimal('40.000'))

    def test_les_articles_a_zero_sont_inclus(self):
        """Un article qu'on croit absent et qu'on retrouve est ce qu'un inventaire révèle."""
        fantome = Article.objects.create(
            company=self.company, name='Jamais reçu',
            article_type='stockable_product')
        inventaire = self._inventaire()
        open_count(inventaire)

        ligne = inventaire.lines.get(article=fantome)
        self.assertEqual(ligne.expected_quantity, Decimal('0'))

    def test_selection_d_articles(self):
        inventaire = self._inventaire()
        open_count(inventaire, articles=[self.detergent.pk])
        self.assertEqual(inventaire.lines.count(), 1)

    def test_double_ouverture_refusee(self):
        inventaire = self._inventaire()
        open_count(inventaire)
        with self.assertRaises(StockCountError):
            open_count(inventaire)


class ComptageAveugleTests(InventaireTestCase):

    def test_le_theorique_est_masque_pendant_le_comptage(self):
        """Le voir, c'est le recopier — l'unique raison d'être du mode aveugle."""
        inventaire = self._inventaire(blind=True)
        open_count(inventaire)

        lignes = self.client.get(f'{self.BASE}{inventaire.id}/lines/').data
        self.assertTrue(all(l['expected_quantity'] is None for l in lignes))
        self.assertTrue(all(l['variance'] is None for l in lignes))

    def test_le_theorique_est_visible_hors_mode_aveugle(self):
        inventaire = self._inventaire(blind=False)
        open_count(inventaire)

        lignes = self.client.get(f'{self.BASE}{inventaire.id}/lines/').data
        par_article = {l['article']: l for l in lignes}
        self.assertEqual(par_article[self.detergent.id]['expected_quantity'], '40.000')

    def test_le_theorique_reapparait_apres_validation(self):
        inventaire = self._inventaire(blind=True)
        open_count(inventaire)
        ligne = inventaire.lines.get(article=self.detergent)
        self.client.post(f'{self.BASE}{inventaire.id}/count_line/',
                         {'line': ligne.id, 'quantity': '38'}, format='json')
        self.client.post(f'{self.BASE}{inventaire.id}/validate_count/', {}, format='json')

        lignes = self.client.get(f'{self.BASE}{inventaire.id}/lines/').data
        par_article = {l['article']: l for l in lignes}
        self.assertEqual(par_article[self.detergent.id]['variance'], '-2.000')


class ValidationTests(InventaireTestCase):

    def test_rien_ne_bouge_avant_validation(self):
        inventaire = self._inventaire()
        open_count(inventaire)
        ligne = inventaire.lines.get(article=self.detergent)
        self.client.post(f'{self.BASE}{inventaire.id}/count_line/',
                         {'line': ligne.id, 'quantity': '35'}, format='json')

        self.assertEqual(self._niveau(self.detergent), Decimal('40.000'))

    def test_la_validation_ecrit_l_ecart(self):
        inventaire = self._inventaire()
        open_count(inventaire)
        ligne = inventaire.lines.get(article=self.detergent)
        self.client.post(f'{self.BASE}{inventaire.id}/count_line/',
                         {'line': ligne.id, 'quantity': '35', 'note': 'casse'},
                         format='json')

        reponse = self.client.post(f'{self.BASE}{inventaire.id}/validate_count/',
                                   {}, format='json')
        self.assertEqual(reponse.status_code, 200, reponse.content)
        self.assertEqual(reponse.data['adjustments'], 1)

        self.assertEqual(self._niveau(self.detergent), Decimal('35.000'))
        mouvement = StockMove.objects.get(move_type='adjust')
        self.assertEqual(mouvement.quantity, Decimal('-5.000'))
        self.assertEqual(mouvement.reference, inventaire.reference)
        self.assertIn('casse', mouvement.notes)

    def test_une_ligne_non_comptee_n_est_pas_un_zero(self):
        """La façon la plus rapide de détruire un inventaire."""
        inventaire = self._inventaire()
        open_count(inventaire)
        ligne = inventaire.lines.get(article=self.detergent)
        self.client.post(f'{self.BASE}{inventaire.id}/count_line/',
                         {'line': ligne.id, 'quantity': '40'}, format='json')

        self.client.post(f'{self.BASE}{inventaire.id}/validate_count/', {}, format='json')

        # Le balai n'a pas été compté : son stock est intact.
        self.assertEqual(self._niveau(self.balai), Decimal('10.000'))
        self.assertFalse(StockMove.objects.filter(
            move_type='adjust', article=self.balai).exists())

    def test_une_ligne_sans_ecart_ne_produit_pas_de_mouvement(self):
        inventaire = self._inventaire()
        open_count(inventaire)
        ligne = inventaire.lines.get(article=self.detergent)
        self.client.post(f'{self.BASE}{inventaire.id}/count_line/',
                         {'line': ligne.id, 'quantity': '40'}, format='json')

        reponse = self.client.post(f'{self.BASE}{inventaire.id}/validate_count/',
                                   {}, format='json')
        self.assertEqual(reponse.data['adjustments'], 0)

    def test_ecart_positif(self):
        inventaire = self._inventaire()
        open_count(inventaire)
        ligne = inventaire.lines.get(article=self.balai)
        self.client.post(f'{self.BASE}{inventaire.id}/count_line/',
                         {'line': ligne.id, 'quantity': '13'}, format='json')
        self.client.post(f'{self.BASE}{inventaire.id}/validate_count/', {}, format='json')

        self.assertEqual(self._niveau(self.balai), Decimal('13.000'))

    def test_validation_sans_comptage_refusee(self):
        inventaire = self._inventaire()
        open_count(inventaire)
        reponse = self.client.post(f'{self.BASE}{inventaire.id}/validate_count/',
                                   {}, format='json')
        self.assertEqual(reponse.status_code, 400)

    def test_pas_de_comptage_apres_validation(self):
        inventaire = self._inventaire()
        open_count(inventaire)
        ligne = inventaire.lines.get(article=self.detergent)
        self.client.post(f'{self.BASE}{inventaire.id}/count_line/',
                         {'line': ligne.id, 'quantity': '35'}, format='json')
        self.client.post(f'{self.BASE}{inventaire.id}/validate_count/', {}, format='json')

        tardif = self.client.post(f'{self.BASE}{inventaire.id}/count_line/',
                                  {'line': ligne.id, 'quantity': '99'}, format='json')
        self.assertEqual(tardif.status_code, 400)

    def test_un_inventaire_valide_ne_se_supprime_pas(self):
        """Ses ajustements sont écrits : la campagne les justifie."""
        inventaire = self._inventaire()
        open_count(inventaire)
        ligne = inventaire.lines.get(article=self.detergent)
        self.client.post(f'{self.BASE}{inventaire.id}/count_line/',
                         {'line': ligne.id, 'quantity': '35'}, format='json')
        self.client.post(f'{self.BASE}{inventaire.id}/validate_count/', {}, format='json')

        reponse = self.client.delete(f'{self.BASE}{inventaire.id}/')
        self.assertEqual(reponse.status_code, 400)

    def test_un_inventaire_en_cours_se_supprime(self):
        inventaire = self._inventaire()
        open_count(inventaire)
        self.assertEqual(self.client.delete(f'{self.BASE}{inventaire.id}/').status_code, 204)


class IsolationTests(InventaireTestCase):

    def test_inventaire_d_une_autre_societe_invisible(self):
        etranger = StockCount.objects.create(
            company=self.other_company, date=date.today())
        self.assert_tenant_isolated(self.BASE, etranger.id)

    def test_ligne_d_un_autre_inventaire_refusee(self):
        mien = self._inventaire()
        open_count(mien)
        autre = self._inventaire()
        open_count(autre)
        ligne_autre = autre.lines.first()

        reponse = self.client.post(f'{self.BASE}{mien.id}/count_line/',
                                   {'line': ligne_autre.id, 'quantity': '1'},
                                   format='json')
        self.assertEqual(reponse.status_code, 400)
