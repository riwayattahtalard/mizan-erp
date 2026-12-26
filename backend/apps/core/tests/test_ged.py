# backend/apps/core/tests/test_ged.py
"""Tests de la GED centrale : classement, versions, conservation.

Deux garanties comptent plus que les autres :

* **une pièce sous conservation ne s'efface pas** — c'est ce qu'un contrôle
  fiscal ou un litige viendra chercher ;
* **une nouvelle version n'écrase pas l'ancienne** — le défaut classique des
  GED maison, où le contrat corrigé fait disparaître la version signée.
"""
from datetime import date, timedelta

from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.exceptions import ValidationError

from apps.contacts.models import Contact
from apps.core.models import Document, DocumentFolder
from apps.core.tests.crud_base import CompanyAPITestCase
from apps.users.models import User, UserCompanyRole


def _fichier(nom='contrat.pdf', contenu=b'%PDF-1.4 v1'):
    return SimpleUploadedFile(nom, contenu, content_type='application/pdf')


class GedTestCase(CompanyAPITestCase):
    DOCS = '/api/v1/documents/'
    FOLDERS = '/api/v1/documents/folders/'

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.company.plan = 'enterprise'
        cls.company.save(update_fields=['plan'])
        cls.contact = Contact.objects.create(
            company=cls.company, name='Client GED', is_customer=True)

    def _document(self, **extra):
        from django.contrib.contenttypes.models import ContentType

        champs = {
            'company': self.company,
            'content_type': ContentType.objects.get_for_model(Contact),
            'object_id': self.contact.pk,
            'title': 'Contrat cadre',
            'file': _fichier(),
        }
        champs.update(extra)
        return Document.objects.create(**champs)


# --------------------------------------------------------------------------
# Classement
# --------------------------------------------------------------------------
class DossierTests(GedTestCase):

    def test_folder_crud_lifecycle(self):
        self.assert_crud_lifecycle(
            self.FOLDERS,
            create_payload={'name': 'Contrats'},
            update_payload={'description': 'Contrats clients signés'})

    def test_chemin_complet(self):
        racine = DocumentFolder.objects.create(company=self.company, name='Juridique')
        enfant = DocumentFolder.objects.create(
            company=self.company, name='Contrats', parent=racine)
        self.assertEqual(enfant.full_path, 'Juridique / Contrats')

    def test_boucle_refusee(self):
        a = DocumentFolder.objects.create(company=self.company, name='A')
        b = DocumentFolder.objects.create(company=self.company, name='B', parent=a)
        a.parent = b
        with self.assertRaises(ValidationError):
            a.full_clean()

    def test_meme_nom_autorise_dans_deux_dossiers(self):
        a = DocumentFolder.objects.create(company=self.company, name='2025')
        b = DocumentFolder.objects.create(company=self.company, name='2026')
        DocumentFolder.objects.create(company=self.company, name='Factures', parent=a)
        DocumentFolder.objects.create(company=self.company, name='Factures', parent=b)
        self.assertEqual(DocumentFolder.objects.filter(name='Factures').count(), 2)

    def test_supprimer_un_dossier_conserve_ses_pieces(self):
        """Déranger ne doit pas détruire ce qui était rangé."""
        dossier = DocumentFolder.objects.create(company=self.company, name='À trier')
        piece = self._document(folder=dossier)

        self.assertEqual(self.client.delete(f'{self.FOLDERS}{dossier.id}/').status_code, 204)
        piece.refresh_from_db()
        self.assertTrue(Document.objects.filter(pk=piece.pk).exists())
        self.assertIsNone(piece.folder)

    def test_ranger_et_sortir_une_piece(self):
        dossier = DocumentFolder.objects.create(company=self.company, name='Contrats')
        piece = self._document()

        reponse = self.client.post(
            f'{self.DOCS}{piece.id}/move/', {'folder': dossier.id}, format='json')
        self.assertEqual(reponse.status_code, 200, reponse.content)
        self.assertEqual(reponse.data['folder_path'], 'Contrats')

        reponse = self.client.post(f'{self.DOCS}{piece.id}/move/', {}, format='json')
        self.assertIsNone(reponse.data['folder'])

    def test_dossier_d_une_autre_societe_refuse(self):
        etranger = DocumentFolder.objects.create(
            company=self.other_company, name='Voisin')
        piece = self._document()
        reponse = self.client.post(
            f'{self.DOCS}{piece.id}/move/', {'folder': etranger.id}, format='json')
        self.assertEqual(reponse.status_code, 400)


# --------------------------------------------------------------------------
# Versions
# --------------------------------------------------------------------------
class VersionTests(GedTestCase):

    def test_nouvelle_version_archive_la_precedente(self):
        piece = self._document()
        ancien_chemin = piece.file.name

        reponse = self.client.post(
            f'{self.DOCS}{piece.id}/new_version/',
            {'file': _fichier('contrat-v2.pdf', b'%PDF-1.4 v2'), 'note': 'clause 4 revue'},
            format='multipart')
        self.assertEqual(reponse.status_code, 200, reponse.content)
        self.assertEqual(reponse.data['version_number'], 2)
        self.assertEqual(reponse.data['version_count'], 1)

        piece.refresh_from_db()
        self.assertNotEqual(piece.file.name, ancien_chemin)

        historique = self.client.get(f'{self.DOCS}{piece.id}/versions/')
        self.assertEqual(len(historique.data), 1)
        self.assertEqual(historique.data[0]['version_number'], 1)
        self.assertEqual(historique.data[0]['note'], 'clause 4 revue')

    def test_versions_successives(self):
        piece = self._document()
        for i in range(2, 5):
            self.client.post(
                f'{self.DOCS}{piece.id}/new_version/',
                {'file': _fichier(f'v{i}.pdf', f'v{i}'.encode())}, format='multipart')
        piece.refresh_from_db()
        self.assertEqual(piece.version_number, 4)
        self.assertEqual(piece.versions.count(), 3)

    def test_version_sans_fichier_refusee(self):
        piece = self._document()
        reponse = self.client.post(
            f'{self.DOCS}{piece.id}/new_version/', {}, format='multipart')
        self.assertEqual(reponse.status_code, 400)


# --------------------------------------------------------------------------
# Conservation
# --------------------------------------------------------------------------
class ConservationTests(GedTestCase):

    def test_piece_sous_duree_legale_non_supprimable(self):
        piece = self._document(retention_until=date.today() + timedelta(days=365))
        reponse = self.client.delete(f'{self.DOCS}{piece.id}/')
        self.assertEqual(reponse.status_code, 400)
        self.assertTrue(Document.objects.filter(pk=piece.pk).exists())

    def test_piece_dont_la_duree_est_echue_redevient_supprimable(self):
        piece = self._document(retention_until=date.today() - timedelta(days=1))
        self.assertEqual(self.client.delete(f'{self.DOCS}{piece.id}/').status_code, 204)

    def test_gel_probatoire_sans_echeance(self):
        """Un litige n'a pas de date de fin : le gel se lève à la main."""
        piece = self._document()
        self.client.post(f'{self.DOCS}{piece.id}/hold/', {'legal_hold': True}, format='json')

        self.assertEqual(self.client.delete(f'{self.DOCS}{piece.id}/').status_code, 400)

        self.client.post(f'{self.DOCS}{piece.id}/hold/', {'legal_hold': False}, format='json')
        self.assertEqual(self.client.delete(f'{self.DOCS}{piece.id}/').status_code, 204)

    def test_le_gel_est_reserve_a_l_administration(self):
        simple = User.objects.create_user(
            username='simple_ged', email='sg@example.com', password='pw',
            default_company=self.company)
        UserCompanyRole.objects.create(
            user=simple, company=self.company, role='user', is_active=True)
        piece = self._document()

        self.client.force_authenticate(simple)
        self.client.credentials(HTTP_X_COMPANY_ID=str(self.company.id))
        reponse = self.client.post(
            f'{self.DOCS}{piece.id}/hold/', {'legal_hold': True}, format='json')
        self.assertEqual(reponse.status_code, 403)

    def test_piece_libre_supprimable(self):
        piece = self._document()
        self.assertEqual(self.client.delete(f'{self.DOCS}{piece.id}/').status_code, 204)


# --------------------------------------------------------------------------
# Recherche et confidentialité
# --------------------------------------------------------------------------
class RechercheTests(GedTestCase):

    def test_recherche_traverse_les_fiches(self):
        self._document(title='Contrat Telecom signé')
        self._document(title='Devis Tunisie Telecom')

        reponse = self.client.get(self.DOCS, {'search': 'Telecom'})
        titres = [d['title'] for d in self._results(reponse.data)]
        self.assertEqual(titres, ['Contrat Telecom signé'])

    def test_le_proprietaire_est_restitue(self):
        self._document()
        reponse = self.client.get(self.DOCS)
        ligne = self._results(reponse.data)[0]
        self.assertEqual(ligne['owner_type'], 'contact')
        self.assertIn('Client GED', ligne['owner_label'])

    def test_filtre_sur_les_pieces_expirees(self):
        self._document(title='Attestation périmée',
                       expiry_date=date.today() - timedelta(days=10))
        self._document(title='Attestation valable',
                       expiry_date=date.today() + timedelta(days=200))

        reponse = self.client.get(self.DOCS, {'state': 'expired'})
        titres = [d['title'] for d in self._results(reponse.data)]
        self.assertEqual(titres, ['Attestation périmée'])

    def test_piece_confidentielle_masquee_aux_non_administrateurs(self):
        """La GED centrale est l'écran où une fuite passerait inaperçue."""
        self._document(title='Contrat de travail', is_confidential=True)
        self._document(title='Bon de commande')

        simple = User.objects.create_user(
            username='curieux_ged', email='cg@example.com', password='pw',
            default_company=self.company)
        UserCompanyRole.objects.create(
            user=simple, company=self.company, role='user', is_active=True)

        self.client.force_authenticate(simple)
        self.client.credentials(HTTP_X_COMPANY_ID=str(self.company.id))
        titres = [d['title'] for d in self._results(self.client.get(self.DOCS).data)]
        self.assertEqual(titres, ['Bon de commande'])

    def test_compteurs(self):
        self._document(expiry_date=date.today() - timedelta(days=5))
        self._document(expiry_date=date.today() + timedelta(days=10))
        self._document(legal_hold=True)

        reponse = self.client.get(f'{self.DOCS}stats/')
        self.assertEqual(reponse.status_code, 200, reponse.content)
        self.assertEqual(reponse.data['total'], 3)
        self.assertEqual(reponse.data['expired'], 1)
        self.assertEqual(reponse.data['expiring'], 1)
        self.assertEqual(reponse.data['unfiled'], 3)
        self.assertEqual(reponse.data['retained'], 1)

    def test_document_d_une_autre_societe_invisible(self):
        from django.contrib.contenttypes.models import ContentType

        etranger = Document.objects.create(
            company=self.other_company,
            content_type=ContentType.objects.get_for_model(Contact),
            object_id=1, title='Pièce voisine', file=_fichier())
        self.assert_tenant_isolated(self.DOCS, etranger.id)
