# backend/apps/reporting/tests.py
"""Tests des rapports paramétrables.

Un constructeur de rapports est une surface d'exfiltration s'il n'est pas tenu :
une colonne devinée, un jeu de données hors section, et le mot de passe hashé ou
le jeton d'un portail sortent en tableur. Les tests d'accès pèsent donc autant
que ceux de calcul.
"""
from datetime import date, timedelta
from decimal import Decimal

from apps.billing.models import Invoice, InvoiceItem
from apps.contacts.models import Contact
from apps.core.money import get_tnd_currency
from apps.core.tests.crud_base import CompanyAPITestCase
from apps.reporting import engine, registry
from apps.reporting.models import ReportDefinition
from apps.users.models import User, UserCompanyRole


class RapportTestCase(CompanyAPITestCase):
    BASE = '/api/v1/reporting/reports/'

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.company.plan = 'enterprise'
        cls.company.save(update_fields=['plan'])
        cls.gros = Contact.objects.create(
            company=cls.company, name='Telecom', is_customer=True)
        cls.petit = Contact.objects.create(
            company=cls.company, name='Boulangerie Nour', is_customer=True)

    def _facture(self, client, montant, statut='open', jour=None):
        facture = Invoice.objects.create(
            company=self.company, contact=client, currency=get_tnd_currency(),
            invoice_date=jour or date.today(),
            due_date=(jour or date.today()) + timedelta(days=30), status=statut)
        InvoiceItem.objects.create(
            invoice=facture, description='Prestation', quantity=1,
            unit_price=Decimal(str(montant)), tax_rate=Decimal('0'))
        facture.save()
        return facture

    def _definition(self, **extra):
        champs = {
            'company': self.company, 'name': 'Ventes', 'dataset': 'billing.invoices',
            'columns': ['invoice_number', 'contact_name', 'subtotal_ht'],
            'owner': self.user,
        }
        champs.update(extra)
        return ReportDefinition.objects.create(**champs)


# --------------------------------------------------------------------------
# Exécution
# --------------------------------------------------------------------------
class ExecutionTests(RapportTestCase):

    def test_rapport_detaille(self):
        self._facture(self.gros, 5000)
        self._facture(self.petit, 300)

        resultat = engine.run(self._definition(), self.company.id)
        self.assertEqual(resultat['row_count'], 2)
        self.assertEqual([c['key'] for c in resultat['columns']],
                         ['invoice_number', 'contact_name', 'subtotal_ht'])
        # Sur le HT : le TTC porterait aussi le timbre fiscal, ajouté par
        # facture, et l'attente cesserait de décrire ce qu'on a saisi.
        self.assertEqual(Decimal(resultat['totals']['subtotal_ht']), Decimal('5300.000'))

    def test_les_totaux_ne_portent_que_sur_les_colonnes_agregeables(self):
        """Additionner un numéro de facture produit un nombre sans signification."""
        self._facture(self.gros, 5000)
        resultat = engine.run(self._definition(), self.company.id)
        self.assertIn('subtotal_ht', resultat['totals'])
        self.assertNotIn('invoice_number', resultat['totals'])

    def test_filtre(self):
        """Sur le type de document : le statut, lui, est recalculé à la
        sauvegarde en fonction des règlements, et ne se force pas."""
        self._facture(self.gros, 5000)
        avoir = self._facture(self.petit, 300)
        Invoice.objects.filter(pk=avoir.pk).update(document_type='credit_note')

        definition = self._definition(
            filters=[{'field': 'document_type', 'op': 'eq', 'value': 'credit_note'}])
        resultat = engine.run(definition, self.company.id)
        self.assertEqual(resultat['row_count'], 1)

    def test_filtre_de_comparaison(self):
        self._facture(self.gros, 5000)
        self._facture(self.petit, 300)

        definition = self._definition(
            filters=[{'field': 'subtotal_ht', 'op': 'gt', 'value': '1000'}])
        self.assertEqual(engine.run(definition, self.company.id)['row_count'], 1)

    def test_filtre_contient(self):
        self._facture(self.gros, 5000)
        self._facture(self.petit, 300)

        definition = self._definition(
            filters=[{'field': 'contact_name', 'op': 'contains', 'value': 'telecom'}])
        resultat = engine.run(definition, self.company.id)
        self.assertEqual(resultat['rows'][0]['contact_name'], 'Telecom')

    def test_regroupement_avec_agregat(self):
        self._facture(self.gros, 5000)
        self._facture(self.gros, 3000)
        self._facture(self.petit, 300)

        definition = self._definition(
            group_by='contact_name',
            aggregates=[{'field': 'subtotal_ht', 'function': 'sum'}])
        resultat = engine.run(definition, self.company.id)

        self.assertTrue(resultat['grouped'])
        par_client = {l['contact_name']: l for l in resultat['rows']}
        self.assertEqual(par_client['Telecom']['_count'], 2)
        self.assertEqual(Decimal(par_client['Telecom']['sum_subtotal_ht']),
                         Decimal('8000.000'))

    def test_agreger_une_colonne_non_agregeable_est_refuse(self):
        definition = self._definition(
            group_by='status',
            aggregates=[{'field': 'invoice_number', 'function': 'sum'}])
        with self.assertRaises(engine.ReportError):
            engine.run(definition, self.company.id)

    def test_colonne_inconnue_refusee(self):
        """Sans ce contrôle, « password » deviendrait un nom de colonne valide."""
        definition = self._definition(columns=['invoice_number', 'portal_token'])
        with self.assertRaises(engine.ReportError):
            engine.run(definition, self.company.id)

    def test_filtre_sur_colonne_inconnue_refuse(self):
        definition = self._definition(
            filters=[{'field': 'secret', 'op': 'eq', 'value': 'x'}])
        with self.assertRaises(engine.ReportError):
            engine.run(definition, self.company.id)

    def test_troncature_signalee(self):
        """Un rapport tronqué qui se lit comme complet fait paraître les totaux faux."""
        for _ in range(5):
            self._facture(self.gros, 100)

        definition = self._definition(limit=2)
        resultat = engine.run(definition, self.company.id)
        self.assertEqual(resultat['row_count'], 2)
        self.assertEqual(resultat['total_rows'], 5)
        self.assertTrue(resultat['truncated'])
        # Le total porte sur l'ensemble, pas sur les deux lignes affichées.
        self.assertEqual(Decimal(resultat['totals']['subtotal_ht']), Decimal('500.000'))

    def test_isolation_multi_societe(self):
        etranger = Contact.objects.create(
            company=self.other_company, name='Voisin', is_customer=True)
        Invoice.objects.create(
            company=self.other_company, contact=etranger, currency=get_tnd_currency(),
            invoice_date=date.today(), due_date=date.today(), status='open')
        self._facture(self.gros, 1000)

        resultat = engine.run(self._definition(), self.company.id)
        noms = {l['contact_name'] for l in resultat['rows']}
        self.assertEqual(noms, {'Telecom'})

    def test_jeu_de_donnees_disparu(self):
        definition = self._definition(dataset='app.retiree')
        with self.assertRaises(engine.ReportError):
            engine.run(definition, self.company.id)


# --------------------------------------------------------------------------
# Accès
# --------------------------------------------------------------------------
class AccesTests(RapportTestCase):

    def _restreint(self, modules):
        user = User.objects.create_user(
            username='restreint', email='r@example.com', password='pw',
            default_company=self.company)
        UserCompanyRole.objects.create(
            user=user, company=self.company, role='user', is_active=True,
            allowed_modules=modules)
        self.client.force_authenticate(user)
        self.client.credentials(HTTP_X_COMPANY_ID=str(self.company.id))
        return user

    def test_les_jeux_de_donnees_suivent_les_sections(self):
        """Un utilisateur cantonné aux passages ne bâtit pas de rapport sur la paie."""
        self._restreint(['passages', 'dashboard'])
        reponse = self.client.get(f'{self.BASE}datasets/')
        self.assertEqual(reponse.status_code, 200, reponse.content)
        cles = {d['key'] for d in reponse.data}
        self.assertIn('scheduling.appointments', cles)
        self.assertNotIn('billing.invoices', cles)

    def test_executer_un_rapport_hors_section_est_refuse(self):
        definition = self._definition()
        self._restreint(['passages', 'dashboard'])
        # Le rapport est partagé pour être visible, mais son exécution doit
        # rester fermée : c'est la donnée qui est protégée, pas la définition.
        ReportDefinition.objects.filter(pk=definition.pk).update(is_shared=True)

        reponse = self.client.get(f'{self.BASE}{definition.id}/run/')
        self.assertEqual(reponse.status_code, 403)

    def test_un_rapport_prive_n_apparait_pas_chez_les_autres(self):
        self._definition(name='Mon brouillon', is_shared=False)
        autre = self._restreint(None)
        noms = {r['name'] for r in self.client.get(self.BASE).data}
        self.assertNotIn('Mon brouillon', noms)
        self.assertIsNotNone(autre.pk)

    def test_un_rapport_partage_est_visible(self):
        self._definition(name='Ventes du mois', is_shared=True)
        self._restreint(None)
        noms = {r['name'] for r in self.client.get(self.BASE).data}
        self.assertIn('Ventes du mois', noms)


# --------------------------------------------------------------------------
# API
# --------------------------------------------------------------------------
class ApiTests(RapportTestCase):

    def _payload(self, **extra):
        base = {
            'name': 'Ventes par client', 'dataset': 'billing.invoices',
            'columns': ['invoice_number', 'contact_name', 'total_amount'],
        }
        base.update(extra)
        return base

    def test_report_crud_lifecycle(self):
        self.assert_crud_lifecycle(
            self.BASE, create_payload=self._payload(),
            update_payload={'description': 'Chiffre d\'affaires par client'})

    def test_jeu_de_donnees_inconnu_refuse(self):
        reponse = self.client.post(
            self.BASE, self._payload(dataset='inexistant.chose'), format='json')
        self.assertEqual(reponse.status_code, 400)

    def test_colonne_inconnue_refusee_a_l_enregistrement(self):
        """Mieux vaut refuser à la sauvegarde qu'à l'exécution, deux mois plus tard."""
        reponse = self.client.post(
            self.BASE, self._payload(columns=['invoice_number', 'portal_token']),
            format='json')
        self.assertEqual(reponse.status_code, 400)

    def test_plafond_deraisonnable_refuse(self):
        reponse = self.client.post(
            self.BASE, self._payload(limit=50000), format='json')
        self.assertEqual(reponse.status_code, 400)

    def test_execution_par_l_api(self):
        self._facture(self.gros, 4200)
        definition = self._definition()
        reponse = self.client.get(f'{self.BASE}{definition.id}/run/')
        self.assertEqual(reponse.status_code, 200, reponse.content)
        self.assertEqual(reponse.data['row_count'], 1)

    def test_bornes_de_periode(self):
        self._facture(self.gros, 1000, jour=date.today() - timedelta(days=400))
        self._facture(self.petit, 500)

        definition = self._definition()
        reponse = self.client.get(f'{self.BASE}{definition.id}/run/', {
            'date_from': (date.today() - timedelta(days=30)).isoformat(),
            'date_to': date.today().isoformat(),
        })
        self.assertEqual(reponse.data['row_count'], 1)

    def test_export_tableur(self):
        self._facture(self.gros, 4200)
        definition = self._definition()
        reponse = self.client.get(f'{self.BASE}{definition.id}/export/')
        self.assertEqual(reponse.status_code, 200)
        self.assertIn('spreadsheet', reponse['Content-Type'])

    def test_liste_des_jeux_de_donnees(self):
        reponse = self.client.get(f'{self.BASE}datasets/')
        cles = {d['key'] for d in reponse.data}
        for attendu in ('billing.invoices', 'helpdesk.tickets', 'fleet.events',
                        'projects.time', 'purchasing.invoices'):
            self.assertIn(attendu, cles)

    def test_toutes_les_colonnes_declarees_sont_interrogeables(self):
        """Un chemin ORM erroné ne se voit qu'à l'exécution du rapport."""
        for dataset in registry.all_datasets():
            qs = dataset.base_queryset(self.company.id)
            chemins = [c.orm_path for c in dataset.columns]
            # values() lève si un chemin n'existe pas : c'est le contrôle.
            list(qs.values(*chemins)[:1])
