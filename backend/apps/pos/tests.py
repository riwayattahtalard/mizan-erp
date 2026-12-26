# backend/apps/pos/tests.py
"""
Tests du point de vente.

Quatre choses décident si la caisse est fiable : **le rendu de monnaie et la
TVA tombent juste** sur un prix TTC, **le comptage du soir ne se corrige pas
tout seul**, **un ticket facturé n'est pas compté deux fois** au chiffre
d'affaires, et **un doublon d'envoi ne crée pas deux tickets** — c'est
l'erreur de caisse qu'on ne voit qu'au comptage.
"""
from decimal import Decimal

from apps.accounting.management.commands.seed_tunisian_accounts import Command as SeedCmd
from apps.accounting.models import JournalEntry
from apps.articles.models import Article
from apps.contacts.models import Contact
from apps.core.tests.crud_base import CompanyAPITestCase
from apps.inventory.models import StockMove, Warehouse
from apps.pos import services
from apps.pos.models import Floor, Order, OrderLine, Register, Table

ZERO = Decimal('0.000')


class CaisseTestCase(CompanyAPITestCase):
    CAISSES = '/api/v1/pos/registers/'
    SESSIONS = '/api/v1/pos/sessions/'
    TICKETS = '/api/v1/pos/orders/'

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.company.plan = 'enterprise'
        cls.company.save(update_fields=['plan'])
        cls.other_company.plan = 'enterprise'
        cls.other_company.save(update_fields=['plan'])
        # Clôturer une caisse écrit la recette : sans plan comptable, rien à
        # débiter. On sème donc pour toute la suite.
        SeedCmd().handle(company=cls.company.id, verbosity=0)
        cls.depot = Warehouse.objects.create(company=cls.company, name='Magasin')
        cls.article = Article.objects.create(
            company=cls.company, name='Café', article_type='stockable_product',
            sale_price=Decimal('2.380'), tax_rate=Decimal('0.19'), tax_inclusive=True,
        )
        cls.service = Article.objects.create(
            company=cls.company, name='Livraison', article_type='service',
            sale_price=Decimal('10.000'), tax_rate=Decimal('0.19'), tax_inclusive=False,
        )
        cls.client_compte = Contact.objects.create(
            company=cls.company, name='Société Ali', is_company=True,
        )

    def setUp(self):
        super().setUp()
        self.caisse = Register.objects.create(
            company=self.company, name='Comptoir', warehouse=self.depot,
            default_contact=self.client_compte,
        )

    # -- helpers ----------------------------------------------------------

    def _session(self, fond='100.000'):
        return services.open_session(self.caisse, self.user, Decimal(fond))

    def _ticket(self, session=None, **extra):
        return services.open_order(session or self._session(), self.user, **extra)

    def _vendre(self, quantite=1, session=None):
        """Un ticket d'un café payé en espèces."""
        session = session or self._session()
        ticket = self._ticket(session)
        services.add_line(ticket, article=self.article, quantity=quantite)
        ticket.refresh_from_db()
        services.pay_order(
            ticket, [{'method': 'cash', 'amount': str(ticket.total_ttc)}], self.user,
        )
        ticket.refresh_from_db()
        return session, ticket


# --------------------------------------------------------------------------
# Prix, TVA et rendu de monnaie
# --------------------------------------------------------------------------
class PrixTests(CaisseTestCase):
    def test_prix_ttc_repris_de_larticle(self):
        """Un article saisi TTC se vend à son prix affiché, sans recalcul."""
        ticket = self._ticket()
        ligne = services.add_line(ticket, article=self.article)
        self.assertEqual(ligne.unit_price_ttc, Decimal('2.380'))

    def test_article_saisi_ht_est_converti(self):
        """
        Ignorer ``tax_inclusive`` ferait vendre 19 % trop bon marché : la fiche
        porte un prix HT, la caisse doit afficher ce que le client paie.
        """
        ticket = self._ticket()
        ligne = services.add_line(ticket, article=self.service)
        self.assertEqual(ligne.unit_price_ttc, Decimal('11.900'))

    def test_ventilation_tva_depuis_le_ttc(self):
        ticket = self._ticket()
        services.add_line(ticket, article=self.article, quantity=2)
        ticket.refresh_from_db()
        self.assertEqual(ticket.total_ttc, Decimal('4.760'))
        self.assertEqual(ticket.total_ht, Decimal('4.000'))
        self.assertEqual(ticket.total_tax, Decimal('0.760'))

    def test_remise_appliquee_sur_le_ttc(self):
        ticket = self._ticket()
        ligne = services.add_line(
            ticket, article=self.article, quantity=1, discount_percent=10,
        )
        self.assertEqual(ligne.discount_amount, Decimal('0.238'))
        self.assertEqual(ligne.line_ttc, Decimal('2.142'))

    def test_rendu_de_monnaie(self):
        session, ticket = self._vendre()
        # Le tiroir n'encaisse que le prix : la monnaie rendue en ressort.
        reglement = ticket.payments.first()
        reglement.tendered = Decimal('5.000')
        reglement.save()
        self.assertEqual(reglement.change, Decimal('2.620'))


# --------------------------------------------------------------------------
# Encaissement
# --------------------------------------------------------------------------
class EncaissementTests(CaisseTestCase):
    def test_reglement_partiel_refuse(self):
        """Un ticket réglé à moitié n'est pas payé : c'est une table ouverte."""
        ticket = self._ticket()
        services.add_line(ticket, article=self.article)
        ticket.refresh_from_db()
        with self.assertRaises(services.PosError):
            services.pay_order(ticket, [{'method': 'cash', 'amount': '1.000'}], self.user)
        ticket.refresh_from_db()
        self.assertEqual(ticket.status, 'open')

    def test_reglement_mixte(self):
        ticket = self._ticket()
        services.add_line(ticket, article=self.article, quantity=2)
        ticket.refresh_from_db()
        services.pay_order(ticket, [
            {'method': 'cash', 'amount': '2.000'},
            {'method': 'card', 'amount': '2.760'},
        ], self.user)
        ticket.refresh_from_db()
        self.assertEqual(ticket.status, 'paid')
        self.assertEqual(ticket.payments.count(), 2)

    def test_vente_a_credit_exige_un_client(self):
        """Sans client identifié, une créance ne se rattache à personne."""
        ticket = self._ticket()
        services.add_line(ticket, article=self.article)
        ticket.refresh_from_db()
        with self.assertRaises(services.PosError):
            services.pay_order(
                ticket, [{'method': 'credit', 'amount': str(ticket.total_ttc)}], self.user,
            )

    def test_ticket_vide_refuse(self):
        ticket = self._ticket()
        with self.assertRaises(services.PosError):
            services.pay_order(ticket, [{'method': 'cash', 'amount': '0'}], self.user)

    def test_ticket_paye_nest_plus_modifiable(self):
        session, ticket = self._vendre()
        with self.assertRaises(services.PosError):
            services.add_line(ticket, article=self.article)


# --------------------------------------------------------------------------
# Doublons d'envoi
# --------------------------------------------------------------------------
class DoublonTests(CaisseTestCase):
    def test_meme_empreinte_ne_cree_quun_ticket(self):
        """
        Double appui ou reprise après coupure : le poste renvoie la même vente.
        Deux tickets seraient invisibles à l'écran et ne se découvriraient
        qu'au comptage du soir.
        """
        session = self._session()
        premier = services.open_order(session, self.user, client_uid='abc-123')
        second = services.open_order(session, self.user, client_uid='abc-123')
        self.assertEqual(premier.pk, second.pk)
        self.assertEqual(Order.objects.filter(session=session).count(), 1)

    def test_empreintes_differentes_creent_deux_tickets(self):
        session = self._session()
        services.open_order(session, self.user, client_uid='abc-123')
        services.open_order(session, self.user, client_uid='def-456')
        self.assertEqual(Order.objects.filter(session=session).count(), 2)


# --------------------------------------------------------------------------
# Stock
# --------------------------------------------------------------------------
class StockTests(CaisseTestCase):
    def test_vente_sort_du_stock(self):
        session, ticket = self._vendre(quantite=3)
        mouvement = StockMove.objects.get(article=self.article)
        self.assertEqual(mouvement.move_type, 'out')
        self.assertEqual(mouvement.quantity, Decimal('3.000'))

    def test_service_ne_touche_pas_au_stock(self):
        """
        Un service n'a jamais eu de stock : lui en sortir créerait un négatif
        permanent que personne ne pourra jamais régulariser.
        """
        session = self._session()
        ticket = self._ticket(session)
        services.add_line(ticket, article=self.service)
        ticket.refresh_from_db()
        services.pay_order(ticket, [{'method': 'cash', 'amount': str(ticket.total_ttc)}])
        self.assertFalse(StockMove.objects.filter(article=self.service).exists())

    def test_caisse_sans_depot_ne_touche_pas_au_stock(self):
        self.caisse.warehouse = None
        self.caisse.save(update_fields=['warehouse'])
        self._vendre()
        self.assertFalse(StockMove.objects.exists())


# --------------------------------------------------------------------------
# Remboursements
# --------------------------------------------------------------------------
class RemboursementTests(CaisseTestCase):
    def test_ticket_paye_ne_sannule_pas(self):
        session, ticket = self._vendre()
        with self.assertRaises(services.PosError):
            services.cancel_order(ticket)

    def test_remboursement_total(self):
        session, ticket = self._vendre(quantite=2)
        avoir = services.refund_order(ticket, session, self.user)
        self.assertTrue(avoir.is_refund)
        self.assertEqual(avoir.refund_of_id, ticket.pk)
        self.assertEqual(avoir.total_ttc, -ticket.total_ttc)
        self.assertEqual(avoir.payments.first().amount, -ticket.total_ttc)

    def test_remboursement_partiel_puis_solde(self):
        session, ticket = self._vendre(quantite=3)
        ligne = ticket.lines.first()
        services.refund_order(ticket, session, self.user,
                              line_quantities={str(ligne.id): '1'})
        services.refund_order(ticket, session, self.user,
                              line_quantities={str(ligne.id): '2'})
        with self.assertRaises(services.PosError):
            services.refund_order(ticket, session, self.user,
                                  line_quantities={str(ligne.id): '1'})

    def test_remboursement_superieur_refuse(self):
        session, ticket = self._vendre(quantite=1)
        ligne = ticket.lines.first()
        with self.assertRaises(services.PosError):
            services.refund_order(ticket, session, self.user,
                                  line_quantities={str(ligne.id): '5'})

    def test_remboursement_remet_en_stock(self):
        session, ticket = self._vendre(quantite=2)
        services.refund_order(ticket, session, self.user)
        retour = StockMove.objects.filter(article=self.article, move_type='in').first()
        self.assertIsNotNone(retour)
        self.assertEqual(retour.quantity, Decimal('2.000'))


# --------------------------------------------------------------------------
# Session et comptage
# --------------------------------------------------------------------------
class SessionTests(CaisseTestCase):
    def test_une_seule_session_ouverte_par_caisse(self):
        self._session()
        with self.assertRaises(services.PosError):
            self._session()

    def test_cloture_bloquee_par_un_ticket_ouvert(self):
        session = self._session()
        ticket = self._ticket(session)
        services.add_line(ticket, article=self.article)
        with self.assertRaises(services.PosError):
            services.close_session(session, self.user, Decimal('100.000'))

    def test_especes_attendues(self):
        session, ticket = self._vendre(quantite=2)   # 4,760 en espèces
        services.cash_movement(session, 'out', Decimal('50.000'), 'Dépôt banque', self.user)
        z = services.session_totals(session)
        self.assertEqual(z['expected_cash'], Decimal('54.760'))

    def test_ecart_de_caisse_conserve_tel_quel(self):
        """
        Une caisse qui tombe juste tous les jours est une caisse que personne
        ne compte : l'écart s'enregistre, il ne se corrige pas.
        """
        session, _ = self._vendre(quantite=2)
        services.close_session(session, self.user, Decimal('100.000'))
        session.refresh_from_db()
        self.assertEqual(session.expected_cash, Decimal('104.760'))
        self.assertEqual(session.cash_difference, Decimal('-4.760'))

    def test_session_close_refuse_les_ventes(self):
        session, _ = self._vendre()
        services.close_session(session, self.user, Decimal('104.760'))
        with self.assertRaises(services.PosError):
            services.open_order(session, self.user)


# --------------------------------------------------------------------------
# Comptabilisation
# --------------------------------------------------------------------------
class ComptabilisationTests(CaisseTestCase):
    def _z(self, session, compte):
        services.close_session(session, self.user, compte)
        return JournalEntry.objects.filter(source_pos_session=session).first()

    def _solde(self, ecriture, code):
        lignes = ecriture.lines.filter(account__code=code)
        return (
            sum((l.debit for l in lignes), ZERO) - sum((l.credit for l in lignes), ZERO)
        )

    def test_une_ecriture_par_session_et_non_par_ticket(self):
        session = self._session()
        for _ in range(3):
            self._vendre(session=session)
        ecriture = self._z(session, Decimal('107.140'))
        self.assertEqual(JournalEntry.objects.filter(source_pos_session=session).count(), 1)
        self.assertEqual(ecriture.journal, 'CA')
        self.assertEqual(self._solde(ecriture, '707'), Decimal('-6.000'))
        self.assertEqual(self._solde(ecriture, '4367'), Decimal('-1.140'))

    def test_carte_va_en_banque_especes_en_caisse(self):
        session = self._session()
        ticket = self._ticket(session)
        services.add_line(ticket, article=self.article, quantity=2)
        ticket.refresh_from_db()
        services.pay_order(ticket, [
            {'method': 'cash', 'amount': '2.000'},
            {'method': 'card', 'amount': '2.760'},
        ], self.user)
        ecriture = self._z(session, Decimal('102.000'))
        self.assertEqual(self._solde(ecriture, '54'), Decimal('2.000'))
        self.assertEqual(self._solde(ecriture, '532'), Decimal('2.760'))

    def test_manque_de_caisse_en_charge(self):
        """L'écart n'est pas absorbé dans la recette : il a son propre compte."""
        session, _ = self._vendre(quantite=2)
        ecriture = self._z(session, Decimal('100.000'))     # 4,760 manquants
        self.assertEqual(self._solde(ecriture, '65'), Decimal('4.760'))
        self.assertEqual(self._solde(ecriture, '707'), Decimal('-4.000'))

    def test_excedent_de_caisse_en_produit(self):
        session, _ = self._vendre(quantite=2)
        ecriture = self._z(session, Decimal('106.760'))     # 2,000 de trop
        self.assertEqual(self._solde(ecriture, '75'), Decimal('-2.000'))

    def test_vente_a_credit_portee_au_compte_du_client(self):
        session = self._session()
        ticket = self._ticket(session, contact=self.client_compte)
        services.add_line(ticket, article=self.article, quantity=2)
        ticket.refresh_from_db()
        services.pay_order(
            ticket, [{'method': 'credit', 'amount': str(ticket.total_ttc)}], self.user,
        )
        ecriture = self._z(session, Decimal('100.000'))
        ligne = ecriture.lines.get(account__code='411')
        self.assertEqual(ligne.debit, Decimal('4.760'))
        self.assertEqual(ligne.partner_id, self.client_compte.id)

    def test_mouvement_sans_contrepartie_nest_pas_comptabilise(self):
        """
        La contrepartie d'un retrait — un dépôt en banque, un achat réglé du
        tiroir — est une décision humaine. La caisse ne l'invente pas.
        """
        session, _ = self._vendre(quantite=2)
        services.cash_movement(session, 'out', Decimal('50.000'), 'Dépôt', self.user)
        ecriture = self._z(session, Decimal('54.760'))
        self.assertEqual(self._solde(ecriture, '54'), Decimal('4.760'))

    def test_mouvement_avec_contrepartie_est_comptabilise(self):
        from apps.accounting.models import LedgerAccount

        session, _ = self._vendre(quantite=2)
        banque = LedgerAccount.objects.get(company=self.company, code='532')
        services.cash_movement(session, 'out', Decimal('50.000'), 'Dépôt', self.user)
        session.cash_movements.update(counterpart_account=banque)
        ecriture = self._z(session, Decimal('54.760'))
        self.assertEqual(self._solde(ecriture, '54'), Decimal('-45.240'))
        self.assertEqual(self._solde(ecriture, '532'), Decimal('50.000'))
        self.assertTrue(ecriture.is_balanced)

    def test_session_sans_vente_necrit_rien(self):
        session = self._session()
        services.close_session(session, self.user, Decimal('100.000'))
        self.assertFalse(JournalEntry.objects.filter(source_pos_session=session).exists())


# --------------------------------------------------------------------------
# Facture à la demande
# --------------------------------------------------------------------------
class FactureTests(CaisseTestCase):
    def test_facture_porte_un_numero_legal_et_est_reglee(self):
        session, ticket = self._vendre(quantite=2)
        facture = services.invoice_order(ticket, contact=self.client_compte, user=self.user)
        facture.refresh_from_db()
        self.assertTrue(facture.invoice_number)
        self.assertEqual(facture.total_amount, Decimal('4.760'))
        self.assertEqual(facture.paid_amount, Decimal('4.760'))

    def test_facture_sans_timbre(self):
        """Le client a payé le prix du ticket : lui réclamer un dinar de plus
        creuserait un impayé sur une vente réglée comptant."""
        session, ticket = self._vendre()
        facture = services.invoice_order(ticket, user=self.user)
        self.assertEqual(facture.stamp_duty, ZERO)

    def test_ticket_facture_sort_du_cumul_de_la_session(self):
        """Sinon le chiffre d'affaires du jour serait compté deux fois."""
        session = self._session()
        _, facture_ticket = self._vendre(quantite=2, session=session)
        self._vendre(quantite=1, session=session)
        services.invoice_order(facture_ticket, contact=self.client_compte, user=self.user)

        services.close_session(session, self.user, Decimal('107.140'))
        ecriture = JournalEntry.objects.get(source_pos_session=session)
        vente = sum(
            (l.credit for l in ecriture.lines.filter(account__code='707')), ZERO,
        )
        self.assertEqual(vente, Decimal('2.000'))     # seul le ticket non facturé

    def test_deuxieme_appel_renvoie_la_meme_facture(self):
        session, ticket = self._vendre()
        premiere = services.invoice_order(ticket, contact=self.client_compte)
        seconde = services.invoice_order(ticket, contact=self.client_compte)
        self.assertEqual(premiere.pk, seconde.pk)

    def test_facture_refusee_apres_cloture(self):
        """La recette est comptabilisée : la facture doublerait la vente."""
        session, ticket = self._vendre()
        services.close_session(session, self.user, Decimal('102.380'))
        with self.assertRaises(services.PosError):
            services.invoice_order(ticket, contact=self.client_compte)


# --------------------------------------------------------------------------
# Restauration
# --------------------------------------------------------------------------
class RestaurantTests(CaisseTestCase):
    def setUp(self):
        super().setUp()
        self.caisse.mode = 'restaurant'
        self.caisse.save(update_fields=['mode'])
        self.salle = Floor.objects.create(
            company=self.company, register=self.caisse, name='Salle',
        )
        self.table = Table.objects.create(
            company=self.company, floor=self.salle, name='T1', seats=4,
        )
        self.table2 = Table.objects.create(
            company=self.company, floor=self.salle, name='T2', seats=2,
        )

    def test_table_occupee_refuse_un_second_ticket(self):
        session = self._session()
        services.open_order(session, self.user, table=self.table, covers=2)
        with self.assertRaises(services.PosError):
            services.open_order(session, self.user, table=self.table)

    def test_plan_de_salle(self):
        session = self._session()
        ticket = services.open_order(session, self.user, table=self.table, covers=3)
        services.add_line(ticket, article=self.article)
        salles = services.floor_state(self.caisse)
        tables = {t['name']: t for t in salles[0]['tables']}
        self.assertTrue(tables['T1']['occupied'])
        self.assertEqual(tables['T1']['covers'], 3)
        self.assertFalse(tables['T2']['occupied'])

    def test_envoi_cuisine_ne_renvoie_pas_deux_fois(self):
        """Réappuyer sur « Envoyer » ne doit pas faire refaire les plats."""
        session = self._session()
        ticket = services.open_order(session, self.user, table=self.table)
        services.add_line(ticket, article=self.article, course='main')
        premier = services.send_to_kitchen(ticket)
        self.assertEqual(len(premier), 1)
        self.assertEqual(services.send_to_kitchen(ticket), [])

        services.add_line(ticket, article=self.article, course='dessert')
        self.assertEqual(len(services.send_to_kitchen(ticket)), 1)

    def test_deplacer_une_table(self):
        session = self._session()
        ticket = services.open_order(session, self.user, table=self.table)
        services.move_table(ticket, self.table2)
        ticket.refresh_from_db()
        self.assertEqual(ticket.table_id, self.table2.id)

    def test_deplacer_vers_une_table_occupee_refuse(self):
        session = self._session()
        premier = services.open_order(session, self.user, table=self.table)
        services.open_order(session, self.user, table=self.table2)
        with self.assertRaises(services.PosError):
            services.move_table(premier, self.table2)

    def test_partage_daddition(self):
        session = self._session()
        ticket = services.open_order(session, self.user, table=self.table)
        a = services.add_line(ticket, article=self.article)
        services.add_line(ticket, article=self.article)
        detache = services.split_order(ticket, [a.id], self.user)
        ticket.refresh_from_db()
        self.assertEqual(detache.lines.count(), 1)
        self.assertEqual(ticket.lines.count(), 1)
        self.assertEqual(detache.table_id, self.table.id)
        self.assertEqual(ticket.total_ttc, Decimal('2.380'))

    def test_partage_de_toutes_les_lignes_refuse(self):
        session = self._session()
        ticket = services.open_order(session, self.user, table=self.table)
        a = services.add_line(ticket, article=self.article)
        with self.assertRaises(services.PosError):
            services.split_order(ticket, [a.id], self.user)


# --------------------------------------------------------------------------
# API
# --------------------------------------------------------------------------
class ApiTests(CaisseTestCase):
    def test_ouverture_et_encaissement_par_lapi(self):
        reponse = self.client.post(
            f'{self.CAISSES}{self.caisse.id}/open-session/',
            {'opening_float': '50.000'}, format='json',
        )
        self.assertEqual(reponse.status_code, 201)
        session_id = reponse.data['id']

        reponse = self.client.post(
            self.TICKETS, {'session': session_id, 'client_uid': 'poste-1-42'},
            format='json',
        )
        self.assertEqual(reponse.status_code, 201)
        ticket_id = reponse.data['id']

        reponse = self.client.post(
            f'{self.TICKETS}{ticket_id}/lines/',
            {'article': self.article.id, 'quantity': '2'}, format='json',
        )
        self.assertEqual(reponse.status_code, 200)
        self.assertEqual(reponse.data['total_ttc'], '4.760')

        reponse = self.client.post(
            f'{self.TICKETS}{ticket_id}/pay/',
            {'payments': [{'method': 'cash', 'amount': '4.760', 'tendered': '5.000'}]},
            format='json',
        )
        self.assertEqual(reponse.status_code, 200)
        self.assertEqual(reponse.data['status'], 'paid')

        reponse = self.client.get(f'{self.SESSIONS}{session_id}/z/')
        self.assertEqual(reponse.status_code, 200)
        self.assertEqual(reponse.data['expected_cash'], Decimal('54.760'))

    def test_catalogue_donne_des_prix_ttc(self):
        reponse = self.client.get('/api/v1/pos/catalog/')
        self.assertEqual(reponse.status_code, 200)
        par_nom = {a['name']: a for a in reponse.data}
        self.assertEqual(par_nom['Café']['price_ttc'], '2.380')
        self.assertEqual(par_nom['Livraison']['price_ttc'], '11.900')

    def test_refus_metier_renvoie_400_et_le_message(self):
        session = self._session()
        reponse = self.client.post(
            f'{self.CAISSES}{self.caisse.id}/open-session/', {}, format='json',
        )
        self.assertEqual(reponse.status_code, 400)
        self.assertIn('déjà une session', reponse.data['error'])

    def test_isolation_entre_societes(self):
        session = self._session()
        autre = APIClientAutreSociete(self)
        reponse = autre.get(f'{self.SESSIONS}{session.id}/z/')
        self.assertEqual(reponse.status_code, 404)


class CaisseDansLaDeclarationTests(CaisseTestCase):
    """
    La recette du comptoir figure dans la déclaration de TVA.

    Elle en était absente : la déclaration se calculait sur les seules factures,
    et un ticket n'en est pas une. Un commerce déclarait donc zéro TVA sur toute
    sa recette alors que son grand livre la portait.
    """

    def test_la_tva_du_comptoir_est_declaree(self):
        from datetime import date

        from apps.accounting.services import reports

        session, _ = self._vendre(quantite=2)
        services.close_session(session, self.user, Decimal('104.760'))
        session.refresh_from_db()
        jour = session.closed_at.date()

        declaration = reports.vat_declaration(self.company, jour.year, jour.month)
        self.assertEqual(declaration['vat_collected'], Decimal('0.760'))
        self.assertEqual(declaration['total_ht'], Decimal('4.000'))
        self.assertTrue(declaration['controle']['is_coherent'])

    def test_la_recette_se_ventile_par_nature_d_article(self):
        """Un comptoir qui vend des prestations ne les porte pas en marchandises."""
        session = self._session()
        ticket = self._ticket(session)
        services.add_line(ticket, article=self.service, quantity=1)
        ticket.refresh_from_db()
        services.pay_order(
            ticket, [{'method': 'cash', 'amount': str(ticket.total_ttc)}], self.user)
        services.close_session(session, self.user, Decimal('111.900'))

        ecriture = JournalEntry.objects.get(source_pos_session=session)
        credits = {l.account.code: l.credit for l in ecriture.lines.all()}
        self.assertEqual(credits['706'], Decimal('10.000'))
        self.assertNotIn('707', credits)


def APIClientAutreSociete(testcase):
    from rest_framework.test import APIClient

    client = APIClient()
    client.force_authenticate(testcase.other_user)
    client.credentials(HTTP_X_COMPANY_ID=str(testcase.other_company.id))
    return client
