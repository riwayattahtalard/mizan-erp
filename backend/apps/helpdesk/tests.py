# backend/apps/helpdesk/tests.py
"""Tests de l'assistance.

Le module a une raison d'être chiffrée : rendre visible le coût du support d'un
client. Les tests les plus importants portent donc sur les délais — qui ne
doivent jamais pouvoir être flattés — et sur le rattachement au contrat.
"""
from datetime import date, timedelta
from decimal import Decimal

from django.utils import timezone

from apps.contacts.models import Contact
from apps.contracts.models import Contract
from apps.core.money import get_tnd_currency
from apps.core.tests.crud_base import CompanyAPITestCase
from apps.helpdesk import services
from apps.helpdesk.models import SlaPolicy, Ticket
from apps.sites.models import Site
from apps.users.models import User, UserCompanyRole


class HelpdeskTestCase(CompanyAPITestCase):
    TICKETS = '/api/v1/helpdesk/tickets/'
    SLA = '/api/v1/helpdesk/sla/'

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.client_final = Contact.objects.create(
            company=cls.company, name='Clinique El Amen', is_customer=True)
        cls.site = Site.objects.create(
            company=cls.company, code='S-AMEN', designation='Bloc A')
        cls.site.contacts.add(cls.client_final)
        cls.contrat = Contract.objects.create(
            company=cls.company, contact=cls.client_final,
            contract_number='CT-AMEN-01', title='Maintenance annuelle',
            start_date=date.today() - timedelta(days=200),
            end_date=date.today() + timedelta(days=165),
            status='active', currency=get_tnd_currency())

    def _ticket(self, **extra):
        champs = {
            'company': self.company, 'contact': self.client_final,
            'subject': 'Machine à l\'arrêt', 'priority': 'normal',
        }
        champs.update(extra)
        return Ticket.objects.create(**champs)


# --------------------------------------------------------------------------
# Délais
# --------------------------------------------------------------------------
class DelaiTests(HelpdeskTestCase):

    def test_les_echeances_sont_calculees_a_la_creation(self):
        """Un engagement saisi à la main n'est pas un engagement."""
        ticket = self._ticket(priority='urgent')
        ticket.refresh_from_db()

        self.assertIsNotNone(ticket.response_due_at)
        ecart = (ticket.response_due_at - ticket.created_at).total_seconds() / 3600
        self.assertAlmostEqual(ecart, 2, places=1)

    def test_la_politique_de_la_societe_prime_sur_le_defaut(self):
        SlaPolicy.objects.create(
            company=self.company, priority='normal',
            first_response_hours=1, resolution_hours=4)
        ticket = self._ticket()
        ticket.refresh_from_db()
        ecart = (ticket.resolution_due_at - ticket.created_at).total_seconds() / 3600
        self.assertAlmostEqual(ecart, 4, places=1)

    def test_requalifier_recalcule_les_echeances(self):
        """Sans recalcul, passer un ticket en urgent ne change que sa couleur."""
        ticket = self._ticket(priority='low')
        ticket.refresh_from_db()
        avant = ticket.resolution_due_at

        services.change_priority(ticket, 'urgent')
        ticket.refresh_from_db()
        self.assertLess(ticket.resolution_due_at, avant)

    def test_depassement_de_resolution(self):
        ticket = self._ticket()
        Ticket.objects.filter(pk=ticket.pk).update(
            resolution_due_at=timezone.now() - timedelta(hours=1))
        ticket.refresh_from_db()
        self.assertTrue(ticket.resolution_breached)
        self.assertTrue(ticket.is_breached)

    def test_le_depassement_reste_fige_apres_resolution(self):
        """Sinon les statistiques de respect se réécrivent à chaque consultation."""
        ticket = self._ticket()
        Ticket.objects.filter(pk=ticket.pk).update(
            resolution_due_at=timezone.now() - timedelta(hours=2))
        ticket.refresh_from_db()

        services.resolve(ticket, resolution='remplacé')
        ticket.refresh_from_db()
        self.assertTrue(ticket.resolution_breached)

    def test_resoudre_vaut_premiere_reponse(self):
        """Un ticket traité d'un coup ne doit pas compter comme jamais répondu."""
        ticket = self._ticket()
        services.resolve(ticket, resolution='réglé au téléphone')
        ticket.refresh_from_db()
        self.assertIsNotNone(ticket.first_response_at)
        self.assertFalse(ticket.response_breached)

    def test_la_premiere_reponse_ne_se_reecrit_pas(self):
        ticket = self._ticket()
        services.mark_responded(ticket)
        ticket.refresh_from_db()
        premiere = ticket.first_response_at

        services.mark_responded(ticket)
        ticket.refresh_from_db()
        self.assertEqual(ticket.first_response_at, premiere)

    def test_rouvrir_ne_remet_pas_le_compteur_a_zero(self):
        """Remettre à zéro à chaque réouverture rendrait n'importe quel délai tenable."""
        ticket = self._ticket()
        ticket.refresh_from_db()
        echeance = ticket.resolution_due_at

        services.resolve(ticket)
        services.reopen(ticket)
        ticket.refresh_from_db()
        self.assertEqual(ticket.resolution_due_at, echeance)
        self.assertIsNone(ticket.resolved_at)


# --------------------------------------------------------------------------
# Cycle de vie
# --------------------------------------------------------------------------
class CycleTests(HelpdeskTestCase):

    def test_numerotation_continue(self):
        a = self._ticket()
        b = self._ticket()
        self.assertTrue(a.number.startswith('TK'))
        self.assertNotEqual(a.number, b.number)

    def test_ticket_crud_lifecycle(self):
        self.assert_crud_lifecycle(
            self.TICKETS,
            create_payload={
                'contact': self.client_final.id,
                'subject': 'Fuite au sous-sol',
                'priority': 'high',
                'source': 'phone',
            },
            update_payload={'category': 'Plomberie'})

    def test_transitions_par_l_api(self):
        ticket = self._ticket()

        reponse = self.client.post(f'{self.TICKETS}{ticket.id}/respond/', {}, format='json')
        self.assertEqual(reponse.status_code, 200, reponse.content)
        self.assertEqual(reponse.data['status'], 'open')

        reponse = self.client.post(
            f'{self.TICKETS}{ticket.id}/resolve/',
            {'resolution': 'Vanne remplacée'}, format='json')
        self.assertEqual(reponse.data['status'], 'resolved')
        self.assertEqual(reponse.data['resolution'], 'Vanne remplacée')

        reponse = self.client.post(f'{self.TICKETS}{ticket.id}/close/', {}, format='json')
        self.assertEqual(reponse.data['status'], 'closed')

        reponse = self.client.post(f'{self.TICKETS}{ticket.id}/reopen/', {}, format='json')
        self.assertEqual(reponse.data['status'], 'open')

    def test_les_horodatages_ne_se_transmettent_pas(self):
        """Un horodatage envoyé par le client de l'API est un horodatage qui ment."""
        reponse = self.client.post(self.TICKETS, {
            'contact': self.client_final.id, 'subject': 'Test',
            'resolved_at': '2020-01-01T00:00:00Z',
        }, format='json')
        self.assertEqual(reponse.status_code, 201, reponse.content)
        self.assertIsNone(reponse.data['resolved_at'])

    def test_site_d_un_autre_client_refuse(self):
        autre = Contact.objects.create(
            company=self.company, name='Autre client', is_customer=True)
        reponse = self.client.post(self.TICKETS, {
            'contact': autre.id, 'site': self.site.id, 'subject': 'Incohérent',
        }, format='json')
        self.assertEqual(reponse.status_code, 400)

    def test_ticket_d_une_autre_societe_invisible(self):
        etranger = Ticket.objects.create(
            company=self.other_company,
            contact=Contact.objects.create(company=self.other_company, name='Voisin'),
            subject='Secret')
        self.assert_tenant_isolated(self.TICKETS, etranger.id)


# --------------------------------------------------------------------------
# Intervention
# --------------------------------------------------------------------------
class InterventionTests(HelpdeskTestCase):

    def test_depecher_cree_l_intervention_et_la_rattache(self):
        """Le lien qui manquait : un déplacement rattaché à l'appel qui l'a provoqué."""
        ticket = self._ticket(site=self.site)
        reponse = self.client.post(f'{self.TICKETS}{ticket.id}/dispatch_visit/', {
            'date': (date.today() + timedelta(days=1)).isoformat(),
            'start_time': '09:00', 'end_time': '11:00', 'agent': self.user.id,
        }, format='json')
        self.assertEqual(reponse.status_code, 200, reponse.content)
        self.assertIsNotNone(reponse.data['appointment_id'])

        ticket.refresh_from_db()
        self.assertIsNotNone(ticket.appointment_id)
        self.assertEqual(ticket.status, 'open')

    def test_pas_d_intervention_sans_site(self):
        ticket = self._ticket()
        reponse = self.client.post(f'{self.TICKETS}{ticket.id}/dispatch_visit/', {
            'date': date.today().isoformat(),
            'start_time': '09:00', 'end_time': '11:00', 'agent': self.user.id,
        }, format='json')
        self.assertEqual(reponse.status_code, 400)
        self.assertIn('site', reponse.data['error'].lower())

    def test_pas_d_intervention_sans_intervenant(self):
        ticket = self._ticket(site=self.site)
        reponse = self.client.post(f'{self.TICKETS}{ticket.id}/dispatch_visit/', {
            'date': date.today().isoformat(),
            'start_time': '09:00', 'end_time': '11:00',
        }, format='json')
        self.assertEqual(reponse.status_code, 400)
        self.assertIn('intervenant', reponse.data['error'].lower())

    def test_une_seule_intervention_par_ticket(self):
        ticket = self._ticket(site=self.site)
        charge = {'date': (date.today() + timedelta(days=1)).isoformat(),
                  'start_time': '09:00', 'end_time': '11:00', 'agent': self.user.id}
        self.client.post(f'{self.TICKETS}{ticket.id}/dispatch_visit/', charge, format='json')
        seconde = self.client.post(
            f'{self.TICKETS}{ticket.id}/dispatch_visit/', charge, format='json')
        self.assertEqual(seconde.status_code, 400)


# --------------------------------------------------------------------------
# Pilotage
# --------------------------------------------------------------------------
class PilotageTests(HelpdeskTestCase):

    def test_vues_de_travail(self):
        agent = User.objects.create_user(
            username='agent_sav', email='sav@example.com', password='pw',
            default_company=self.company)
        UserCompanyRole.objects.create(
            user=agent, company=self.company, role='user', is_active=True)

        self._ticket(subject='Non affecté')
        self._ticket(subject='Le mien', assigned_to=self.user)
        clos = self._ticket(subject='Clos')
        services.close(clos)

        ouverts = self._results(self.client.get(self.TICKETS, {'view': 'open'}).data)
        self.assertEqual(len(ouverts), 2)

        miens = self._results(self.client.get(self.TICKETS, {'view': 'mine'}).data)
        self.assertEqual([t['subject'] for t in miens], ['Le mien'])

        libres = self._results(self.client.get(self.TICKETS, {'view': 'unassigned'}).data)
        self.assertEqual([t['subject'] for t in libres], ['Non affecté'])

    def test_vue_hors_delai(self):
        a_lheure = self._ticket(subject="Dans les temps")
        en_retard = self._ticket(subject='En retard')
        Ticket.objects.filter(pk=en_retard.pk).update(
            resolution_due_at=timezone.now() - timedelta(hours=3),
            response_due_at=timezone.now() - timedelta(hours=3))

        lignes = self._results(self.client.get(self.TICKETS, {'view': 'breached'}).data)
        self.assertEqual([t['subject'] for t in lignes], ['En retard'])

    def test_compteurs(self):
        self._ticket()
        self._ticket(assigned_to=self.user)
        resolu = self._ticket()
        services.resolve(resolu)

        reponse = self.client.get(f'{self.TICKETS}stats/')
        self.assertEqual(reponse.status_code, 200, reponse.content)
        self.assertEqual(reponse.data['open'], 2)
        self.assertEqual(reponse.data['unassigned'], 1)
        self.assertEqual(reponse.data['resolved_total'], 1)
        self.assertIsNotNone(reponse.data['avg_resolution_hours'])

    def test_charge_de_support_par_contrat(self):
        """Le chiffre qui manquait à la renégociation annuelle."""
        self._ticket(contract=self.contrat)
        self._ticket(contract=self.contrat, is_billable=True)
        self._ticket()   # hors contrat

        lignes = self.client.get(f'{self.TICKETS}by_contract/').data
        self.assertEqual(len(lignes), 1)
        self.assertEqual(lignes[0]['total'], 2)
        self.assertEqual(lignes[0]['billable'], 1)
        self.assertEqual(lignes[0]['contract__contract_number'], 'CT-AMEN-01')

    def test_delais_de_reference_crees_au_premier_affichage(self):
        """Un tableau vide laisserait croire qu'aucun délai ne s'applique."""
        self.assertEqual(SlaPolicy.objects.filter(company=self.company).count(), 0)
        reponse = self.client.get(self.SLA)
        self.assertEqual(reponse.status_code, 200, reponse.content)
        self.assertEqual(len(reponse.data), 4)


# --------------------------------------------------------------------------
# Intégration aux briques transverses
# --------------------------------------------------------------------------
class IntegrationTests(HelpdeskTestCase):

    def test_le_ticket_est_commentable(self):
        ticket = self._ticket()
        reponse = self.client.post(
            f'/api/v1/comments/helpdesk.ticket/{ticket.id}/',
            {'body': 'Client rappelé, pièce commandée'}, format='json')
        self.assertEqual(reponse.status_code, 201, reponse.content)

    def test_le_ticket_est_extensible(self):
        from apps.customfields.models import CustomFieldDefinition

        CustomFieldDefinition.objects.create(
            company=self.company, target='helpdesk.ticket', key='num_serie',
            label='N° de série', field_type='text')

        reponse = self.client.post(self.TICKETS, {
            'contact': self.client_final.id, 'subject': 'Panne',
            'custom_data': {'num_serie': 'SN-4471'},
        }, format='json')
        self.assertEqual(reponse.status_code, 201, reponse.content)
        self.assertEqual(reponse.data['custom_data']['num_serie'], 'SN-4471')

    def test_le_ticket_est_automatisable(self):
        from apps.automations import registry

        cible = registry.get('helpdesk.ticket')
        self.assertIsNotNone(cible)
        # La priorité doit être modifiable : c'est le levier d'escalade.
        self.assertTrue(cible.field('priority').writable)
        # Le statut ne l'est pas : il se change par les transitions, qui posent
        # les horodatages de délai.
        self.assertFalse(cible.field('status').writable)
