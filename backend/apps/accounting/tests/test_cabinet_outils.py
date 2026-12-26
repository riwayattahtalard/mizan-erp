# backend/apps/accounting/tests/test_cabinet_outils.py
"""Tests des outils du cabinet : calendrier, contrôles, reprise, export en lot.

La reprise de balance concentre le risque : une balance déséquilibrée importée
donne un bilan faux dès le premier jour, et l'écart se promène ensuite
d'exercice en exercice sans qu'on sache d'où il vient.
"""
import zipfile
from datetime import date
from decimal import Decimal
from io import BytesIO

from django.core.files.uploadedfile import SimpleUploadedFile

from apps.accounting.firm import controles_cloture
from apps.accounting.models import JournalEntry, JournalEntryLine, LedgerAccount
from apps.accounting.services import import_balance
from apps.contacts.models import Contact
from apps.core.tests.crud_base import CompanyAPITestCase, make_company
from apps.users.models import User, UserCompanyRole


class CabinetTestCase(CompanyAPITestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        for societe in (cls.company, cls.other_company):
            societe.plan = 'enterprise'
            societe.save(update_fields=['plan'])
        cls.comptes = {
            code: LedgerAccount.objects.create(
                company=cls.company, code=code, name=nom)
            for code, nom in [('411', 'Clients'), ('706', 'Ventes'),
                              ('532', 'Banque'), ('401', 'Fournisseurs')]
        }

    def ecriture(self, jour, lignes, posted=True):
        entree = JournalEntry.objects.create(
            company=self.company, date=jour, journal='OD', label='T',
            is_posted=posted)
        for code, debit, credit in lignes:
            JournalEntryLine.objects.create(
                entry=entree, account=self.comptes[code], label='l',
                debit=Decimal(str(debit)), credit=Decimal(str(credit)))
        return entree


# --------------------------------------------------------------------------
# Reprise de balance
# --------------------------------------------------------------------------
class RepriseTests(CabinetTestCase):
    URL = '/api/v1/accounting/balance-import/'

    CSV_OK = (
        "Compte;Libelle;Debit;Credit\n"
        "411;Clients;12000,000;0\n"
        "532;Banque;3000,000;0\n"
        "401;Fournisseurs;0;5000,000\n"
        "101;Capital;0;10000,000\n"
    )

    def _fichier(self, contenu, nom='balance.csv'):
        return SimpleUploadedFile(nom, contenu.encode('utf-8'), content_type='text/csv')

    def test_lecture_tolerante_des_colonnes_et_des_montants(self):
        """Chaque logiciel nomme ses colonnes autrement — refuser sur l'intitulé
        serait perdre l'utilisateur dès la première étape."""
        lignes = import_balance.parse(
            "N Compte;Intitulé;Solde débiteur;Solde créditeur\n"
            "411;Clients;1 200,500;0\n")
        self.assertEqual(lignes[0]['code'], '411')
        self.assertEqual(lignes[0]['debit'], Decimal('1200.500'))

    def test_colonne_solde_unique(self):
        lignes = import_balance.parse("Compte;Solde\n411;1500,000\n401;-800,000\n")
        self.assertEqual(lignes[0]['debit'], Decimal('1500.000'))
        self.assertEqual(lignes[1]['credit'], Decimal('800.000'))

    def test_apercu_avant_ecriture(self):
        """Un import qui s'exécute d'abord est un import qu'on n'ose pas relancer."""
        reponse = self.client.post(
            self.URL, {'file': self._fichier(self.CSV_OK)}, format='multipart')
        self.assertEqual(reponse.status_code, 200, reponse.content)
        self.assertFalse(reponse.data['applied'])
        self.assertTrue(reponse.data['preview']['balanced'])
        self.assertEqual(reponse.data['preview']['lines'], 4)
        self.assertIn('101', reponse.data['preview']['unknown_accounts'])
        self.assertFalse(JournalEntry.objects.filter(journal='AN').exists())

    def test_reprise_appliquee(self):
        reponse = self.client.post(self.URL, {
            'file': self._fichier(self.CSV_OK), 'confirm': '1',
            'opening_date': '2026-01-01',
        }, format='multipart')
        self.assertEqual(reponse.status_code, 200, reponse.content)
        self.assertTrue(reponse.data['applied'])

        entree = JournalEntry.objects.get(company=self.company, journal='AN')
        self.assertEqual(entree.date, date(2026, 1, 1))
        self.assertEqual(entree.lines.count(), 4)
        self.assertIn('101', reponse.data['result']['created_accounts'])

    def test_balance_desequilibree_refusee(self):
        """Elle donnerait un bilan faux dès le premier jour."""
        reponse = self.client.post(self.URL, {
            'file': self._fichier("Compte;Debit;Credit\n411;1000;0\n401;0;800\n"),
            'confirm': '1', 'opening_date': '2026-01-01',
        }, format='multipart')
        self.assertEqual(reponse.status_code, 400)
        self.assertFalse(JournalEntry.objects.filter(journal='AN').exists())

    def test_double_reprise_refusee(self):
        """Sinon les soldes doublent, et personne ne le voit avant le bilan."""
        charge = {'confirm': '1', 'opening_date': '2026-01-01'}
        self.client.post(self.URL, {'file': self._fichier(self.CSV_OK), **charge},
                         format='multipart')
        seconde = self.client.post(
            self.URL, {'file': self._fichier(self.CSV_OK), **charge}, format='multipart')
        self.assertEqual(seconde.status_code, 400)
        self.assertEqual(JournalEntry.objects.filter(journal='AN').count(), 1)

    def test_fichier_illisible_refuse(self):
        reponse = self.client.post(
            self.URL, {'file': self._fichier("n'importe quoi\nsans colonnes\n")},
            format='multipart')
        self.assertEqual(reponse.status_code, 400)

    def test_fichier_absent_refuse(self):
        self.assertEqual(self.client.post(self.URL, {}, format='multipart').status_code, 400)

    def test_les_comptes_crees_sont_annonces(self):
        """Un plan comptable qui grossit à l'insu de son propriétaire ne veut plus rien dire."""
        reponse = self.client.post(self.URL, {
            'file': self._fichier(self.CSV_OK), 'confirm': '1',
            'opening_date': '2026-01-01',
        }, format='multipart')
        self.assertEqual(reponse.data['result']['created_accounts'], ['101'])


# --------------------------------------------------------------------------
# Contrôles de clôture
# --------------------------------------------------------------------------
class ControlesTests(CabinetTestCase):
    URL = '/api/v1/accounting/closing-checks/'

    def test_dossier_propre_pret_a_clore(self):
        self.ecriture(date(2026, 3, 1), [('411', 1000, 0), ('706', 0, 1000)])
        rapport = controles_cloture(self.company, date(2026, 1, 1), date(2026, 12, 31))
        self.assertEqual(rapport['blocking'], 0)
        self.assertTrue(rapport['ready_to_close'])

    def test_une_ecriture_en_brouillon_bloque(self):
        """Elle n'existe dans aucun état : la clôture serait fausse."""
        self.ecriture(date(2026, 3, 1), [('411', 1000, 0), ('706', 0, 1000)], posted=False)
        rapport = controles_cloture(self.company, date(2026, 1, 1), date(2026, 12, 31))
        cles = {c['key'] for c in rapport['checks']}
        self.assertIn('draft_entries', cles)
        self.assertFalse(rapport['ready_to_close'])

    def test_chaque_controle_dit_quoi_faire(self):
        """Un diagnostic sans geste correspondant se referme aussi vite qu'il s'ouvre."""
        self.ecriture(date(2026, 3, 1), [('411', 1000, 0), ('706', 0, 1000)], posted=False)
        rapport = controles_cloture(self.company, date(2026, 1, 1), date(2026, 12, 31))
        for controle in rapport['checks']:
            self.assertTrue(controle['action'], f"{controle['key']} sans geste")

    def test_pieces_demandees_non_fournies_signalees(self):
        from apps.accounting.firm import DocumentRequest

        DocumentRequest.objects.create(company=self.company, label='Relevé BIAT')
        rapport = controles_cloture(self.company, date(2026, 1, 1), date(2026, 12, 31))
        cles = {c['key'] for c in rapport['checks']}
        self.assertIn('pending_documents', cles)

    def test_par_l_api(self):
        reponse = self.client.get(
            self.URL, {'date_from': '2026-01-01', 'date_to': '2026-12-31'})
        self.assertEqual(reponse.status_code, 200, reponse.content)
        self.assertIn('ready_to_close', reponse.data)


# --------------------------------------------------------------------------
# Vue cabinet : calendrier, contrôles, export
# --------------------------------------------------------------------------
class VueCabinetTests(CabinetTestCase):

    def _comptable(self, societes):
        user = User.objects.create_user(
            username='cab_outils', email='co@cabinet.tn', password='pw',
            default_company=societes[0])
        for societe in societes:
            UserCompanyRole.objects.create(
                user=user, company=societe, role='accountant', is_active=True)
        self.client.force_authenticate(user)
        self.client.credentials(HTTP_X_COMPANY_ID=str(societes[0].id))
        return user

    def test_calendrier_consolide(self):
        self._comptable([self.company, self.other_company])
        reponse = self.client.get('/api/v1/accounting/firm/calendar/')
        self.assertEqual(reponse.status_code, 200, reponse.content)
        self.assertIsInstance(reponse.data, list)
        # Chaque ligne nomme son dossier : sans cela, la vue consolidée
        # n'apprend rien qu'on ne sache déjà.
        for ligne in reponse.data:
            self.assertIn('company_name', ligne)

    def test_le_calendrier_ne_montre_que_ses_dossiers(self):
        troisieme = make_company('T')
        self._comptable([self.company])
        reponse = self.client.get('/api/v1/accounting/firm/calendar/')
        noms = {l['company_name'] for l in reponse.data}
        self.assertNotIn(troisieme.name, noms)

    def test_controles_sur_tous_les_dossiers(self):
        self._comptable([self.company, self.other_company])
        reponse = self.client.get('/api/v1/accounting/firm/checks/')
        self.assertEqual(reponse.status_code, 200, reponse.content)
        self.assertEqual(len(reponse.data), 2)

    def test_export_multi_dossiers_range_par_societe(self):
        """Une archive de six cents fichiers à plat ne se distingue pas d'une archive vide."""
        self.ecriture(date(2026, 3, 1), [('411', 1000, 0), ('706', 0, 1000)])
        self._comptable([self.company, self.other_company])

        reponse = self.client.get('/api/v1/accounting/firm/batch-export/',
                                  {'reports': 'balance'})
        self.assertEqual(reponse.status_code, 200, reponse.content)
        archive = zipfile.ZipFile(BytesIO(reponse.content))
        noms = archive.namelist()
        self.assertTrue(all('/' in n for n in noms), 'chaque dossier a son répertoire')
        self.assertTrue(any(n.startswith('Company_A/') for n in noms))

    def test_un_utilisateur_sans_droit_financier_ne_voit_rien(self):
        agent = User.objects.create_user(
            username='agent_cab', email='ac@example.com', password='pw',
            default_company=self.company)
        UserCompanyRole.objects.create(
            user=agent, company=self.company, role='agent', is_active=True)
        self.client.force_authenticate(agent)
        self.client.credentials(HTTP_X_COMPANY_ID=str(self.company.id))

        reponse = self.client.get('/api/v1/accounting/firm/calendar/')
        # Soit la section lui est fermée, soit la liste est vide — jamais des
        # données d'un dossier auquel il n'a pas droit.
        if reponse.status_code == 200:
            self.assertEqual(reponse.data, [])
        else:
            self.assertEqual(reponse.status_code, 403)
