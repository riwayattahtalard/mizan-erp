"""
Le document générique : une seule implémentation pour tous les propriétaires.

Quatre modèles décrivaient la même chose — documents d'un contact, d'un site,
d'un contrat, d'un dossier fiscal — avec chacun son upload, son contrôle de
type et son chemin de stockage. Conséquence : pas de recherche documentaire
globale, pas de rétention commune, et quatre endroits à corriger le jour où le
stockage change ou qu'une faille d'upload est trouvée.

Ces tests tiennent les deux propriétés qui comptent maintenant qu'il n'y en a
plus qu'un : le rattachement générique ne mélange pas les propriétaires, et le
cloisonnement par société tient.
"""
from datetime import date, timedelta

from django.contrib.contenttypes.models import ContentType
from django.core.files.uploadedfile import SimpleUploadedFile

from apps.contacts.models import Contact
from apps.core.models import Document
from apps.core.tests.crud_base import CompanyAPITestCase
from apps.sites.models import Site

BASE = '/api/v1/contacts/documents/'


def _fichier(nom='piece.pdf', contenu=b'%PDF-1.4 contenu'):
    return SimpleUploadedFile(nom, contenu, content_type='application/pdf')


class DocumentGeneriqueTests(CompanyAPITestCase):

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.contact = Contact.objects.create(company=cls.company, name='Client Doc')
        cls.site = Site.objects.create(company=cls.company, code='S1', designation='Agence')

    def _document(self, proprietaire, titre, company=None):
        return Document.objects.create(
            company=company or self.company,
            content_type=ContentType.objects.get_for_model(proprietaire),
            object_id=proprietaire.id,
            title=titre,
            file=_fichier(),
        )

    def test_un_meme_identifiant_sur_deux_types_ne_se_melange_pas(self):
        """
        Le piège de la clé générique : contact #5 et site #5 partagent un
        identifiant. Sans filtre sur le type d'objet, les documents de l'un
        apparaîtraient sur la fiche de l'autre.
        """
        doc_contact = self._document(self.contact, 'Contrat signé')
        self._document(self.site, 'Plan du site')

        response = self.client.get(BASE, {'contact': self.contact.id})

        self.assertEqual(response.status_code, 200, response.content)
        resultats = self._results(response.data)
        self.assertEqual([d['id'] for d in resultats], [doc_contact.id])

    def test_le_depot_rattache_le_document_au_contact(self):
        response = self.client.post(BASE, {
            'contact': self.contact.id,
            'name': 'Extrait RNE',
            'file': _fichier('rne.pdf'),
        }, format='multipart')

        self.assertEqual(response.status_code, 201, response.content)
        document = Document.objects.get(pk=response.data['id'])
        self.assertEqual(document.object_id, self.contact.id)
        self.assertEqual(
            document.content_type, ContentType.objects.get_for_model(Contact))
        self.assertEqual(document.title, 'Extrait RNE')
        self.assertEqual(document.uploaded_by_id, self.user.id)

    def test_la_taille_du_fichier_est_deduite_et_non_declaree(self):
        """Demander la taille à l'appelant, c'est accepter qu'elle soit fausse."""
        contenu = b'x' * 1234
        document = Document.objects.create(
            company=self.company,
            content_type=ContentType.objects.get_for_model(Contact),
            object_id=self.contact.id,
            title='Taille',
            file=_fichier('t.pdf', contenu),
        )
        self.assertEqual(document.file_size, len(contenu))

    def test_l_api_conserve_les_noms_de_champs_d_origine(self):
        """
        La fusion du stockage ne doit pas se voir depuis l'écran.

        L'interface envoie et lit ``name`` et ``expires_at`` ; le modèle stocke
        ``title`` et ``expiry_date``. Le jour où l'un des deux bouge sans
        l'autre, ce test le dit.
        """
        document = self._document(self.contact, 'Attestation')
        Document.objects.filter(pk=document.pk).update(
            expiry_date=date(2027, 1, 31))

        response = self.client.get(f'{BASE}{document.id}/')

        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.data['name'], 'Attestation')
        self.assertEqual(response.data['expires_at'], '2027-01-31')
        self.assertEqual(response.data['contact'], self.contact.id)

    def test_un_document_d_une_autre_societe_est_invisible(self):
        contact_tiers = Contact.objects.create(
            company=self.other_company, name='Client B')
        etranger = self._document(
            contact_tiers, 'Pièce confidentielle', company=self.other_company)

        self.assert_tenant_isolated(BASE, etranger.id)

    def test_l_expiration_se_calcule_a_la_lecture(self):
        document = self._document(self.contact, 'Périmée')
        Document.objects.filter(pk=document.pk).update(
            expiry_date=date.today() - timedelta(days=1))
        document.refresh_from_db()

        self.assertTrue(document.is_expired)

        Document.objects.filter(pk=document.pk).update(
            expiry_date=date.today() + timedelta(days=1))
        document.refresh_from_db()
        self.assertFalse(document.is_expired)
