# backend/apps/approvals/tests.py
"""Tests du moteur de validation.

Deux comportements sont vérifiés avant tout le reste, parce que ce sont eux qui
décident si le module est utilisable des deux côtés du marché : **sans
politique, rien ne change** (la petite structure ne voit jamais le circuit), et
**avec politique, on ne peut pas passer outre** (le grand compte peut s'y fier).
"""
from datetime import date
from decimal import Decimal

from apps.approvals import engine
from apps.approvals.models import ApprovalPolicy, ApprovalRequest, ApprovalStep
from apps.contacts.models import Contact
from apps.hr.models import Employee, LeaveType
from apps.core.tests.crud_base import CompanyAPITestCase, make_company
from apps.purchasing.models import PurchaseOrder
from apps.users.models import User, UserCompanyRole


def _policy(company, *, document_type='purchasing.purchase_order', min_amount=None,
            max_amount=None, priority=0, conditions=None, name='Circuit'):
    return ApprovalPolicy.objects.create(
        company=company, document_type=document_type, name=name,
        min_amount=min_amount, max_amount=max_amount, priority=priority,
        conditions=conditions or {})


def _step(policy, order, *, role='company_admin', user=None, self_approval=False):
    return ApprovalStep.objects.create(
        policy=policy, order=order,
        approver_type='user' if user else 'role',
        approver_role='' if user else role,
        approver_user=user,
        allow_self_approval=self_approval)


def _member(company, username, role='manager'):
    user = User.objects.create_user(
        username=username, email=f'{username}@example.com', password='pw',
        default_company=company)
    UserCompanyRole.objects.create(
        user=user, company=company, role=role, is_active=True)
    return user


class ApprovalTestCase(CompanyAPITestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        # Les circuits ouvrent au palier « professional ».
        cls.company.plan = 'enterprise'
        cls.company.save(update_fields=['plan'])
        cls.supplier = Contact.objects.create(
            company=cls.company, name='Fournisseur Alpha', is_supplier=True)

    def _order(self, amount='1000.000'):
        return PurchaseOrder.objects.create(
            company=self.company, supplier=self.supplier,
            total_amount=Decimal(amount), subtotal_ht=Decimal(amount))


# --------------------------------------------------------------------------
# Sélection de politique
# --------------------------------------------------------------------------
class PolicySelectionTests(ApprovalTestCase):

    def test_sans_politique_aucun_circuit(self):
        """Le cas de la petite structure : le moteur ne se manifeste pas."""
        self.assertIsNone(engine.submit(self._order(), user=self.user))
        self.assertEqual(ApprovalRequest.objects.count(), 0)

    def test_politique_sans_etape_ne_declenche_rien(self):
        """Une politique vide paraît active mais ne contrôle rien : on l'ignore."""
        _policy(self.company)
        self.assertIsNone(engine.submit(self._order(), user=self.user))

    def test_seuil_respecte(self):
        policy = _policy(self.company, min_amount=Decimal('5000.000'))
        _step(policy, 1)

        self.assertIsNone(engine.submit(self._order('4999.999'), user=self.user))
        self.assertIsNotNone(engine.submit(self._order('5000.000'), user=self.user))

    def test_priorite_departage_les_politiques_qui_se_recouvrent(self):
        large = _policy(self.company, name='Tout achat', priority=0)
        _step(large, 1, role='manager')
        gros = _policy(self.company, name='Gros achats',
                       min_amount=Decimal('10000.000'), priority=10)
        _step(gros, 1, role='company_admin')

        approval = engine.submit(self._order('20000.000'), user=self.user)
        self.assertEqual(approval.policy_id, gros.id)

    def test_condition_sur_un_champ(self):
        autre = Contact.objects.create(
            company=self.company, name='Fournisseur Beta', is_supplier=True)
        policy = _policy(self.company, conditions={'supplier_id': autre.id})
        _step(policy, 1)

        self.assertIsNone(engine.submit(self._order(), user=self.user))

        commande = PurchaseOrder.objects.create(
            company=self.company, supplier=autre, total_amount=Decimal('100.000'))
        self.assertIsNotNone(engine.submit(commande, user=self.user))

    def test_politique_d_une_autre_societe_ignoree(self):
        etrangere = make_company('C')
        policy = _policy(etrangere)
        _step(policy, 1)
        self.assertIsNone(engine.submit(self._order(), user=self.user))

    def test_document_sans_montant_echappe_aux_seuils(self):
        """Un congé n'a pas de montant : une tranche basse ne doit pas l'attraper."""
        policy = _policy(self.company, document_type='hr.leave_request',
                         min_amount=Decimal('0.000'))
        self.assertFalse(policy.matches(object(), None))


# --------------------------------------------------------------------------
# Déroulement du circuit
# --------------------------------------------------------------------------
class CircuitTests(ApprovalTestCase):

    def setUp(self):
        super().setUp()
        self.policy = _policy(self.company)
        self.visa1 = _step(self.policy, 1, role='manager')
        self.visa2 = _step(self.policy, 2, role='company_admin')
        self.chef = _member(self.company, 'chef', role='manager')
        self.demandeur = _member(self.company, 'demandeur', role='user')

    def test_deux_visas_avant_effet(self):
        commande = self._order('9000.000')
        approval = engine.submit(commande, user=self.demandeur)

        engine.decide(approval, self.chef, 'approved')
        approval.refresh_from_db()
        commande.refresh_from_db()
        self.assertEqual(approval.state, 'pending')
        self.assertEqual(approval.current_order, 2)
        self.assertEqual(commande.status, 'draft', "l'effet ne doit pas être joué au rang 1")

        engine.decide(approval, self.user, 'approved')
        approval.refresh_from_db()
        commande.refresh_from_db()
        self.assertEqual(approval.state, 'approved')
        self.assertEqual(commande.status, 'sent')
        self.assertEqual(approval.decisions.count(), 2)

    def test_refus_ferme_le_circuit_immediatement(self):
        commande = self._order('9000.000')
        approval = engine.submit(commande, user=self.demandeur)

        engine.decide(approval, self.chef, 'rejected', comment='Budget dépassé')
        approval.refresh_from_db()
        commande.refresh_from_db()
        self.assertEqual(approval.state, 'rejected')
        self.assertEqual(commande.status, 'draft')
        self.assertEqual(approval.decisions.first().comment, 'Budget dépassé')

    def test_approbateur_non_habilite_refuse(self):
        approval = engine.submit(self._order(), user=self.demandeur)
        with self.assertRaises(engine.ApprovalError):
            engine.decide(approval, self.demandeur, 'approved')

    def test_auto_validation_interdite_par_defaut(self):
        """Le demandeur est écarté même s'il détient le rôle approbateur."""
        approval = engine.submit(self._order(), user=self.chef)
        self.assertNotIn(self.chef.id, engine.eligible_approver_ids(approval))
        with self.assertRaises(engine.ApprovalError):
            engine.decide(approval, self.chef, 'approved')

    def test_auto_validation_autorisee_explicitement(self):
        self.visa1.allow_self_approval = True
        self.visa1.save(update_fields=['allow_self_approval'])
        approval = engine.submit(self._order(), user=self.chef)
        self.assertIn(self.chef.id, engine.eligible_approver_ids(approval))

    def test_decision_unique(self):
        approval = engine.submit(self._order(), user=self.demandeur)
        engine.decide(approval, self.chef, 'rejected')
        with self.assertRaises(engine.ApprovalError):
            engine.decide(approval, self.chef, 'approved')

    def test_une_seule_demande_ouverte_par_document(self):
        commande = self._order()
        premiere = engine.submit(commande, user=self.demandeur)
        seconde = engine.submit(commande, user=self.demandeur)
        self.assertEqual(premiere.id, seconde.id)
        self.assertEqual(ApprovalRequest.objects.filter(state='pending').count(), 1)

    def test_annulation_ne_joue_aucun_effet(self):
        commande = self._order()
        approval = engine.submit(commande, user=self.demandeur)
        engine.cancel(approval, self.user)
        approval.refresh_from_db()
        commande.refresh_from_db()
        self.assertEqual(approval.state, 'cancelled')
        self.assertEqual(commande.status, 'draft')
        # Le document redevient soumissible : c'est bien un nouveau circuit,
        # pas la demande annulée qu'on ressusciterait.
        nouvelle = engine.submit(commande, user=self.demandeur)
        self.assertIsNotNone(nouvelle)
        self.assertNotEqual(nouvelle.id, approval.id)

    def test_file_personnelle(self):
        engine.submit(self._order(), user=self.demandeur)
        a_trancher = engine.pending_for(self.chef, self.company.id)
        self.assertEqual(len(a_trancher), 1)
        self.assertEqual(engine.pending_for(self.demandeur, self.company.id), [])


# --------------------------------------------------------------------------
# API
# --------------------------------------------------------------------------
class ApprovalAPITests(ApprovalTestCase):
    POLICIES = '/api/v1/approvals/policies/'
    REQUESTS = '/api/v1/approvals/requests/'

    def test_policy_crud_lifecycle(self):
        self.assert_crud_lifecycle(
            self.POLICIES,
            create_payload={
                'document_type': 'purchasing.purchase_order',
                'name': 'Achats > 10 000 DT',
                'min_amount': '10000.000',
                'steps': [
                    {'order': 1, 'name': 'Chef de service', 'approver_type': 'role',
                     'approver_role': 'manager'},
                    {'order': 2, 'name': 'Direction', 'approver_type': 'role',
                     'approver_role': 'company_admin'},
                ],
            },
            update_payload={'name': 'Achats > 15 000 DT'})

    def test_policy_sans_etape_refusee(self):
        response = self.client.post(self.POLICIES, {
            'document_type': 'purchasing.purchase_order',
            'name': 'Vide', 'steps': [],
        }, format='json')
        self.assertEqual(response.status_code, 400)

    def test_type_de_document_inconnu_refuse(self):
        response = self.client.post(self.POLICIES, {
            'document_type': 'inexistant.chose', 'name': 'X',
            'steps': [{'order': 1, 'approver_type': 'role', 'approver_role': 'manager'}],
        }, format='json')
        self.assertEqual(response.status_code, 400)

    def test_plafond_sous_le_plancher_refuse(self):
        response = self.client.post(self.POLICIES, {
            'document_type': 'purchasing.purchase_order', 'name': 'Incohérente',
            'min_amount': '5000.000', 'max_amount': '1000.000',
            'steps': [{'order': 1, 'approver_type': 'role', 'approver_role': 'manager'}],
        }, format='json')
        self.assertEqual(response.status_code, 400)

    def test_types_de_documents_exposes(self):
        response = self.client.get(f'{self.POLICIES}document_types/')
        self.assertEqual(response.status_code, 200)
        cles = {d['key'] for d in response.data}
        self.assertIn('purchasing.purchase_order', cles)
        self.assertIn('hr.leave_request', cles)

    def test_politique_d_une_autre_societe_invisible(self):
        etrangere = _policy(self.other_company, name='Etrangère')
        _step(etrangere, 1)
        self.assert_tenant_isolated(self.POLICIES, etrangere.id)

    def test_configuration_reservee_a_l_administration(self):
        simple = _member(self.company, 'simple_user', role='user')
        self.client.force_authenticate(simple)
        response = self.client.get(self.POLICIES)
        self.assertEqual(response.status_code, 403)

    def test_demande_invisible_pour_un_tiers(self):
        """Un salarié sans rôle dans le circuit ne voit pas les achats des autres."""
        policy = _policy(self.company)
        _step(policy, 1, role='company_admin')
        demandeur = _member(self.company, 'acheteur', role='user')
        approval = engine.submit(self._order('8000.000'), user=demandeur)

        tiers = _member(self.company, 'tiers', role='user')
        self.client.force_authenticate(tiers)
        response = self.client.get(f'{self.REQUESTS}{approval.id}/')
        self.assertEqual(response.status_code, 404)

    def test_decision_par_l_api(self):
        policy = _policy(self.company)
        _step(policy, 1, role='company_admin')
        demandeur = _member(self.company, 'acheteur2', role='user')
        commande = self._order('8000.000')
        approval = engine.submit(commande, user=demandeur)

        response = self.client.post(f'{self.REQUESTS}{approval.id}/approve/',
                                    {'comment': 'Vu'}, format='json')
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.data['state'], 'approved')
        commande.refresh_from_db()
        self.assertEqual(commande.status, 'sent')

    def test_decision_refusee_a_un_non_approbateur(self):
        policy = _policy(self.company)
        _step(policy, 1, role='manager')
        approval = engine.submit(self._order(), user=self.user)

        autre = _member(self.company, 'pas_chef', role='user')
        self.client.force_authenticate(autre)
        response = self.client.post(f'{self.REQUESTS}{approval.id}/approve/', {}, format='json')
        # Invisible pour lui : la file ne montre que ce qui le concerne.
        self.assertEqual(response.status_code, 404)

    def test_annulation_reservee_au_demandeur_et_a_l_administration(self):
        policy = _policy(self.company)
        _step(policy, 1, role='manager')
        chef = _member(self.company, 'chef_api', role='manager')
        approval = engine.submit(self._order(), user=self.user)

        self.client.force_authenticate(chef)
        response = self.client.post(f'{self.REQUESTS}{approval.id}/cancel/', {}, format='json')
        self.assertEqual(response.status_code, 403)

    def test_file_pending_de_l_utilisateur(self):
        policy = _policy(self.company)
        _step(policy, 1, role='company_admin')
        demandeur = _member(self.company, 'acheteur3', role='user')
        engine.submit(self._order('8000.000'), user=demandeur)

        response = self.client.get(f'{self.REQUESTS}pending/')
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(len(response.data), 1)
        self.assertTrue(response.data[0]['can_decide'])


# --------------------------------------------------------------------------
# Intégration métier
# --------------------------------------------------------------------------
class PurchaseOrderGateTests(ApprovalTestCase):
    def _url(self, order):
        return f'/api/v1/purchasing/orders/{order.id}/mark_sent/'

    def test_envoi_immediat_sans_politique(self):
        commande = self._order()
        response = self.client.post(self._url(commande), {}, format='json')
        self.assertEqual(response.status_code, 200, response.content)
        commande.refresh_from_db()
        self.assertEqual(commande.status, 'sent')

    def test_envoi_bloque_par_le_circuit(self):
        policy = _policy(self.company, min_amount=Decimal('5000.000'))
        _step(policy, 1, role='manager')
        _member(self.company, 'chef_achats', role='manager')

        commande = self._order('9000.000')
        response = self.client.post(self._url(commande), {}, format='json')
        self.assertEqual(response.status_code, 202, response.content)
        commande.refresh_from_db()
        self.assertEqual(commande.status, 'draft')
        self.assertIn('approval', response.data)

    def test_annuler_la_commande_ferme_le_circuit(self):
        policy = _policy(self.company)
        _step(policy, 1, role='manager')
        _member(self.company, 'chef_achats2', role='manager')
        commande = self._order()
        approval = engine.submit(commande, user=self.user)

        response = self.client.post(
            f'/api/v1/purchasing/orders/{commande.id}/cancel/', {}, format='json')
        self.assertEqual(response.status_code, 200, response.content)
        approval.refresh_from_db()
        self.assertEqual(approval.state, 'cancelled')


# --------------------------------------------------------------------------
# Mode hiérarchique
# --------------------------------------------------------------------------
class HierarchieTests(ApprovalTestCase):
    """Le circuit « le responsable du demandeur » et ses cas de repli.

    L'organigramme est facultatif : ces tests vérifient surtout ce qui se passe
    quand il manque, parce que c'est le cas fréquent et celui où un circuit mal
    conçu bloque une demande sans le dire.
    """

    def setUp(self):
        super().setUp()
        self.salarie = _member(self.company, 'salarie', role='user')
        self.chef = _member(self.company, 'chef_hier', role='manager')
        self.grand_chef = _member(self.company, 'grand_chef', role='company_admin')

        self.fiche_grand_chef = Employee.objects.create(
            company=self.company, matricule='E900', first_name='Grand',
            last_name='Chef', hire_date=date(2020, 1, 1), user=self.grand_chef)
        self.fiche_chef = Employee.objects.create(
            company=self.company, matricule='E901', first_name='Chef',
            last_name='Direct', hire_date=date(2021, 1, 1), user=self.chef,
            manager=self.fiche_grand_chef)
        self.fiche_salarie = Employee.objects.create(
            company=self.company, matricule='E902', first_name='Sala',
            last_name='Rié', hire_date=date(2022, 1, 1), user=self.salarie,
            manager=self.fiche_chef)

    def _circuit(self, *, level=1, fallback=''):
        policy = _policy(self.company)
        ApprovalStep.objects.create(
            policy=policy, order=1, approver_type='manager',
            manager_level=level, fallback_role=fallback)
        return policy

    def test_le_responsable_direct_valide(self):
        self._circuit()
        commande = self._order()
        approval = engine.submit(commande, user=self.salarie)

        self.assertEqual(engine.eligible_approver_ids(approval), {self.chef.id})
        engine.decide(approval, self.chef, 'approved')
        commande.refresh_from_db()
        self.assertEqual(commande.status, 'sent')

    def test_niveau_deux_remonte_au_dessus(self):
        self._circuit(level=2)
        approval = engine.submit(self._order(), user=self.salarie)
        self.assertEqual(engine.eligible_approver_ids(approval), {self.grand_chef.id})

    def test_niveau_inatteignable_ne_designe_personne(self):
        """Le chef n'a pas de N+2 : on ne remonte pas au plus proche par défaut."""
        self._circuit(level=3)
        approval = engine.submit(self._order(), user=self.salarie)
        self.assertEqual(engine.eligible_approver_ids(approval), set())

    def test_employe_non_rattache_bascule_sur_le_secours(self):
        self.fiche_salarie.manager = None
        self.fiche_salarie.save(update_fields=['manager'])
        self._circuit(fallback='company_admin')

        approval = engine.submit(self._order(), user=self.salarie)
        self.assertIn(self.grand_chef.id, engine.eligible_approver_ids(approval))
        self.assertFalse(engine.is_stalled(approval))

    def test_demandeur_sans_fiche_employe_bascule_sur_le_secours(self):
        externe = _member(self.company, 'sans_fiche', role='user')
        self._circuit(fallback='manager')
        approval = engine.submit(self._order(), user=externe)
        self.assertEqual(engine.eligible_approver_ids(approval), {self.chef.id})

    def test_responsable_sans_compte_applicatif_bascule_sur_le_secours(self):
        self.fiche_chef.user = None
        self.fiche_chef.save(update_fields=['user'])
        self._circuit(fallback='company_admin')
        approval = engine.submit(self._order(), user=self.salarie)
        self.assertIn(self.grand_chef.id, engine.eligible_approver_ids(approval))

    def test_impasse_signalee_quand_aucun_secours(self):
        self.fiche_salarie.manager = None
        self.fiche_salarie.save(update_fields=['manager'])
        self._circuit()

        approval = engine.submit(self._order(), user=self.salarie)
        self.assertEqual(engine.eligible_approver_ids(approval), set())
        self.assertTrue(engine.is_stalled(approval),
                        "une demande sans approbateur possible doit se voir")

    def test_responsable_ne_valide_pas_sa_propre_demande(self):
        """Le chef soumet : son propre rattachement ne doit pas le désigner."""
        self._circuit()
        approval = engine.submit(self._order(), user=self.chef)
        self.assertEqual(engine.eligible_approver_ids(approval), {self.grand_chef.id})

    def test_conge_valide_par_le_responsable(self):
        """Bout en bout sur un document sans montant : le solde doit bouger."""
        from apps.hr.leave import seed_leave_types
        from apps.hr.models import LeaveRequest

        seed_leave_types(self.company)
        type_cp = LeaveType.objects.get(company=self.company, code='CP')
        policy = _policy(self.company, document_type='hr.leave_request')
        ApprovalStep.objects.create(
            policy=policy, order=1, approver_type='manager')

        demande = LeaveRequest.objects.create(
            company=self.company, employee=self.fiche_salarie, leave_type=type_cp,
            start_date=date(2026, 9, 7), end_date=date(2026, 9, 8),
            days_count=Decimal('2'), requested_by=self.salarie)
        approval = engine.submit(demande, user=self.salarie)
        self.assertIsNotNone(approval)

        engine.decide(approval, self.chef, 'approved')
        demande.refresh_from_db()
        self.assertEqual(demande.status, 'approved')
        self.assertEqual(demande.decided_by_id, self.chef.id)
