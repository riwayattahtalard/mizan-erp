"""
Facturation des passages : les règles qui protègent le chiffre.

Ce module transforme du travail terrain en lignes de facture. Une erreur ici ne
produit pas une page blanche mais une facture fausse — envoyée, comptabilisée,
et découverte par le client. D'où le choix de ce qui est verrouillé : ce n'est
pas la couverture des lignes de code, c'est la liste des façons de facturer
faux.

Quatre garanties :
  - on ne facture jamais deux fois le même passage ;
  - on ne facture jamais un passage d'une autre société ;
  - on ne mélange jamais deux clients sur une facture ;
  - le décompte facturé est celui des passages, par site.
"""
from datetime import timedelta

from django.utils import timezone

from apps.billing.models import Invoice, InvoiceItem, Payment
from apps.contacts.models import Contact
from apps.core.tests.crud_base import CompanyAPITestCase, make_admin
from apps.scheduling.models import Appointment
from apps.scheduling.views import cancel_overdue_appointments
from apps.sites.models import Site


class PassageBillingTests(CompanyAPITestCase):
    INVOICE_PASSAGES = '/api/v1/scheduling/appointments/invoice_passages/'
    ADD_TO_INVOICE = '/api/v1/scheduling/appointments/add_to_invoice/'

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.client_a = Contact.objects.create(company=cls.company, name='Client A')
        cls.client_b = Contact.objects.create(company=cls.company, name='Client B')
        cls.site_1 = Site.objects.create(
            company=cls.company, code='N1', designation='Agence Nord')
        cls.site_2 = Site.objects.create(
            company=cls.company, code='S1', designation='Agence Sud')
        cls.site_1.contacts.add(cls.client_a)
        cls.site_2.contacts.add(cls.client_a)

    def _passage(self, client=None, site=None, company=None, **kwargs):
        return Appointment.objects.create(
            company=company or self.company,
            agent=self.user,
            client=client or self.client_a,
            site=site,
            date=kwargs.pop('date', timezone.now().date() - timedelta(days=1)),
            start_time=kwargs.pop('start_time', '09:00'),
            status=kwargs.pop('status', 'done'),
            **kwargs,
        )

    # ---- Ce qui doit marcher -------------------------------------------

    def test_une_facture_porte_une_ligne_par_site_avec_le_bon_decompte(self):
        passages = [
            self._passage(site=self.site_1),
            self._passage(site=self.site_1),
            self._passage(site=self.site_2),
        ]

        response = self.client.post(self.INVOICE_PASSAGES, {
            'appointment_ids': [p.id for p in passages],
        }, format='json')

        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(response.data['count'], 3)

        invoice = Invoice.objects.get(pk=response.data['invoice_id'])
        lignes = {item.description: item.quantity for item in invoice.line_items.all()}
        self.assertEqual(len(lignes), 2, f'Une ligne par site attendue, obtenu : {lignes}')
        self.assertEqual(
            {q for q in lignes.values()}, {2, 1},
            f'Le décompte par site ne correspond pas aux passages : {lignes}',
        )

    def test_les_passages_factures_pointent_vers_leur_facture(self):
        passages = [self._passage(), self._passage()]

        response = self.client.post(self.INVOICE_PASSAGES, {
            'appointment_ids': [p.id for p in passages],
        }, format='json')
        self.assertEqual(response.status_code, 201, response.content)

        for passage in passages:
            passage.refresh_from_db()
            self.assertEqual(
                passage.invoice_id, response.data['invoice_id'],
                'Un passage facturé doit porter sa facture, sinon rien ne '
                'l\'empêche d\'être refacturé.',
            )

    # ---- Ce qui doit être refusé ---------------------------------------

    def test_un_passage_deja_facture_ne_peut_pas_l_etre_une_seconde_fois(self):
        passage = self._passage()
        premiere = self.client.post(self.INVOICE_PASSAGES, {
            'appointment_ids': [passage.id],
        }, format='json')
        self.assertEqual(premiere.status_code, 201, premiere.content)

        seconde = self.client.post(self.INVOICE_PASSAGES, {
            'appointment_ids': [passage.id],
        }, format='json')

        self.assertEqual(
            seconde.status_code, 400,
            'Un passage déjà facturé doit sortir de la sélection facturable.',
        )
        self.assertEqual(Invoice.objects.count(), 1)

    def test_un_passage_d_une_autre_societe_n_est_jamais_facturable(self):
        etranger = self._passage(
            company=self.other_company,
            client=Contact.objects.create(company=self.other_company, name='Client tiers'),
        )
        etranger.agent = make_admin(self.other_company, 'agent_tiers')
        etranger.save(update_fields=['agent'])

        response = self.client.post(self.INVOICE_PASSAGES, {
            'appointment_ids': [etranger.id],
        }, format='json')

        self.assertEqual(
            response.status_code, 400,
            'La sélection doit être vide : un passage du tenant B ne doit pas '
            'être atteignable depuis le tenant A, même par identifiant deviné.',
        )
        etranger.refresh_from_db()
        self.assertIsNone(etranger.invoice_id)

    def test_deux_clients_dans_la_meme_selection_sont_refuses(self):
        response = self.client.post(self.INVOICE_PASSAGES, {
            'appointment_ids': [
                self._passage(client=self.client_a).id,
                self._passage(client=self.client_b).id,
            ],
        }, format='json')

        self.assertEqual(response.status_code, 400, response.content)
        self.assertEqual(Invoice.objects.count(), 0)

    def test_on_n_ajoute_pas_des_passages_a_la_facture_d_un_autre_client(self):
        facture_b = self._facture_pour(self.client_b)
        passage_a = self._passage(client=self.client_a)

        response = self.client.post(self.ADD_TO_INVOICE, {
            'appointment_ids': [passage_a.id],
            'invoice': facture_b.id,
        }, format='json')

        self.assertEqual(response.status_code, 400, response.content)
        passage_a.refresh_from_db()
        self.assertIsNone(passage_a.invoice_id)

    def test_on_n_ajoute_pas_des_passages_a_une_facture_payee(self):
        # Une facture n'est « payée » que par un règlement encaissé : poser le
        # statut à la main ne suffit pas, update_amounts le recalcule à partir
        # des lignes et des paiements. Le montage suit donc le chemin réel.
        facture = self._facture_pour(self.client_a)
        InvoiceItem.objects.create(
            invoice=facture, description='Prestation', quantity=1, unit_price=100)
        facture.refresh_from_db()
        Payment.objects.create(
            company=self.company, invoice=facture, contact=self.client_a,
            amount=facture.total_amount, payment_date=timezone.now().date(),
        )
        facture.refresh_from_db()
        self.assertEqual(facture.status, 'paid', 'Le montage doit produire une facture réellement payée.')

        passage = self._passage(client=self.client_a)

        response = self.client.post(self.ADD_TO_INVOICE, {
            'appointment_ids': [passage.id],
            'invoice': facture.id,
        }, format='json')

        self.assertEqual(
            response.status_code, 400,
            'Une facture payée est un document clos : y ajouter une ligne '
            'désaligne la comptabilité du règlement déjà encaissé.',
        )

    def test_on_n_ajoute_pas_des_passages_a_la_facture_d_une_autre_societe(self):
        facture_etrangere = Invoice.objects.create(
            company=self.other_company,
            contact=Contact.objects.create(company=self.other_company, name='Tiers'),
            status='open',
            invoice_date=timezone.now().date(),
            due_date=timezone.now().date() + timedelta(days=30),
        )
        passage = self._passage(client=self.client_a)

        response = self.client.post(self.ADD_TO_INVOICE, {
            'appointment_ids': [passage.id],
            'invoice': facture_etrangere.id,
        }, format='json')

        self.assertEqual(
            response.status_code, 404,
            'Une facture d\'une autre société doit être introuvable, pas refusée '
            '— la distinction évite de confirmer son existence.',
        )

    def _facture_pour(self, contact, status='open'):
        today = timezone.now().date()
        return Invoice.objects.create(
            company=self.company, contact=contact, status=status,
            invoice_date=today, due_date=today + timedelta(days=30),
        )


class OverdueCancellationTests(CompanyAPITestCase):
    """
    L'auto-annulation des passages dépassés tourne à chaque affichage du
    planning et en tâche de fond. Une erreur de filtre y annulerait en masse
    des passages valides — sans qu'aucun utilisateur ne déclenche l'action.
    """

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.contact = Contact.objects.create(company=cls.company, name='Client')

    def _passage(self, jours, status='planned', check_in=None, company=None):
        return Appointment.objects.create(
            company=company or self.company, agent=self.user, client=self.contact,
            date=timezone.now().date() + timedelta(days=jours),
            start_time='09:00', status=status, check_in_at=check_in,
        )

    def test_seuls_les_passages_passes_et_non_pointes_sont_annules(self):
        depasse = self._passage(-2)
        futur = self._passage(+2)
        pointe = self._passage(-2, check_in=timezone.now())
        deja_fait = self._passage(-2, status='done')

        cancel_overdue_appointments(self.company.id)

        for passage, attendu, pourquoi in [
            (depasse, 'cancelled', 'passé et jamais pointé'),
            (futur, 'planned', 'à venir'),
            (pointe, 'planned', 'pointé : l\'agent est passé'),
            (deja_fait, 'done', 'déjà clôturé'),
        ]:
            passage.refresh_from_db()
            self.assertEqual(passage.status, attendu, f'Passage {pourquoi}')

    def test_l_auto_annulation_ne_franchit_pas_la_frontiere_de_societe(self):
        etranger = self._passage(-2, company=self.other_company)
        etranger.client = Contact.objects.create(company=self.other_company, name='Tiers')
        etranger.agent = make_admin(self.other_company, 'agent_b2')
        etranger.save(update_fields=['client', 'agent'])

        cancel_overdue_appointments(self.company.id)

        etranger.refresh_from_db()
        self.assertEqual(
            etranger.status, 'planned',
            'Le nettoyage d\'une société ne doit jamais toucher au planning '
            'd\'une autre.',
        )

    def test_l_affichage_du_planning_declenche_le_nettoyage(self):
        depasse = self._passage(-3)

        response = self.client.get('/api/v1/scheduling/appointments/')

        self.assertEqual(response.status_code, 200, response.content)
        depasse.refresh_from_db()
        self.assertEqual(depasse.status, 'cancelled')


class ConventionOverlapTests(CompanyAPITestCase):
    """Un mois ne se facture pas deux fois : au forfait de convention ET au passage."""

    INVOICE_PASSAGES = PassageBillingTests.INVOICE_PASSAGES
    GENERATE_MONTHLY = '/api/v1/billing/invoices/generate-monthly/'

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        from decimal import Decimal
        from apps.articles.models import Article
        from apps.contacts.models import Convention
        cls.client_a = Contact.objects.create(company=cls.company, name='Client Convention')
        article = Article.objects.create(
            company=cls.company, name='Passage', sale_price=Decimal('50'))
        cls.day = timezone.now().date().replace(day=1)
        Convention.objects.create(
            company=cls.company, contact=cls.client_a, article=article,
            **{['january', 'february', 'march', 'april', 'may', 'june', 'july', 'august',
                'september', 'october', 'november', 'december'][cls.day.month - 1]: 4})

    def _passage(self):
        return Appointment.objects.create(
            company=self.company, agent=self.user, client=self.client_a,
            date=self.day, start_time='09:00', status='done')

    def _monthly(self):
        return self.client.post(self.GENERATE_MONTHLY, {
            'year': self.day.year, 'month': self.day.month}, format='json')

    def test_passages_d_un_mois_deja_facture_par_convention_demandent_confirmation(self):
        self.assertEqual(self._monthly().data['created_count'], 1)
        passage = self._passage()

        refus = self.client.post(self.INVOICE_PASSAGES, {'appointment_ids': [passage.id]}, format='json')
        self.assertEqual(refus.status_code, 409, refus.content)
        self.assertEqual(refus.data['code'], 'convention_overlap')

        # Dépassement de quota assumé : la facturation passe.
        ok = self.client.post(self.INVOICE_PASSAGES, {
            'appointment_ids': [passage.id], 'allow_convention_overlap': True}, format='json')
        self.assertEqual(ok.status_code, 201, ok.content)

    def test_la_convention_saute_un_client_deja_facture_au_passage(self):
        passage = self._passage()
        self.client.post(self.INVOICE_PASSAGES, {'appointment_ids': [passage.id]}, format='json')

        response = self._monthly()
        self.assertEqual(response.data['created_count'], 0)
        self.assertEqual(response.data['skipped_passages_invoiced'], ['Client Convention'])
