# backend/apps/accounting/tests/test_liasse.py
"""Tests des états manquants de la liasse, du FEC et des exports en lot.

L'enjeu n'est pas qu'un fichier se produise — c'est qu'il **boucle**. Un état
des flux qui ne retombe pas sur le solde des comptes de trésorerie est un état
faux qui a l'air juste, et c'est exactement ce qu'un contrôle relève.
"""
import zipfile
from datetime import date
from decimal import Decimal
from io import BytesIO

from apps.accounting import liasse
from apps.accounting.models import JournalEntry, JournalEntryLine, LedgerAccount
from apps.accounting.services import fec, flux_tresorerie, resultat_fiscal
from apps.accounting.models import TaxAdjustment
from apps.contacts.models import Contact
from apps.core.tests.crud_base import CompanyAPITestCase


class LiasseTestCase(CompanyAPITestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.company.plan = 'enterprise'
        cls.company.save(update_fields=['plan'])
        cls.contact = Contact.objects.create(
            company=cls.company, name='Client Liasse', is_customer=True)

        cls.comptes = {}
        for code, nom in [
            ('532', 'Banque'), ('411', 'Clients'), ('401', 'Fournisseurs'),
            ('213', 'Matériel'), ('164', 'Emprunts'), ('421', 'Personnel'),
            ('706', 'Prestations de services'), ('606', 'Achats'),
            ('6581', 'Amendes et pénalités'),
        ]:
            cls.comptes[code] = LedgerAccount.objects.create(
                company=cls.company, code=code, name=nom)

    def ecriture(self, jour, lignes, reference=''):
        """Écriture comptabilisée : lignes = [(code, débit, crédit), …]."""
        entree = JournalEntry.objects.create(
            company=self.company, date=jour, journal='OD',
            label='Test', reference=reference, is_posted=True)
        for code, debit, credit in lignes:
            JournalEntryLine.objects.create(
                entry=entree, account=self.comptes[code],
                label='ligne', debit=Decimal(str(debit)), credit=Decimal(str(credit)))
        return entree


# --------------------------------------------------------------------------
# Flux de trésorerie
# --------------------------------------------------------------------------
class FluxTests(LiasseTestCase):

    def _flux(self):
        return flux_tresorerie.build(
            self.company, date(2026, 1, 1), date(2026, 12, 31))

    def test_encaissement_client_classe_en_exploitation(self):
        self.ecriture(date(2026, 3, 10), [('532', 5000, 0), ('411', 0, 5000)])
        rapport = self._flux()
        exploitation = next(s for s in rapport['sections'] if s['key'] == 'exploitation')
        clients = next(l for l in exploitation['lines'] if l['key'] == 'clients')
        self.assertEqual(Decimal(clients['amount']), Decimal('5000.000'))

    def test_acquisition_immobilisation_classee_en_investissement(self):
        self.ecriture(date(2026, 4, 1), [('213', 12000, 0), ('532', 0, 12000)])
        rapport = self._flux()
        invest = next(s for s in rapport['sections'] if s['key'] == 'investissement')
        self.assertEqual(Decimal(invest['subtotal']), Decimal('-12000.000'))

    def test_emprunt_classe_en_financement(self):
        self.ecriture(date(2026, 2, 1), [('532', 30000, 0), ('164', 0, 30000)])
        rapport = self._flux()
        financement = next(s for s in rapport['sections'] if s['key'] == 'financement')
        self.assertEqual(Decimal(financement['subtotal']), Decimal('30000.000'))

    def test_les_virements_internes_ne_gonflent_rien(self):
        """Un montant qui n'a jamais quitté l'entreprise ne doit pas apparaître."""
        LedgerAccount.objects.create(company=self.company, code='54', name='Caisse')
        self.comptes['54'] = LedgerAccount.objects.get(company=self.company, code='54')
        self.ecriture(date(2026, 5, 1), [('54', 800, 0), ('532', 0, 800)])

        rapport = self._flux()
        self.assertEqual(rapport['internal_transfers'], 1)
        self.assertEqual(Decimal(rapport['net_change']), Decimal('0.000'))

    def test_l_etat_boucle_sur_le_solde_des_comptes(self):
        """Le seul contrôle qui dit si l'état est juste."""
        self.ecriture(date(2026, 3, 10), [('532', 5000, 0), ('411', 0, 5000)])
        self.ecriture(date(2026, 4, 1), [('213', 1200, 0), ('532', 0, 1200)])
        self.ecriture(date(2026, 6, 1), [('421', 3000, 0), ('532', 0, 3000)])

        rapport = self._flux()
        self.assertEqual(Decimal(rapport['closing_cash']),
                         Decimal(rapport['ledger_closing_cash']))

    def test_la_tresorerie_d_ouverture_exclut_la_periode(self):
        self.ecriture(date(2025, 12, 20), [('532', 2000, 0), ('411', 0, 2000)])
        self.ecriture(date(2026, 3, 10), [('532', 500, 0), ('411', 0, 500)])

        rapport = self._flux()
        self.assertEqual(Decimal(rapport['opening_cash']), Decimal('2000.000'))
        self.assertEqual(Decimal(rapport['net_change']), Decimal('500.000'))
        self.assertEqual(Decimal(rapport['closing_cash']), Decimal('2500.000'))

    def test_ecriture_complexe_ventilee_au_prorata(self):
        """Un règlement qui solde un client et paie un fournisseur d'un coup."""
        self.ecriture(date(2026, 7, 1), [
            ('532', 0, 1000), ('401', 600, 0), ('421', 400, 0)])
        rapport = self._flux()
        exploitation = next(s for s in rapport['sections'] if s['key'] == 'exploitation')
        par_cle = {l['key']: Decimal(l['amount']) for l in exploitation['lines']}
        self.assertEqual(par_cle['fournisseurs'], Decimal('-600.000'))
        self.assertEqual(par_cle['personnel'], Decimal('-400.000'))


# --------------------------------------------------------------------------
# Résultat fiscal
# --------------------------------------------------------------------------
class ResultatFiscalTests(LiasseTestCase):

    def _fiscal(self):
        return resultat_fiscal.build(
            self.company, date(2026, 1, 1), date(2026, 12, 31))

    def test_resultat_comptable_calcule(self):
        self.ecriture(date(2026, 3, 1), [('411', 10000, 0), ('706', 0, 10000)])
        self.ecriture(date(2026, 3, 2), [('606', 4000, 0), ('401', 0, 4000)])

        rapport = self._fiscal()
        self.assertEqual(Decimal(rapport['accounting_result']), Decimal('6000.000'))

    def test_sans_retraitement_le_fiscal_egale_le_comptable_et_le_dit(self):
        """Presque jamais exact — l'écran doit le signaler, pas le taire."""
        self.ecriture(date(2026, 3, 1), [('411', 10000, 0), ('706', 0, 10000)])
        rapport = self._fiscal()
        self.assertEqual(rapport['tax_result'], rapport['accounting_result'])
        self.assertEqual(rapport['adjustments_entered'], 0)

    def test_les_comptes_usuels_sont_proposes_jamais_appliques(self):
        """La ligne que ce module ne franchit pas."""
        self.ecriture(date(2026, 5, 1), [('6581', 900, 0), ('532', 0, 900)])
        rapport = self._fiscal()

        propositions = {p['account_code'] for p in rapport['suggested_reintegrations']}
        self.assertIn('6581', propositions)
        # Proposé, mais pas compté : le résultat fiscal n'a pas bougé.
        self.assertEqual(rapport['total_reintegrations'], '0.000')

    def test_un_retraitement_saisi_deplace_le_resultat(self):
        self.ecriture(date(2026, 3, 1), [('411', 10000, 0), ('706', 0, 10000)])
        from apps.accounting.services.bilan_sce import fiscal_year_bounds

        _, _, exercice = fiscal_year_bounds(self.company, date(2026, 12, 31))
        TaxAdjustment.objects.create(
            company=self.company, fiscal_year=exercice, kind='reintegration',
            label='Amendes', amount=Decimal('900.000'))

        rapport = self._fiscal()
        self.assertEqual(Decimal(rapport['tax_result']), Decimal('10900.000'))
        self.assertEqual(rapport['adjustments_entered'], 1)

    def test_pas_d_impot_sur_un_resultat_negatif(self):
        self.ecriture(date(2026, 3, 2), [('606', 4000, 0), ('401', 0, 4000)])
        rapport = self._fiscal()
        self.assertLess(Decimal(rapport['tax_result']), 0)
        self.assertEqual(Decimal(rapport['tax_due']), Decimal('0.000'))


# --------------------------------------------------------------------------
# FEC
# --------------------------------------------------------------------------
class FecTests(LiasseTestCase):

    def test_une_ligne_par_ligne_d_ecriture(self):
        """Un FEC agrégé est refusé à l'import et rend le contrôle impossible."""
        self.ecriture(date(2026, 3, 1), [('411', 10000, 0), ('706', 0, 10000)])
        lignes = fec.build_rows(self.company, date(2026, 1, 1), date(2026, 12, 31))
        self.assertEqual(len(lignes), 2)

    def test_les_brouillons_sont_exclus(self):
        brouillon = JournalEntry.objects.create(
            company=self.company, date=date(2026, 4, 1), journal='OD',
            label='Brouillon', is_posted=False)
        JournalEntryLine.objects.create(
            entry=brouillon, account=self.comptes['411'],
            label='x', debit=Decimal('500'), credit=Decimal('0'))

        lignes = fec.build_rows(self.company, date(2026, 1, 1), date(2026, 12, 31))
        self.assertEqual(lignes, [])

    def test_format_du_fichier(self):
        self.ecriture(date(2026, 3, 1), [('411', 1234.5, 0), ('706', 0, 1234.5)])
        nom, contenu, nombre = fec.build_file(
            self.company, date(2026, 1, 1), date(2026, 12, 31))

        texte = contenu.decode('utf-8-sig')
        entete, premiere = texte.splitlines()[0], texte.splitlines()[1]
        self.assertEqual(entete.split('|'), fec.COLONNES)
        self.assertEqual(len(premiere.split('|')), 18)
        self.assertIn('20260301', premiere)
        self.assertIn('1234,50', premiere)
        self.assertEqual(nombre, 2)
        self.assertTrue(nom.endswith('.txt'))

    def test_les_separateurs_dans_un_libelle_ne_decalent_pas_les_colonnes(self):
        """Une barre verticale dans un libellé casse tout le fichier."""
        entree = self.ecriture(date(2026, 3, 1), [('411', 100, 0), ('706', 0, 100)])
        ligne = entree.lines.first() if hasattr(entree, 'lines') else \
            JournalEntryLine.objects.filter(entry=entree).first()
        ligne.label = 'Facture | mars\nsuite'
        ligne.save(update_fields=['label'])

        _, contenu, _ = fec.build_file(
            self.company, date(2026, 1, 1), date(2026, 12, 31))
        for ligne_texte in contenu.decode('utf-8-sig').splitlines():
            self.assertEqual(len(ligne_texte.split('|')), 18)


# --------------------------------------------------------------------------
# Liasse
# --------------------------------------------------------------------------
class LiasseXmlTests(LiasseTestCase):

    def test_six_fichiers_produits(self):
        self.ecriture(date(2026, 3, 1), [('411', 10000, 0), ('706', 0, 10000)])
        resultat = liasse.build(self.company, date(2026, 1, 1), date(2026, 12, 31))

        codes = [f['code'] for f in resultat['files']]
        self.assertEqual(codes, ['F6001', 'F6002', 'F6003', 'F6004', 'F6005', 'F6006'])
        for fichier in resultat['files']:
            self.assertTrue(fichier['content'].startswith(b'<?xml'))

    def test_le_fichier_n_est_jamais_annonce_comme_valide(self):
        """Personne ne doit déposer en croyant que le schéma a été confronté."""
        resultat = liasse.build(self.company, date(2026, 1, 1), date(2026, 12, 31))
        self.assertFalse(resultat['schema_validated'])

    def test_les_anomalies_sont_remontees(self):
        resultat = liasse.build(self.company, date(2026, 1, 1), date(2026, 12, 31))
        self.assertTrue(any('retraitement' in a for a in resultat['warnings']))

    def test_le_mode_strict_refuse_de_produire(self):
        with self.assertRaises(liasse.LiasseValidationError):
            liasse.build(self.company, date(2026, 1, 1), date(2026, 12, 31),
                         strict=True)

    def test_le_resultat_fiscal_figure_dans_le_f6005(self):
        self.ecriture(date(2026, 3, 1), [('411', 10000, 0), ('706', 0, 10000)])
        resultat = liasse.build(self.company, date(2026, 1, 1), date(2026, 12, 31))
        f6005 = next(f for f in resultat['files'] if f['code'] == 'F6005')
        self.assertIn(b'ResultatComptable', f6005['content'])
        self.assertIn(b'10000.000', f6005['content'])


# --------------------------------------------------------------------------
# API
# --------------------------------------------------------------------------
class ExportApiTests(LiasseTestCase):
    BASE = '/api/v1/accounting/reports'

    def setUp(self):
        super().setUp()
        self.ecriture(date(2026, 3, 1), [('411', 10000, 0), ('706', 0, 10000)])
        self.ecriture(date(2026, 3, 5), [('532', 4000, 0), ('411', 0, 4000)])
        self.periode = {'date_from': '2026-01-01', 'date_to': '2026-12-31'}

    def test_flux_par_l_api(self):
        reponse = self.client.get(f'{self.BASE}/cash-flow-statement/', self.periode)
        self.assertEqual(reponse.status_code, 200, reponse.content)
        self.assertIn('sections', reponse.data)

    def test_resultat_fiscal_par_l_api(self):
        reponse = self.client.get(f'{self.BASE}/tax-result/', self.periode)
        self.assertEqual(reponse.status_code, 200, reponse.content)
        self.assertEqual(Decimal(reponse.data['accounting_result']), Decimal('10000.000'))

    def test_apercu_de_la_liasse(self):
        reponse = self.client.get(f'{self.BASE}/liasse/', self.periode)
        self.assertEqual(reponse.status_code, 200, reponse.content)
        self.assertEqual(len(reponse.data['files']), 6)
        self.assertFalse(reponse.data['schema_validated'])

    def test_liasse_en_archive(self):
        reponse = self.client.get(f'{self.BASE}/liasse/export/', self.periode)
        self.assertEqual(reponse.status_code, 200)
        archive = zipfile.ZipFile(BytesIO(reponse.content))
        self.assertEqual(len(archive.namelist()), 6)
        self.assertTrue(all(n.endswith('.xml') for n in archive.namelist()))

    def test_liasse_stricte_refusee_si_anomalie(self):
        reponse = self.client.get(
            f'{self.BASE}/liasse/export/', {**self.periode, 'strict': '1'})
        self.assertEqual(reponse.status_code, 400)
        self.assertIn('details', reponse.data)

    def test_fec_par_l_api(self):
        reponse = self.client.get(f'{self.BASE}/fec/', self.periode)
        self.assertEqual(reponse.status_code, 200, reponse.content)
        self.assertEqual(reponse['X-Fec-Lines'], '4')

    def test_fec_vide_refuse(self):
        reponse = self.client.get(
            f'{self.BASE}/fec/', {'date_from': '2020-01-01', 'date_to': '2020-12-31'})
        self.assertEqual(reponse.status_code, 400)

    def test_export_en_lot(self):
        """Le geste du cabinet en fin de mois : sortir le dossier, pas un rapport."""
        reponse = self.client.get(f'{self.BASE}/batch-export/',
                                  {**self.periode, 'fec': '1'})
        self.assertEqual(reponse.status_code, 200, reponse.content)
        archive = zipfile.ZipFile(BytesIO(reponse.content))
        noms = archive.namelist()
        self.assertIn('balance.xlsx', noms)
        self.assertTrue(any(n.endswith('.txt') for n in noms), 'le FEC doit être joint')

    def test_un_rapport_en_echec_ne_prive_pas_des_autres(self):
        reponse = self.client.get(
            f'{self.BASE}/batch-export/',
            {**self.periode, 'reports': 'balance,inexistant'})
        self.assertEqual(reponse.status_code, 200, reponse.content)
        self.assertEqual(reponse['X-Failed-Reports'], 'inexistant')
        archive = zipfile.ZipFile(BytesIO(reponse.content))
        self.assertIn('balance.xlsx', archive.namelist())
