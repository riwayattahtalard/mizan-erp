"""
Numérotation des documents : chaque société tient ses propres séries.

Trois numérotations partageaient une seule suite pour toute la base (facture,
bon de livraison) ou portaient une unicité globale sur un numéro engendré par
société (devis, règlement). Les conséquences n'étaient pas théoriques : une
société nouvellement créée ne pouvait émettre ni devis ni règlement — le
numéro ``DEV26/000001`` étant déjà pris ailleurs — et les séries de factures
se renvoyaient mutuellement des trous, contraire à l'obligation de
numérotation continue par assujetti.

Ces tests figent le comportement attendu : deux sociétés peuvent porter le
même numéro, une même société jamais deux fois le sien, et sa suite ne saute
aucun rang quelle que soit l'activité des autres.
"""
from datetime import date, timedelta

from django.test import TestCase

from apps.billing.models import DeliveryNote, Invoice, Payment, SalesOrder
from apps.companies.models import Company
from apps.contacts.models import Contact
from apps.contracts.models import Contract


def societe(nom):
    return Company.objects.create(
        name=nom, legal_name=f'{nom} SARL',
        registration_number=f'RC-{nom}', tax_id=f'TAX-{nom}',
    )


class NumerotationParSocieteTests(TestCase):
    """Deux sociétés actives en parallèle, comme sur une instance partagée."""

    @classmethod
    def setUpTestData(cls):
        cls.une = societe('UNE')
        cls.autre = societe('AUTRE')
        cls.client_une = Contact.objects.create(company=cls.une, name='Client Une')
        cls.client_autre = Contact.objects.create(company=cls.autre, name='Client Autre')

    # ---- outils ----------------------------------------------------------

    def facture(self, company, contact):
        return Invoice.objects.create(
            company=company, contact=contact, invoice_date=date.today(),
            due_date=date.today() + timedelta(days=30), status='open',
        )

    def devis(self, company, contact):
        return SalesOrder.objects.create(
            company=company, contact=contact, order_date=date.today(),
            validity_date=date.today() + timedelta(days=30),
        )

    def bon_de_livraison(self, company, contact):
        return DeliveryNote.objects.create(
            company=company, contact=contact, delivery_date=date.today())

    # ---- factures --------------------------------------------------------

    def test_chaque_societe_demarre_sa_propre_serie_de_factures(self):
        premiere = self.facture(self.une, self.client_une)
        seconde = self.facture(self.autre, self.client_autre)

        self.assertEqual(premiere.invoice_number, seconde.invoice_number)
        self.assertTrue(premiere.invoice_number.endswith('/000001'))

    def test_la_serie_d_une_societe_ne_saute_aucun_rang(self):
        # Une facture chez le voisin entre deux des nôtres ne doit rien décaler :
        # c'est exactement ce qui créait des trous.
        premiere = self.facture(self.une, self.client_une)
        self.facture(self.autre, self.client_autre)
        seconde = self.facture(self.une, self.client_une)

        suite = lambda numero: int(numero.split('/')[1])  # noqa: E731
        self.assertEqual(suite(seconde.invoice_number), suite(premiere.invoice_number) + 1)

    def test_les_avoirs_ont_leur_propre_serie_par_societe(self):
        avoir_une = Invoice.objects.create(
            company=self.une, contact=self.client_une, invoice_date=date.today(),
            due_date=date.today(), status='open', document_type='credit_note')
        avoir_autre = Invoice.objects.create(
            company=self.autre, contact=self.client_autre, invoice_date=date.today(),
            due_date=date.today(), status='open', document_type='credit_note')

        self.assertTrue(avoir_une.invoice_number.startswith('AV'))
        self.assertEqual(avoir_une.invoice_number, avoir_autre.invoice_number)

    def test_un_brouillon_ne_consomme_pas_de_numero(self):
        brouillon = Invoice.objects.create(
            company=self.une, contact=self.client_une, invoice_date=date.today(),
            due_date=date.today(), status='draft')
        self.assertIsNone(brouillon.invoice_number)

        # Plusieurs brouillons coexistent malgré la contrainte d'unicité :
        # en base, deux valeurs nulles ne se ressemblent pas.
        autre_brouillon = Invoice.objects.create(
            company=self.une, contact=self.client_une, invoice_date=date.today(),
            due_date=date.today(), status='draft')
        self.assertIsNone(autre_brouillon.invoice_number)

    # ---- devis, bons de livraison, règlements ----------------------------

    def test_deux_societes_peuvent_emettre_le_meme_numero_de_devis(self):
        self.assertEqual(
            self.devis(self.une, self.client_une).order_number,
            self.devis(self.autre, self.client_autre).order_number,
        )

    def test_deux_societes_peuvent_emettre_le_meme_numero_de_bon_de_livraison(self):
        self.assertEqual(
            self.bon_de_livraison(self.une, self.client_une).number,
            self.bon_de_livraison(self.autre, self.client_autre).number,
        )

    def test_deux_societes_peuvent_enregistrer_le_meme_numero_de_reglement(self):
        def regle(company, contact):
            facture = self.facture(company, contact)
            return Payment.objects.create(
                company=company, contact=contact, invoice=facture,
                amount=100, payment_date=date.today(), payment_method='cash')

        self.assertEqual(
            regle(self.une, self.client_une).payment_number,
            regle(self.autre, self.client_autre).payment_number,
        )

    # ---- conversion d'un devis -------------------------------------------

    def test_convertir_un_devis_produit_un_brouillon_sans_numero(self):
        """Un numéro légal ne s'attribue pas sans relecture.

        La conversion créait la facture directement « ouverte », ce qui lui
        donnait aussitôt son numéro — alors qu'une facture ouverte non envoyée
        reste modifiable. Un numéro de la série légale se trouvait donc posé
        sur des montants encore susceptibles de changer.
        """
        devis = self.devis(self.une, self.client_une)
        facture = devis.convert_to_invoice()

        self.assertEqual(facture.status, 'draft')
        self.assertIsNone(facture.invoice_number,
                          "un brouillon ne doit pas consommer de numéro légal")

    def test_la_validation_du_brouillon_attribue_le_numero(self):
        devis = self.devis(self.une, self.client_une)
        facture = devis.convert_to_invoice()

        facture.status = 'open'
        facture.save()

        self.assertIsNotNone(facture.invoice_number)
        self.assertTrue(facture.invoice_number.endswith('/000001'))

    def test_un_devis_converti_puis_supprimé_ne_troue_pas_la_serie(self):
        """C'est tout l'intérêt du brouillon : il s'abandonne sans laisser de trou."""
        abandonne = self.devis(self.une, self.client_une).convert_to_invoice()
        abandonne.delete()

        retenue = self.devis(self.une, self.client_une).convert_to_invoice()
        retenue.status = 'open'
        retenue.save()

        self.assertTrue(retenue.invoice_number.endswith('/000001'),
                        "la série doit démarrer à 1 malgré le brouillon abandonné")

    def test_deux_societes_peuvent_employer_la_meme_reference_de_contrat(self):
        reference = 'CTR-2026-0001'
        for company, contact in ((self.une, self.client_une), (self.autre, self.client_autre)):
            Contract.objects.create(
                company=company, contact=contact, contract_number=reference,
                title='Contrat de test', start_date=date.today(),
                end_date=date.today() + timedelta(days=365),
            )
        self.assertEqual(Contract.objects.filter(contract_number=reference).count(), 2)
