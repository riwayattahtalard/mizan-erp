"""
Les deux garanties qu'un client de taille moyenne demande au premier appel d'offres.

Elles semblent se contredire — conserver les pièces, effacer les données — et
c'est justement pour cela qu'elles se testent ensemble : chacune doit tenir
sans annuler l'autre.

  - **Inaltérabilité** : une facture émise, une écriture comptabilisée, un
    bulletin de paie d'une période close ne s'effacent pas.
  - **Effacement** : les données personnelles d'un contact partent sur demande,
    sans emporter les pièces comptables qui le mentionnent.
"""
from datetime import date, timedelta
from decimal import Decimal

from django.contrib.contenttypes.models import ContentType
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import transaction

from apps.billing.models import Invoice, InvoiceItem
from apps.contacts.models import Contact
from apps.core.models import Document
from apps.core.retention import ProtectedRecord, modeles_proteges_manquants
from apps.core.tests.crud_base import CompanyAPITestCase


class InalterabiliteTests(CompanyAPITestCase):
    """Ce qui a un numéro légal ne se supprime pas."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.contact = Contact.objects.create(company=cls.company, name='Client')

    def _facture(self, status='open'):
        aujourdhui = date.today()
        facture = Invoice.objects.create(
            company=self.company, contact=self.contact, status=status,
            invoice_date=aujourdhui, due_date=aujourdhui + timedelta(days=30))
        InvoiceItem.objects.create(
            invoice=facture, description='Prestation', quantity=1,
            unit_price=Decimal('100'))
        facture.refresh_from_db()
        return facture

    def test_une_facture_numerotee_ne_peut_pas_etre_supprimee(self):
        facture = self._facture()
        self.assertTrue(facture.invoice_number, 'Le montage doit produire un numéro légal.')

        with self.assertRaises(ProtectedRecord) as refus:
            with transaction.atomic():
                facture.delete()

        self.assertIn('avoir', str(refus.exception),
                      "Le refus doit indiquer le geste qui remplace la suppression.")
        self.assertTrue(Invoice.objects.filter(pk=facture.pk).exists())

    def test_un_brouillon_reste_supprimable(self):
        """
        Interdire aussi les brouillons ferait s'accumuler les essais.

        Un document sans numéro n'a jamais existé fiscalement : il n'y a rien à
        conserver.
        """
        brouillon = Invoice.objects.create(
            company=self.company, contact=self.contact, status='draft',
            invoice_date=date.today(), due_date=date.today() + timedelta(days=30))
        self.assertFalse(brouillon.invoice_number)

        brouillon.delete()
        self.assertFalse(Invoice.objects.filter(pk=brouillon.pk).exists())

    def test_l_api_refuse_la_suppression_avec_un_message_utilisable(self):
        """
        La vue facturation refusait déjà, en 400, avec son propre message.

        On ne change pas ce contrat — le front l'affiche tel quel. Le garde-fou
        du modèle est le filet pour tous les autres chemins : l'admin Django,
        un shell, une commande, un viewset écrit demain.
        """
        facture = self._facture()

        response = self.client.delete(f'/api/v1/billing/invoices/{facture.id}/')

        self.assertIn(response.status_code, (400, 409), response.content)
        self.assertIn('avoir', str(response.data).lower())
        self.assertTrue(Invoice.objects.filter(pk=facture.pk).exists())

    def test_toutes_les_pieces_declarees_existent(self):
        self.assertEqual(
            modeles_proteges_manquants(), [],
            "Un modèle mal orthographié n'est plus protégé, et la suppression "
            "redevient possible sans que rien ne l'indique.",
        )


class EffacementRGPDTests(CompanyAPITestCase):
    """Les données personnelles partent ; les pièces restent."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.contact = Contact.objects.create(
            company=cls.company, name='Amine Trabelsi',
            email='amine@example.com', phone='71234567',
            street='12 rue de Carthage', city='Tunis')

    def _facture_emise(self):
        aujourdhui = date.today()
        facture = Invoice.objects.create(
            company=self.company, contact=self.contact, status='open',
            invoice_date=aujourdhui, due_date=aujourdhui + timedelta(days=30))
        InvoiceItem.objects.create(
            invoice=facture, description='Prestation', quantity=1,
            unit_price=Decimal('250'))
        facture.refresh_from_db()
        return facture

    def test_l_effacement_conserve_les_factures(self):
        """
        Le point d'équilibre entre les deux règles.

        Supprimer le contact emporterait ses factures en cascade. On l'anonymise
        donc : la pièce comptable survit, mais elle ne renvoie plus à personne.
        """
        from apps.contacts.gdpr import anonymiser_contact

        facture = self._facture_emise()
        numero = facture.invoice_number

        anonymiser_contact(self.contact, demande_par=self.user)

        facture.refresh_from_db()
        self.assertEqual(facture.invoice_number, numero)
        self.assertEqual(facture.total_amount, Decimal('250.000') + facture.total_tax
                         + facture.fodec_amount + facture.stamp_duty)

    def test_les_donnees_personnelles_disparaissent(self):
        from apps.contacts.gdpr import anonymiser_contact

        anonymiser_contact(self.contact, demande_par=self.user)
        self.contact.refresh_from_db()

        self.assertEqual(self.contact.email, '')
        self.assertEqual(self.contact.phone, '')
        self.assertEqual(self.contact.street, '')
        self.assertEqual(self.contact.city, '')
        self.assertTrue(self.contact.is_anonymized)
        self.assertIsNotNone(self.contact.anonymized_at)
        self.assertNotIn('Amine', self.contact.name)

    def test_les_pieces_jointes_partent_avec(self):
        """La pièce d'identité est le gisement le plus sensible de la fiche."""
        from apps.contacts.gdpr import anonymiser_contact

        Document.objects.create(
            company=self.company,
            content_type=ContentType.objects.get_for_model(Contact),
            object_id=self.contact.id,
            title='CIN',
            file=SimpleUploadedFile('cin.pdf', b'%PDF', content_type='application/pdf'))

        compte_rendu = anonymiser_contact(self.contact, demande_par=self.user)

        self.assertEqual(compte_rendu['documents_supprimes'], 1)
        self.assertEqual(
            Document.objects.filter(object_id=self.contact.id).count(), 0)

    def test_l_historique_commercial_part_aussi(self):
        from apps.contacts.gdpr import anonymiser_contact
        from apps.crm.models import Activity, OpportunityTask

        Activity.objects.create(
            company=self.company, contact=self.contact,
            summary='Client difficile, relancer par téléphone', created_by=self.user)
        OpportunityTask.objects.create(
            company=self.company, contact=self.contact,
            title='Rappeler Mme X', due_date='2026-01-15')

        compte_rendu = anonymiser_contact(self.contact, demande_par=self.user)

        self.assertEqual(compte_rendu['notes_supprimees'], 1)
        self.assertFalse(Activity.objects.filter(contact=self.contact).exists())
        self.assertFalse(OpportunityTask.objects.filter(contact=self.contact).exists())

    def test_l_effacement_laisse_une_preuve(self):
        """Prouver qu'on a répondu fait partie de la conformité."""
        from apps.contacts.gdpr import anonymiser_contact
        from apps.core.models import ActivityLog

        anonymiser_contact(self.contact, demande_par=self.user, motif='Demande du client')

        trace = ActivityLog.objects.filter(
            description__startswith='Effacement RGPD').first()
        self.assertIsNotNone(trace)
        self.assertIn('Demande du client', trace.description)
        self.assertEqual(trace.user_id, self.user.id)

    def test_seul_un_administrateur_peut_effacer(self):
        from apps.users.models import User, UserCompanyRole

        simple = User.objects.create_user(
            username='simple_rgpd', email='s@example.com', password='pw',
            default_company=self.company)
        UserCompanyRole.objects.create(
            user=simple, company=self.company, role='user', is_active=True)
        self.client.force_authenticate(simple)

        response = self.client.post(
            f'/api/v1/contacts/{self.contact.id}/anonymize/', {}, format='json')

        self.assertIn(response.status_code, (403, 404), response.content)
        self.contact.refresh_from_db()
        self.assertFalse(self.contact.is_anonymized)

    def test_on_n_anonymise_pas_deux_fois(self):
        response = self.client.post(
            f'/api/v1/contacts/{self.contact.id}/anonymize/', {}, format='json')
        self.assertEqual(response.status_code, 200, response.content)

        seconde = self.client.post(
            f'/api/v1/contacts/{self.contact.id}/anonymize/', {}, format='json')
        self.assertEqual(seconde.status_code, 400, seconde.content)
