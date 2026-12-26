# backend/apps/pricing/tests.py
"""Tests de la résolution tarifaire.

Le test central est ``test_le_plus_specifique_gagne`` : c'est la règle qui rend
le résultat explicable. Un prix qu'on ne sait pas justifier au client est pire
qu'un prix trop haut — on ne peut ni le défendre, ni le corriger.
"""
from datetime import date, timedelta
from decimal import Decimal

from apps.articles.models import Article, Category
from apps.contacts.models import Contact, ContactCategory
from apps.core.tests.crud_base import CompanyAPITestCase
from apps.pricing import engine
from apps.pricing.models import PriceList, PriceRule


class PricingTestCase(CompanyAPITestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.company.plan = 'enterprise'
        cls.company.save(update_fields=['plan'])

        cls.categorie = Category.objects.create(company=cls.company, name='Détergents')
        cls.article = Article.objects.create(
            company=cls.company, name='Détergent 5L', category=cls.categorie,
            sale_price=Decimal('100.000'), cost=Decimal('60.000'))
        cls.autre_article = Article.objects.create(
            company=cls.company, name='Balai', sale_price=Decimal('20.000'),
            cost=Decimal('12.000'))

        cls.segment = ContactCategory.objects.create(
            company=cls.company, name='Revendeurs')
        cls.revendeur = Contact.objects.create(
            company=cls.company, name='Revendeur Sfax', is_customer=True,
            category=cls.segment)
        cls.particulier = Contact.objects.create(
            company=cls.company, name='Client Direct', is_customer=True)

    def _grille(self, nom='Grille', *, priorite=0, categories=(), contacts=(),
                debut=None, fin=None, marge=None):
        grille = PriceList.objects.create(
            company=self.company, name=nom, priority=priorite,
            valid_from=debut, valid_to=fin, min_margin_percent=marge)
        if categories:
            grille.categories.set(categories)
        if contacts:
            grille.contacts.set(contacts)
        return grille

    def _regle(self, grille, *, article=None, category=None, mode='fixed',
               value='0', qte='0'):
        return PriceRule.objects.create(
            price_list=grille, article=article, category=category,
            mode=mode, value=Decimal(str(value)), min_quantity=Decimal(str(qte)))

    def prix(self, article=None, contact=None, quantite=1):
        return engine.resolve(
            self.company.id, article or self.article, contact, Decimal(str(quantite)))


# --------------------------------------------------------------------------
# Résolution
# --------------------------------------------------------------------------
class ResolutionTests(PricingTestCase):

    def test_sans_grille_le_catalogue_fait_foi(self):
        r = self.prix()
        self.assertEqual(r.unit_price, Decimal('100.000'))
        self.assertEqual(r.source, 'catalog')

    def test_prix_fixe(self):
        grille = self._grille()
        self._regle(grille, article=self.article, mode='fixed', value='85')
        r = self.prix()
        self.assertEqual(r.unit_price, Decimal('85.000'))
        self.assertEqual(r.source, 'pricelist')

    def test_remise_en_pourcentage(self):
        grille = self._grille()
        self._regle(grille, article=self.article, mode='discount', value='15')
        r = self.prix()
        self.assertEqual(r.unit_price, Decimal('85.000'))
        self.assertEqual(r.discount_percent, Decimal('15.000'))

    def test_marge_sur_le_cout(self):
        grille = self._grille()
        self._regle(grille, article=self.article, mode='margin', value='25')
        # coût 60 + 25 % = 75
        self.assertEqual(self.prix().unit_price, Decimal('75.000'))

    def test_le_plus_specifique_gagne(self):
        """Article nommé > catégorie d'articles > règle générale."""
        grille = self._grille()
        self._regle(grille, mode='fixed', value='95')
        self._regle(grille, category=self.categorie, mode='fixed', value='90')
        self._regle(grille, article=self.article, mode='fixed', value='80')

        self.assertEqual(self.prix().unit_price, Decimal('80.000'))
        # Le balai n'est pas dans la catégorie : il retombe sur la règle générale.
        self.assertEqual(self.prix(self.autre_article).unit_price, Decimal('95.000'))

    def test_tranche_de_quantite(self):
        grille = self._grille()
        self._regle(grille, article=self.article, mode='fixed', value='100', qte='0')
        self._regle(grille, article=self.article, mode='fixed', value='90', qte='10')
        self._regle(grille, article=self.article, mode='fixed', value='80', qte='50')

        self.assertEqual(self.prix(quantite=1).unit_price, Decimal('100.000'))
        self.assertEqual(self.prix(quantite=10).unit_price, Decimal('90.000'))
        self.assertEqual(self.prix(quantite=49).unit_price, Decimal('90.000'))
        self.assertEqual(self.prix(quantite=200).unit_price, Decimal('80.000'))

    def test_grille_par_segment_de_client(self):
        grille = self._grille('Revendeurs', categories=[self.segment])
        self._regle(grille, article=self.article, mode='discount', value='30')

        self.assertEqual(self.prix(contact=self.revendeur).unit_price, Decimal('70.000'))
        self.assertEqual(self.prix(contact=self.particulier).unit_price, Decimal('100.000'))

    def test_grille_nominative(self):
        grille = self._grille('Accord Sfax', contacts=[self.revendeur])
        self._regle(grille, article=self.article, mode='fixed', value='65')
        self.assertEqual(self.prix(contact=self.revendeur).unit_price, Decimal('65.000'))

    def test_priorite_departage_deux_grilles(self):
        generale = self._grille('Tarif public', priorite=0)
        self._regle(generale, article=self.article, mode='fixed', value='95')
        promo = self._grille('Promo Ramadan', priorite=10)
        self._regle(promo, article=self.article, mode='fixed', value='70')

        self.assertEqual(self.prix().unit_price, Decimal('70.000'))

    def test_grille_hors_periode_ignoree(self):
        promo = self._grille(
            'Promo passée', priorite=10,
            debut=date.today() - timedelta(days=60),
            fin=date.today() - timedelta(days=30))
        self._regle(promo, article=self.article, mode='fixed', value='50')
        self.assertEqual(self.prix().unit_price, Decimal('100.000'))

    def test_grille_inactive_ignoree(self):
        grille = self._grille()
        self._regle(grille, article=self.article, mode='fixed', value='50')
        grille.is_active = False
        grille.save(update_fields=['is_active'])
        self.assertEqual(self.prix().unit_price, Decimal('100.000'))

    def test_grille_d_une_autre_societe_ignoree(self):
        etrangere = PriceList.objects.create(
            company=self.other_company, name='Voisine')
        PriceRule.objects.create(
            price_list=etrangere, mode='fixed', value=Decimal('1.000'))
        self.assertEqual(self.prix().unit_price, Decimal('100.000'))

    def test_la_raison_du_prix_est_donnee(self):
        """Un prix qu'on ne sait pas justifier ne se défend pas devant le client."""
        grille = self._grille('Revendeurs', categories=[self.segment])
        self._regle(grille, article=self.article, mode='discount', value='30')
        r = self.prix(contact=self.revendeur)
        self.assertIn('Revendeurs', r.label)
        self.assertEqual(r.price_list_id, grille.pk)
        self.assertEqual(r.catalog_price, Decimal('100.000'))


# --------------------------------------------------------------------------
# Plancher de marge
# --------------------------------------------------------------------------
class PlancherTests(PricingTestCase):

    def test_le_plancher_releve_le_prix(self):
        grille = self._grille(marge=Decimal('20.00'))
        self._regle(grille, article=self.article, mode='fixed', value='50')
        r = self.prix()
        # coût 60 + 20 % = 72 : la remise à 50 passait sous le plancher.
        self.assertEqual(r.unit_price, Decimal('72.000'))
        self.assertTrue(r.floored, "le relèvement doit être signalé, pas silencieux")

    def test_le_plancher_ne_touche_pas_un_prix_conforme(self):
        grille = self._grille(marge=Decimal('20.00'))
        self._regle(grille, article=self.article, mode='fixed', value='90')
        r = self.prix()
        self.assertEqual(r.unit_price, Decimal('90.000'))
        self.assertFalse(r.floored)

    def test_sans_cout_connu_aucun_plancher(self):
        """Un plancher calculé sur un coût nul serait un plancher nul."""
        sans_cout = Article.objects.create(
            company=self.company, name='Prestation', sale_price=Decimal('200.000'),
            cost=Decimal('0'))
        grille = self._grille(marge=Decimal('50.00'))
        self._regle(grille, article=sans_cout, mode='fixed', value='10')
        r = self.prix(sans_cout)
        self.assertEqual(r.unit_price, Decimal('10.000'))
        self.assertFalse(r.floored)


# --------------------------------------------------------------------------
# API
# --------------------------------------------------------------------------
class PricingAPITests(PricingTestCase):
    LISTS = '/api/v1/pricing/price-lists/'
    RESOLVE = '/api/v1/pricing/resolve/'

    def test_price_list_crud_lifecycle(self):
        self.assert_crud_lifecycle(
            self.LISTS,
            create_payload={
                'name': 'Tarif revendeurs',
                'priority': 5,
                'rules': [
                    {'article': self.article.id, 'mode': 'discount', 'value': '20',
                     'min_quantity': '0'},
                ],
            },
            update_payload={'name': 'Tarif revendeurs 2026'})

    def test_grille_sans_regle_refusee(self):
        response = self.client.post(
            self.LISTS, {'name': 'Vide', 'rules': []}, format='json')
        self.assertEqual(response.status_code, 400)

    def test_regle_visant_article_et_categorie_refusee(self):
        response = self.client.post(self.LISTS, {
            'name': 'Incohérente',
            'rules': [{'article': self.article.id, 'category': self.categorie.id,
                       'mode': 'fixed', 'value': '10'}],
        }, format='json')
        self.assertEqual(response.status_code, 400)

    def test_pourcentage_hors_bornes_refuse(self):
        response = self.client.post(self.LISTS, {
            'name': 'Remise folle',
            'rules': [{'article': self.article.id, 'mode': 'discount', 'value': '150'}],
        }, format='json')
        self.assertEqual(response.status_code, 400)

    def test_fin_de_validite_avant_le_debut_refusee(self):
        response = self.client.post(self.LISTS, {
            'name': 'Période absurde',
            'valid_from': '2026-06-01', 'valid_to': '2026-01-01',
            'rules': [{'article': self.article.id, 'mode': 'fixed', 'value': '10'}],
        }, format='json')
        self.assertEqual(response.status_code, 400)

    def test_configuration_reservee_a_l_administration(self):
        from apps.users.models import User, UserCompanyRole

        commercial = User.objects.create_user(
            username='commercial_px', email='cx@example.com', password='pw',
            default_company=self.company)
        UserCompanyRole.objects.create(
            user=commercial, company=self.company, role='user', is_active=True)
        self.client.force_authenticate(commercial)
        self.assertEqual(self.client.get(self.LISTS).status_code, 403)

    def test_resolution_ouverte_au_commercial(self):
        """Refuser la résolution à qui saisit la ligne, c'est facturer au mauvais prix."""
        from apps.users.models import User, UserCompanyRole

        grille = self._grille('Revendeurs', categories=[self.segment])
        self._regle(grille, article=self.article, mode='discount', value='30')

        commercial = User.objects.create_user(
            username='commercial_px2', email='cx2@example.com', password='pw',
            default_company=self.company)
        UserCompanyRole.objects.create(
            user=commercial, company=self.company, role='user', is_active=True)
        self.client.force_authenticate(commercial)
        self.client.credentials(HTTP_X_COMPANY_ID=str(self.company.id))

        response = self.client.post(self.RESOLVE, {
            'article': self.article.id, 'contact': self.revendeur.id, 'quantity': '1',
        }, format='json')
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.data['unit_price'], '70.000')

    def test_resolution_par_lot(self):
        grille = self._grille()
        self._regle(grille, article=self.article, mode='fixed', value='88')
        response = self.client.post(f'{self.RESOLVE}batch/', {
            'contact': self.particulier.id,
            'lines': [
                {'article': self.article.id, 'quantity': '2'},
                {'article': self.autre_article.id, 'quantity': '1'},
            ],
        }, format='json')
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.data[0]['unit_price'], '88.000')
        self.assertEqual(response.data[1]['unit_price'], '20.000')

    def test_article_d_une_autre_societe_refuse(self):
        etranger = Article.objects.create(
            company=self.other_company, name='Espion', sale_price=Decimal('1.000'))
        response = self.client.post(
            self.RESOLVE, {'article': etranger.id}, format='json')
        self.assertEqual(response.status_code, 400)

    def test_grille_d_une_autre_societe_invisible(self):
        etrangere = PriceList.objects.create(
            company=self.other_company, name='Voisine')
        self.assert_tenant_isolated(self.LISTS, etrangere.id)


# --------------------------------------------------------------------------
# Intégration à la facturation
# --------------------------------------------------------------------------
class FacturationTests(PricingTestCase):
    INVOICES = '/api/v1/billing/invoices/'

    def test_la_ligne_sans_prix_prend_le_tarif_du_client(self):
        grille = self._grille('Revendeurs', categories=[self.segment])
        self._regle(grille, article=self.article, mode='discount', value='30')

        response = self.client.post(self.INVOICES, {
            'contact': self.revendeur.id,
            'issue_date': date.today().isoformat(),
            'due_date': (date.today() + timedelta(days=30)).isoformat(),
            'line_items': [{'article': self.article.id, 'quantity': '2'}],
        }, format='json')
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(response.data['line_items'][0]['unit_price'], '70.000')

    def test_un_prix_transmis_n_est_jamais_ecrase(self):
        """Une remise négociée à la main doit tenir contre la grille."""
        grille = self._grille('Revendeurs', categories=[self.segment])
        self._regle(grille, article=self.article, mode='discount', value='30')

        response = self.client.post(self.INVOICES, {
            'contact': self.revendeur.id,
            'issue_date': date.today().isoformat(),
            'due_date': (date.today() + timedelta(days=30)).isoformat(),
            'line_items': [{'article': self.article.id, 'quantity': '1',
                            'unit_price': '55.000'}],
        }, format='json')
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(response.data['line_items'][0]['unit_price'], '55.000')

    def test_sans_grille_la_ligne_prend_le_catalogue(self):
        response = self.client.post(self.INVOICES, {
            'contact': self.particulier.id,
            'issue_date': date.today().isoformat(),
            'due_date': (date.today() + timedelta(days=30)).isoformat(),
            'line_items': [{'article': self.article.id, 'quantity': '1'}],
        }, format='json')
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(response.data['line_items'][0]['unit_price'], '100.000')

    def test_ligne_libre_sans_prix_refusee(self):
        """Sans article, aucune grille ne peut trancher : le prix reste requis."""
        response = self.client.post(self.INVOICES, {
            'contact': self.particulier.id,
            'issue_date': date.today().isoformat(),
            'due_date': (date.today() + timedelta(days=30)).isoformat(),
            'line_items': [{'description': 'Prestation ponctuelle', 'quantity': '1'}],
        }, format='json')
        self.assertEqual(response.status_code, 400)

    def test_une_facture_emise_ne_bouge_pas_si_la_grille_change(self):
        """Le prix est un instantané : modifier la grille ne réécrit rien."""
        grille = self._grille('Revendeurs', categories=[self.segment])
        regle = self._regle(grille, article=self.article, mode='fixed', value='70')

        creation = self.client.post(self.INVOICES, {
            'contact': self.revendeur.id,
            'issue_date': date.today().isoformat(),
            'due_date': (date.today() + timedelta(days=30)).isoformat(),
            'line_items': [{'article': self.article.id, 'quantity': '1'}],
        }, format='json')
        facture_id = creation.data['id']

        regle.value = Decimal('40.000')
        regle.save(update_fields=['value'])

        relecture = self.client.get(f'{self.INVOICES}{facture_id}/')
        self.assertEqual(relecture.data['line_items'][0]['unit_price'], '70.000')
