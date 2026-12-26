"""
Le catalogue unique : ce que la fusion des « produits » dans les articles garantit.

Deux catalogues décrivaient la même chose. Ils ont été fusionnés, et ces tests
tiennent les propriétés que la fusion a établies — pas le déroulé de la
migration, qui ne s'exécute qu'une fois, mais l'état d'arrivée, qui doit tenir
indéfiniment.

Le risque contre lequel ils protègent est précis : qu'un second catalogue
réapparaisse par petites touches, un champ ici, un modèle là, jusqu'à ce qu'une
ligne de facture puisse de nouveau désigner deux choses à la fois.
"""
from decimal import Decimal

from django.db.utils import IntegrityError
from django.db import transaction

from apps.articles.models import Article
from apps.core.tests.crud_base import CompanyAPITestCase


class CatalogueUniqueTests(CompanyAPITestCase):
    BASE = '/api/v1/articles/articles/'

    def test_l_ancienne_api_des_produits_n_existe_plus(self):
        """Un second catalogue exposé, c'est un second catalogue rempli."""
        response = self.client.get('/api/v1/contracts/products/')
        self.assertEqual(
            response.status_code, 404,
            "L'API du catalogue « produits » doit avoir disparu avec le modèle : "
            "la laisser répondre rouvrirait la porte au doublon.",
        )

    def test_un_article_porte_les_champs_de_prestation(self):
        """Les champs venus des produits sont réellement exploitables par l'API."""
        response = self.client.post(self.BASE, {
            'name': 'Contrat de nettoyage mensuel',
            'article_type': 'service',
            'code': 'NET-MENS',
            'description': 'Nettoyage complet des bureaux, une fois par mois',
            'sale_price': '850.00',
            'cost': '467.50',
            'pricing_model': 'per_month',
            'duration_minutes': 240,
            'tax_rate': '0.19',
            'is_billable': True,
            'requires_approval': False,
        }, format='json')

        self.assertEqual(response.status_code, 201, response.content)
        article = Article.objects.get(pk=response.data['id'])
        self.assertEqual(article.code, 'NET-MENS')
        self.assertEqual(article.pricing_model, 'per_month')
        self.assertEqual(article.duration_minutes, 240)
        self.assertEqual(article.tax_rate, Decimal('0.19'))

    def test_le_code_est_unique_dans_la_societe(self):
        Article.objects.create(
            company=self.company, name='Premier', article_type='service', code='REF-1')

        response = self.client.post(self.BASE, {
            'name': 'Second', 'article_type': 'service', 'code': 'REF-1',
        }, format='json')

        self.assertEqual(
            response.status_code, 400,
            'Deux articles de la même société ne peuvent pas partager un code : '
            "c'est ce code qui sert de référence sur les documents.",
        )

    def test_plusieurs_articles_peuvent_ne_pas_avoir_de_code(self):
        """
        Les 300 articles importés d'Odoo n'ont pas de code.

        Une unicité naïve sur une colonne vide les aurait rendus impossibles à
        créer — d'où la contrainte partielle, qui ne s'applique qu'aux codes
        renseignés. Ce test la tient.
        """
        for nom in ('Sans code A', 'Sans code B', 'Sans code C'):
            Article.objects.create(
                company=self.company, name=nom, article_type='consumable', code='')

        self.assertEqual(
            Article.objects.filter(company=self.company, code='').count(), 3)

    def test_le_meme_code_reste_libre_dans_une_autre_societe(self):
        Article.objects.create(
            company=self.company, name='Chez A', article_type='service', code='REF-9')
        # Aucune exception attendue : l'unicité est par société, pas globale.
        Article.objects.create(
            company=self.other_company, name='Chez B', article_type='service', code='REF-9')


class PrixEtTvaTests(CompanyAPITestCase):
    """
    Un prix saisi TTC et un prix saisi HT ne se calculent pas dans le même sens.

    C'est l'erreur classique — diviser là où il fallait multiplier — et elle ne
    se voit pas : elle produit un montant plausible, simplement faux de 19 %.
    """

    def test_prix_saisi_hors_taxe(self):
        article = Article.objects.create(
            company=self.company, name='HT', article_type='service',
            sale_price=Decimal('100.00'), tax_rate=Decimal('0.19'),
            tax_inclusive=False)

        self.assertEqual(article.get_net_price(), Decimal('100.00'))
        self.assertEqual(article.get_tax_amount(), Decimal('19.0000'))
        self.assertEqual(article.get_gross_price(), Decimal('119.0000'))

    def test_prix_saisi_toutes_taxes_comprises(self):
        article = Article.objects.create(
            company=self.company, name='TTC', article_type='service',
            sale_price=Decimal('119.00'), tax_rate=Decimal('0.19'),
            tax_inclusive=True)

        self.assertEqual(article.get_gross_price(), Decimal('119.00'))
        self.assertEqual(round(article.get_net_price(), 2), Decimal('100.00'))
        self.assertEqual(round(article.get_tax_amount(), 2), Decimal('19.00'))

    def test_l_api_renvoie_les_trois_prix(self):
        article = Article.objects.create(
            company=self.company, name='API', article_type='service',
            sale_price=Decimal('200.00'), tax_rate=Decimal('0.19'))

        response = self.client.get(f'/api/v1/articles/articles/{article.id}/')

        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.data['net_price'], 200.0)
        self.assertEqual(response.data['gross_price'], 238.0)


class LigneDeContratTests(CompanyAPITestCase):
    """
    Une ligne de contrat référence un article, et le protège.

    Avant la fusion, ``ContractLine.product`` était en CASCADE : supprimer une
    prestation du catalogue effaçait au passage les lignes des contrats qui s'y
    référaient — c'est-à-dire l'engagement commercial lui-même, sans que
    personne ne l'ait demandé.
    """

    def test_un_article_engage_dans_un_contrat_ne_peut_pas_etre_supprime(self):
        from datetime import date
        from apps.contacts.models import Contact
        from apps.contracts.models import Contract, ContractLine

        article = Article.objects.create(
            company=self.company, name='Prestation engagée', article_type='service',
            sale_price=Decimal('500.00'))
        contrat = Contract.objects.create(
            company=self.company,
            contact=Contact.objects.create(company=self.company, name='Client'),
            contract_number='CT-PROTECT-1', title='Contrat', start_date=date(2026, 1, 1))
        ContractLine.objects.create(
            contract=contrat, article=article, quantity=1, unit_price=Decimal('500.00'))

        with self.assertRaises(Exception, msg="La suppression aurait dû être refusée"):
            with transaction.atomic():
                article.delete()

        self.assertTrue(
            Article.objects.filter(pk=article.pk).exists(),
            "L'article est toujours engagé dans un contrat : il doit survivre.",
        )
