# backend/apps/accounting/tests/test_firm.py
"""Tests de l'espace expert-comptable.

C'est la **seule surface du produit qui traverse les sociétés**, donc la seule
où une erreur de filtre expose le dossier d'un autre cabinet. La moitié des
tests portent sur ce point.
"""
from datetime import date, timedelta

from apps.accounting.firm import DocumentRequest, dossiers_de
from apps.core.tests.crud_base import CompanyAPITestCase, make_company
from apps.users.models import User, UserCompanyRole


class CabinetTestCase(CompanyAPITestCase):
    DOSSIERS = '/api/v1/accounting/firm/dossiers/'
    DEMANDES = '/api/v1/accounting/document-requests/'

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        for societe in (cls.company, cls.other_company):
            societe.plan = 'enterprise'
            societe.save(update_fields=['plan'])
        cls.troisieme = make_company('C')
        cls.troisieme.plan = 'enterprise'
        cls.troisieme.save(update_fields=['plan'])

    def _comptable(self, username='cabinet', societes=()):
        user = User.objects.create_user(
            username=username, email=f'{username}@cabinet.tn', password='pw',
            default_company=societes[0] if societes else None)
        for societe in societes:
            UserCompanyRole.objects.create(
                user=user, company=societe, role='accountant', is_active=True)
        return user

    def _connecter(self, user, societe):
        self.client.force_authenticate(user)
        self.client.credentials(HTTP_X_COMPANY_ID=str(societe.id))


# --------------------------------------------------------------------------
# Le rôle
# --------------------------------------------------------------------------
class RoleTests(CabinetTestCase):

    def test_le_comptable_ne_voit_que_ses_sections(self):
        """Sans liste explicite, il hériterait de l'accès complet — donc de la paie."""
        comptable = self._comptable(societes=[self.company])
        role = UserCompanyRole.objects.get(user=comptable, company=self.company)
        self.assertIsNotNone(role.allowed_modules)
        self.assertIn('accounting', role.allowed_modules)
        self.assertNotIn('hr', role.allowed_modules)

    def test_il_n_administre_rien(self):
        comptable = self._comptable(societes=[self.company])
        role = UserCompanyRole.objects.get(user=comptable, company=self.company)
        self.assertFalse(role.can_manage_users)
        self.assertFalse(role.can_manage_company_settings)
        self.assertFalse(role.can_edit_contacts)

    def test_mais_il_consulte_et_exporte(self):
        comptable = self._comptable(societes=[self.company])
        role = UserCompanyRole.objects.get(user=comptable, company=self.company)
        self.assertTrue(role.can_view_financials)
        self.assertTrue(role.can_export_data)

    def test_la_paie_lui_est_fermee(self):
        comptable = self._comptable(societes=[self.company])
        self._connecter(comptable, self.company)
        self.assertEqual(self.client.get('/api/v1/hr/employees/').status_code, 403)


# --------------------------------------------------------------------------
# La vue cabinet
# --------------------------------------------------------------------------
class DossiersTests(CabinetTestCase):

    def test_un_cabinet_voit_ses_dossiers(self):
        comptable = self._comptable(societes=[self.company, self.other_company])
        self._connecter(comptable, self.company)

        reponse = self.client.get(self.DOSSIERS)
        self.assertEqual(reponse.status_code, 200, reponse.content)
        noms = {d['company_name'] for d in reponse.data}
        self.assertEqual(noms, {self.company.name, self.other_company.name})

    def test_il_ne_voit_jamais_un_dossier_qui_n_est_pas_le_sien(self):
        """L'erreur qui exposerait le dossier d'un autre cabinet."""
        comptable = self._comptable(societes=[self.company])
        self._connecter(comptable, self.company)

        noms = {d['company_name'] for d in self.client.get(self.DOSSIERS).data}
        self.assertNotIn(self.troisieme.name, noms)
        self.assertNotIn(self.other_company.name, noms)

    def test_un_role_desactive_retire_le_dossier(self):
        comptable = self._comptable(societes=[self.company, self.other_company])
        UserCompanyRole.objects.filter(
            user=comptable, company=self.other_company).update(is_active=False)
        self._connecter(comptable, self.company)

        noms = {d['company_name'] for d in self.client.get(self.DOSSIERS).data}
        self.assertEqual(noms, {self.company.name})

    def test_un_role_sans_droit_financier_n_ouvre_pas_de_dossier(self):
        """Un rôle d'agent sur une société ne fait pas entrer son dossier ici.

        Le filtre porte sur le droit financier, pas sur la liste de modules :
        ``allowed_modules = None`` vaut « accès complet » pour les comptes
        hérités, et un agent créé sans modules passerait au travers.
        """
        comptable = self._comptable(societes=[self.company])
        UserCompanyRole.objects.create(
            user=comptable, company=self.troisieme, role='agent', is_active=True)
        self._connecter(comptable, self.company)

        noms = {d['company_name'] for d in self.client.get(self.DOSSIERS).data}
        self.assertEqual(noms, {self.company.name})

    def test_les_indicateurs_repondent_a_par_ou_commencer(self):
        comptable = self._comptable(societes=[self.company])
        DocumentRequest.objects.create(
            company=self.company, label='Relevé bancaire de juillet',
            due_date=date.today() - timedelta(days=5))
        self._connecter(comptable, self.company)

        dossier = self.client.get(self.DOSSIERS).data[0]
        self.assertEqual(dossier['pending_documents'], 1)
        self.assertEqual(dossier['overdue_documents'], 1)
        self.assertIn('accounting_lock_date', dossier)

    def test_dossiers_de_suit_les_roles_actifs(self):
        comptable = self._comptable(societes=[self.company, self.troisieme])
        self.assertEqual(
            set(dossiers_de(comptable).values_list('id', flat=True)),
            {self.company.id, self.troisieme.id})


# --------------------------------------------------------------------------
# Demandes de pièces
# --------------------------------------------------------------------------
class DemandeDePieceTests(CabinetTestCase):

    def test_demande_crud_lifecycle(self):
        self.assert_crud_lifecycle(
            self.DEMANDES,
            create_payload={'label': 'Facture EDF de juin', 'period': 'juin 2026'},
            update_payload={'note': 'Reçue par e-mail, à déposer'})

    def test_le_demandeur_est_enregistre(self):
        reponse = self.client.post(self.DEMANDES, {'label': 'Relevé BIAT'},
                                   format='json')
        self.assertEqual(reponse.status_code, 201, reponse.content)
        self.assertEqual(reponse.data['requested_by'], self.user.id)
        self.assertEqual(reponse.data['status'], 'pending')

    def test_le_statut_ne_se_transmet_pas(self):
        """Sinon une demande naîtrait déjà fournie, sans que rien ne l'ait été."""
        reponse = self.client.post(
            self.DEMANDES, {'label': 'Pièce', 'status': 'provided'}, format='json')
        self.assertEqual(reponse.data['status'], 'pending')

    def test_marquer_fournie_avec_la_piece(self):
        from django.contrib.contenttypes.models import ContentType
        from django.core.files.uploadedfile import SimpleUploadedFile

        from apps.contacts.models import Contact
        from apps.core.models import Document

        contact = Contact.objects.create(company=self.company, name='Fournisseur')
        piece = Document.objects.create(
            company=self.company,
            content_type=ContentType.objects.get_for_model(Contact),
            object_id=contact.pk, title='Facture EDF',
            file=SimpleUploadedFile('f.pdf', b'%PDF', content_type='application/pdf'))

        demande = DocumentRequest.objects.create(
            company=self.company, label='Facture EDF de juin')
        reponse = self.client.post(f'{self.DEMANDES}{demande.id}/provide/',
                                   {'document': piece.id}, format='json')
        self.assertEqual(reponse.status_code, 200, reponse.content)
        self.assertEqual(reponse.data['status'], 'provided')
        self.assertEqual(reponse.data['document'], piece.id)

    def test_piece_d_une_autre_societe_refusee(self):
        from django.contrib.contenttypes.models import ContentType
        from django.core.files.uploadedfile import SimpleUploadedFile

        from apps.contacts.models import Contact
        from apps.core.models import Document

        etranger = Contact.objects.create(company=self.other_company, name='Voisin')
        piece = Document.objects.create(
            company=self.other_company,
            content_type=ContentType.objects.get_for_model(Contact),
            object_id=etranger.pk, title='Pièce voisine',
            file=SimpleUploadedFile('v.pdf', b'%PDF', content_type='application/pdf'))

        demande = DocumentRequest.objects.create(company=self.company, label='X')
        reponse = self.client.post(f'{self.DEMANDES}{demande.id}/provide/',
                                   {'document': piece.id}, format='json')
        self.assertEqual(reponse.status_code, 400)

    def test_sans_objet(self):
        """Le dire évite qu'on la redemande le mois suivant."""
        demande = DocumentRequest.objects.create(
            company=self.company, label='Facture de loyer')
        reponse = self.client.post(f'{self.DEMANDES}{demande.id}/waive/', {},
                                   format='json')
        self.assertEqual(reponse.data['status'], 'waived')

    def test_retard_signale(self):
        demande = DocumentRequest.objects.create(
            company=self.company, label='En retard',
            due_date=date.today() - timedelta(days=2))
        self.assertTrue(demande.is_overdue)

        demande.status = 'provided'
        self.assertFalse(demande.is_overdue, "une pièce fournie n'est plus en retard")

    def test_demande_d_une_autre_societe_invisible(self):
        etrangere = DocumentRequest.objects.create(
            company=self.other_company, label='Chez le voisin')
        self.assert_tenant_isolated(self.DEMANDES, etrangere.id)
