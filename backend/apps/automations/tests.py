# backend/apps/automations/tests.py
"""Tests du moteur d'automatisation.

Trois familles, dans l'ordre de ce qui fait le plus mal quand ça casse :

1. **la règle ne doit pas casser le métier** — une notification en échec laisse
   la facture enregistrée ;
2. **la règle ne doit pas s'emballer** — pas de boucle, pas de répétition
   quotidienne sur le même enregistrement ;
3. **la règle ne doit pas écrire où elle ne doit pas** — un montant validé
   reste hors de portée.
"""
from datetime import date, timedelta
from decimal import Decimal
from unittest.mock import patch

from django.utils import timezone

from apps.automations import engine
from apps.automations.models import AutomationAction, AutomationRule, AutomationRun
from apps.contacts.models import Contact
from apps.contracts.models import Contract
from apps.core.money import get_tnd_currency
from apps.core.tests.crud_base import CompanyAPITestCase
from apps.purchasing.models import PurchaseOrder
from apps.notifications.models import Notification
from apps.users.models import User, UserCompanyRole


def _membre(company, username, role='manager'):
    user = User.objects.create_user(
        username=username, email=f'{username}@example.com', password='pw',
        default_company=company)
    UserCompanyRole.objects.create(
        user=user, company=company, role=role, is_active=True)
    return user


class AutomationTestCase(CompanyAPITestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.company.plan = 'enterprise'
        cls.company.save(update_fields=['plan'])
        cls.contact = Contact.objects.create(
            company=cls.company, name='Client Auto', is_customer=True)

    def setUp(self):
        super().setUp()
        self.chef = _membre(self.company, f'chef_{self._testMethodName[:20]}')

    def commit(self):
        """Exécute les rappels ``on_commit``, que ``TestCase`` retient sinon.

        Le moteur ne se déclenche qu'après validation de la transaction — c'est
        ce qui garantit qu'une alerte ne part jamais pour un enregistrement
        finalement annulé. Chaque test doit donc rejouer explicitement ce que
        ferait un vrai commit.
        """
        return self.captureOnCommitCallbacks(execute=True)

    def sauver(self, obj, **champs):
        """Modifie et enregistre un objet en déclenchant les automatisations."""
        for nom, valeur in champs.items():
            setattr(obj, nom, valeur)
        with self.commit():
            obj.save()
        return obj

    def _regle(self, *, target='purchasing.purchase_order', trigger='created',
               conditions=None, run_once=True, watched='', date_field='',
               offset=0, name='Règle'):
        return AutomationRule.objects.create(
            company=self.company, name=name, target=target, trigger=trigger,
            watched_field=watched, date_field=date_field,
            date_offset_days=offset, conditions=conditions or [],
            run_once=run_once)

    def _notifier(self, rule, message='{objet} demande attention', role='manager'):
        return AutomationAction.objects.create(
            rule=rule, order=1, action_type='notify',
            recipient_type='role', recipient_role=role, message=message)

    def _commande(self, montant=Decimal('1000.000'), **extra):
        """Bon de commande fournisseur — objet de test du moteur.

        Choisi de préférence à la facture, qui recalcule son total depuis ses
        lignes et ajoute le timbre fiscal à chaque sauvegarde : le test se
        battrait alors contre la logique de facturation au lieu d'éprouver le
        moteur. Le bon de commande enregistre ce qu'on lui donne.
        """
        champs = {
            'company': self.company, 'supplier': self.contact,
            'order_date': date.today(),
            'expected_date': date.today() + timedelta(days=30),
            'total_amount': montant,
        }
        champs.update(extra)
        with self.commit():
            return PurchaseOrder.objects.create(**champs)


# --------------------------------------------------------------------------
# Déclenchement
# --------------------------------------------------------------------------
class DeclenchementTests(AutomationTestCase):

    def test_sans_regle_rien_ne_se_passe(self):
        self._commande()
        self.assertEqual(AutomationRun.objects.count(), 0)

    def test_creation_declenche_et_notifie(self):
        regle = self._regle()
        self._notifier(regle)
        commande = self._commande()

        run = AutomationRun.objects.get(rule=regle)
        self.assertEqual(run.status, 'success')
        self.assertEqual(run.object_id, commande.pk)
        self.assertTrue(
            Notification.objects.filter(recipient=self.chef).exists())

    def test_conditions_toutes_vraies(self):
        regle = self._regle(conditions=[
            {'field': 'total_amount', 'op': 'gt', 'value': '5000'},
            {'field': 'status', 'op': 'eq', 'value': 'draft'},
        ])
        self._notifier(regle)

        self._commande(Decimal('1000.000'))
        self.assertEqual(AutomationRun.objects.count(), 0)

        self._commande(Decimal('9000.000'))
        self.assertEqual(AutomationRun.objects.count(), 1)

    def test_comparaison_de_dates(self):
        regle = self._regle(conditions=[
            {'field': 'expected_date', 'op': 'lt', 'value': date.today().isoformat()},
        ])
        self._notifier(regle)

        self._commande(expected_date=date.today() + timedelta(days=10))
        self.assertEqual(AutomationRun.objects.count(), 0)

        self._commande(expected_date=date.today() - timedelta(days=1))
        self.assertEqual(AutomationRun.objects.count(), 1)

    def test_champ_vide_ne_satisfait_pas_une_comparaison(self):
        regle = self._regle(conditions=[
            {'field': 'expected_date', 'op': 'lt', 'value': '2030-01-01'}])
        self._notifier(regle)
        self._commande(expected_date=None)
        self.assertEqual(AutomationRun.objects.count(), 0)

    def test_changement_de_champ(self):
        regle = self._regle(trigger='field_changed', watched='status',
                            conditions=[{'field': 'status', 'op': 'eq', 'value': 'received'}],
                            run_once=False)
        self._notifier(regle)

        commande = self._commande()
        self.assertEqual(AutomationRun.objects.count(), 0)

        self.sauver(commande, notes='sans rapport')
        self.assertEqual(AutomationRun.objects.count(), 0,
                         "un champ non surveillé ne doit rien déclencher")

        self.sauver(commande, status='received')
        self.assertEqual(AutomationRun.objects.count(), 1)

    def test_regle_inactive_ignoree(self):
        regle = self._regle()
        self._notifier(regle)
        regle.is_active = False
        regle.save(update_fields=['is_active'])
        self._commande()
        self.assertEqual(AutomationRun.objects.count(), 0)

    def test_regle_d_une_autre_societe_ignoree(self):
        regle = AutomationRule.objects.create(
            company=self.other_company, name='Voisine', target='purchasing.purchase_order',
            trigger='created')
        self._notifier(regle)
        self._commande()
        self.assertEqual(AutomationRun.objects.count(), 0)

    def test_une_seule_fois_par_enregistrement(self):
        regle = self._regle(trigger='updated', run_once=True)
        self._notifier(regle)

        commande = self._commande()
        for i in range(3):
            self.sauver(commande, notes=f'passage {i}')

        self.assertEqual(AutomationRun.objects.filter(rule=regle).count(), 1)

    def test_mode_repetable(self):
        regle = self._regle(trigger='updated', run_once=False)
        self._notifier(regle)

        commande = self._commande()
        self.sauver(commande, notes='a')
        self.sauver(commande, notes='b')

        self.assertEqual(AutomationRun.objects.filter(rule=regle).count(), 2)


# --------------------------------------------------------------------------
# Robustesse
# --------------------------------------------------------------------------
class RobustesseTests(AutomationTestCase):

    def test_action_en_echec_ne_casse_pas_la_sauvegarde(self):
        """Une facture doit rester enregistrée même si l'alerte part de travers."""
        regle = self._regle()
        self._notifier(regle)

        with patch('apps.notifications.services.NotificationService.create_for_users',
                   side_effect=RuntimeError('serveur de mail injoignable')):
            commande = self._commande()

        self.assertTrue(PurchaseOrder.objects.filter(pk=commande.pk).exists())
        run = AutomationRun.objects.get(rule=regle)
        self.assertEqual(run.status, 'failed')
        self.assertIn('injoignable', run.detail)

    def test_destinataire_introuvable_journalise_l_echec(self):
        regle = self._regle()
        self._notifier(regle, role='super_admin')
        self._commande()
        run = AutomationRun.objects.get(rule=regle)
        self.assertEqual(run.status, 'failed')
        self.assertIn('destinataire', run.detail)

    def test_modification_de_champ_ne_boucle_pas(self):
        """L'action écrit dans le champ que la règle surveille : cas de boucle."""
        regle = self._regle(trigger='updated', run_once=False)
        AutomationAction.objects.create(
            rule=regle, order=1, action_type='set_field',
            field_name='notes', field_value='traité automatiquement')

        commande = self._commande()
        self.sauver(commande, status='sent')

        commande.refresh_from_db()
        self.assertEqual(commande.notes, 'traité automatiquement')
        # Une boucle produirait des dizaines de lignes ; on en attend deux au
        # plus (création puis modification), jamais une cascade.
        self.assertLessEqual(AutomationRun.objects.filter(rule=regle).count(), 2)

    def test_champ_non_modifiable_refuse_a_l_execution(self):
        """Garde-fou de dernier recours, si le registre a été durci après coup."""
        regle = self._regle()
        AutomationAction.objects.create(
            rule=regle, order=1, action_type='set_field',
            field_name='total_amount', field_value='0')

        commande = self._commande(Decimal('1000.000'))
        commande.refresh_from_db()
        self.assertEqual(commande.total_amount, Decimal('1000.000'))
        self.assertEqual(AutomationRun.objects.get(rule=regle).status, 'failed')

    def test_transaction_annulee_ne_declenche_rien(self):
        """``on_commit`` : pas d'alerte pour un enregistrement jamais écrit."""
        from django.db import transaction

        regle = self._regle()
        self._notifier(regle)

        class Annulation(Exception):
            pass

        with self.captureOnCommitCallbacks(execute=True):
            try:
                with transaction.atomic():
                    PurchaseOrder.objects.create(
                        company=self.company, supplier=self.contact,
                        order_date=date.today(), total_amount=Decimal('500.000'))
                    raise Annulation
            except Annulation:
                pass

        self.assertEqual(AutomationRun.objects.count(), 0)


# --------------------------------------------------------------------------
# Déclencheur de date
# --------------------------------------------------------------------------
class DateTests(AutomationTestCase):

    _suite_contrat = 0

    def _contrat(self, fin):
        # Numéro explicite : la génération automatique se base sur les contrats
        # déjà enregistrés, et deux créations dans la même transaction de test
        # tombent sur le même numéro.
        type(self)._suite_contrat += 1
        with self.commit():
            return Contract.objects.create(
                company=self.company, contact=self.contact,
                contract_number=f'CT-TEST-{self._suite_contrat:03d}',
                title='Entretien annuel',
                start_date=date.today() - timedelta(days=300),
                end_date=fin, status='active', currency=get_tnd_currency())

    def test_rappel_avant_echeance(self):
        regle = self._regle(target='contracts.contract', trigger='date_reached',
                            date_field='end_date', offset=-30,
                            name='Contrat à échéance dans 30 jours')
        self._notifier(regle)

        self._contrat(date.today() + timedelta(days=30))
        self._contrat(date.today() + timedelta(days=60))

        joues = engine.executer_regles_de_date()
        self.assertEqual(joues, 1, "seul le contrat à J-30 doit être visé")
        self.assertEqual(AutomationRun.objects.filter(rule=regle).count(), 1)

    def test_relance_apres_echeance(self):
        regle = self._regle(target='contracts.contract', trigger='date_reached',
                            date_field='end_date', offset=15)
        self._notifier(regle)
        self._contrat(date.today() - timedelta(days=15))

        self.assertEqual(engine.executer_regles_de_date(), 1)

    def test_pas_de_repetition_quotidienne(self):
        """Le piège du déclencheur de date : la même alerte chaque matin."""
        regle = self._regle(target='contracts.contract', trigger='date_reached',
                            date_field='end_date', offset=0, run_once=True)
        self._notifier(regle)
        self._contrat(date.today())

        engine.executer_regles_de_date()
        engine.executer_regles_de_date()
        self.assertEqual(AutomationRun.objects.filter(rule=regle).count(), 1)

    def test_conditions_appliquees_aussi_aux_dates(self):
        regle = self._regle(target='contracts.contract', trigger='date_reached',
                            date_field='end_date', offset=0,
                            conditions=[{'field': 'status', 'op': 'eq', 'value': 'active'}])
        self._notifier(regle)
        self._contrat(date.today()).__class__.objects.update(status='terminated')

        self.assertEqual(engine.executer_regles_de_date(), 0)


# --------------------------------------------------------------------------
# API
# --------------------------------------------------------------------------
class AutomationAPITests(AutomationTestCase):
    BASE = '/api/v1/automations/rules/'

    def _payload(self, **extra):
        base = {
            'name': 'Alerte gros montant',
            'target': 'purchasing.purchase_order',
            'trigger': 'created',
            'conditions': [{'field': 'total_amount', 'op': 'gt', 'value': '10000'}],
            'actions': [{
                'order': 1, 'action_type': 'notify', 'recipient_type': 'role',
                'recipient_role': 'manager', 'message': '{objet} dépasse le seuil',
            }],
        }
        base.update(extra)
        return base

    def test_rule_crud_lifecycle(self):
        self.assert_crud_lifecycle(
            self.BASE, create_payload=self._payload(),
            update_payload={'name': 'Alerte très gros montant'})

    def test_regle_sans_action_refusee(self):
        response = self.client.post(self.BASE, self._payload(actions=[]), format='json')
        self.assertEqual(response.status_code, 400)

    def test_objet_inconnu_refuse(self):
        response = self.client.post(
            self.BASE, self._payload(target='inexistant.chose'), format='json')
        self.assertEqual(response.status_code, 400)

    def test_condition_sur_un_champ_inexistant_refusee(self):
        response = self.client.post(self.BASE, self._payload(
            conditions=[{'field': 'mot_de_passe', 'op': 'eq', 'value': 'x'}]),
            format='json')
        self.assertEqual(response.status_code, 400)

    def test_ecriture_dans_un_champ_protege_refusee(self):
        """Le contrôle central : aucune règle ne réécrit un montant."""
        response = self.client.post(self.BASE, self._payload(actions=[{
            'order': 1, 'action_type': 'set_field',
            'field_name': 'total_amount', 'field_value': '0',
        }]), format='json')
        self.assertEqual(response.status_code, 400)
        self.assertIn('modifi', str(response.content, 'utf-8'))

    def test_ecriture_dans_un_champ_autorise_acceptee(self):
        response = self.client.post(self.BASE, self._payload(actions=[{
            'order': 1, 'action_type': 'set_field',
            'field_name': 'notes', 'field_value': 'À relancer',
        }]), format='json')
        self.assertEqual(response.status_code, 201, response.content)

    def test_champ_surveille_doit_exister(self):
        response = self.client.post(self.BASE, self._payload(
            trigger='field_changed', watched_field='inconnu'), format='json')
        self.assertEqual(response.status_code, 400)

    def test_date_de_reference_doit_etre_une_date(self):
        response = self.client.post(self.BASE, self._payload(
            trigger='date_reached', date_field='total_amount'), format='json')
        self.assertEqual(response.status_code, 400)

    def test_objets_automatisables_exposes(self):
        response = self.client.get(f'{self.BASE}targets/')
        self.assertEqual(response.status_code, 200)
        par_cle = {t['key']: t for t in response.data}
        self.assertIn('purchasing.purchase_order', par_cle)
        champs = {f['name']: f for f in par_cle['purchasing.purchase_order']['fields']}
        self.assertFalse(champs['total_amount']['writable'])
        self.assertTrue(champs['notes']['writable'])

    def test_reserve_a_l_administration(self):
        simple = _membre(self.company, 'simple_auto', role='user')
        self.client.force_authenticate(simple)
        self.assertEqual(self.client.get(self.BASE).status_code, 403)

    def test_regle_d_une_autre_societe_invisible(self):
        etrangere = AutomationRule.objects.create(
            company=self.other_company, name='Voisine',
            target='purchasing.purchase_order', trigger='created')
        self.assert_tenant_isolated(self.BASE, etrangere.id)

    def test_journal_des_declenchements(self):
        regle = self._regle()
        self._notifier(regle)
        self._commande()

        response = self.client.get('/api/v1/automations/runs/')
        self.assertEqual(response.status_code, 200, response.content)
        lignes = self._results(response.data)
        self.assertEqual(len(lignes), 1)
        self.assertEqual(lignes[0]['status'], 'success')

    def test_run_now_reserve_aux_regles_de_date(self):
        regle = self._regle()
        self._notifier(regle)
        response = self.client.post(f'{self.BASE}{regle.id}/run_now/', {}, format='json')
        self.assertEqual(response.status_code, 400)
