# backend/apps/portal/tests.py
"""Tests du portail client.

Le portail est la seule surface **publique et désormais inscriptible** du
produit : un jeton qui fuite donne un accès en écriture. Les tests portent donc
d'abord sur ce qui ne doit jamais sortir, et sur ce qu'un porteur de jeton ne
doit pas pouvoir atteindre chez un autre client.
"""
import secrets
from datetime import date, timedelta

from django.contrib.contenttypes.models import ContentType
from rest_framework.test import APIClient, APITestCase

from apps.comments.models import Comment
from apps.contacts.models import Contact
from apps.contracts.models import Contract
from apps.core.models import Document
from apps.core.money import get_tnd_currency
from apps.core.tests.crud_base import make_company
from apps.helpdesk import services
from apps.helpdesk.models import Ticket
from apps.scheduling.models import Appointment
from apps.sites.models import Site
from apps.users.models import User


class PortalTestCase(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.company = make_company('P')
        cls.contact = Contact.objects.create(
            company=cls.company, name='Clinique El Amen', is_customer=True,
            portal_token=secrets.token_urlsafe(36))
        cls.autre = Contact.objects.create(
            company=cls.company, name='Autre client', is_customer=True,
            portal_token=secrets.token_urlsafe(36))
        cls.site = Site.objects.create(
            company=cls.company, code='S-P', designation='Bloc A')
        cls.site.contacts.add(cls.contact)

    def setUp(self):
        self.client = APIClient()

    @property
    def base(self):
        return f'/api/v1/portal/{self.contact.portal_token}'

    def _ticket(self, contact=None, **extra):
        champs = {'company': self.company, 'contact': contact or self.contact,
                  'subject': 'Machine à l\'arrêt'}
        champs.update(extra)
        return Ticket.objects.create(**champs)


# --------------------------------------------------------------------------
# Jeton
# --------------------------------------------------------------------------
class JetonTests(PortalTestCase):

    def test_jeton_invalide_refuse(self):
        for jeton in ('', 'court', 'x' * 40):
            reponse = self.client.get(f'/api/v1/portal/{jeton or "vide"}/tickets/')
            self.assertEqual(reponse.status_code, 404)

    def test_jeton_revoque_cesse_de_fonctionner(self):
        self.assertEqual(self.client.get(f'{self.base}/tickets/').status_code, 200)
        self.contact.portal_token = None
        self.contact.save(update_fields=['portal_token', 'portal_token_bidx'])
        self.assertEqual(self.client.get(f'{self.base}/tickets/').status_code, 404)

    def test_un_jeton_n_ouvre_que_son_dossier(self):
        self._ticket(contact=self.autre, subject='Chez le voisin')
        mien = self._ticket(subject='Chez moi')

        lignes = self.client.get(f'{self.base}/tickets/').data
        self.assertEqual([t['subject'] for t in lignes], ['Chez moi'])

        # Accès direct par identifiant : même refus.
        voisin = Ticket.objects.get(subject='Chez le voisin')
        self.assertEqual(
            self.client.get(f'{self.base}/tickets/{voisin.id}/').status_code, 404)
        self.assertEqual(
            self.client.post(f'{self.base}/tickets/{voisin.id}/reply/',
                             {'body': 'bonjour'}, format='json').status_code, 404)
        self.assertEqual(mien.contact_id, self.contact.id)


# --------------------------------------------------------------------------
# Assistance depuis le portail
# --------------------------------------------------------------------------
class TicketPortailTests(PortalTestCase):

    def test_le_client_ouvre_un_ticket(self):
        reponse = self.client.post(f'{self.base}/tickets/', {
            'subject': 'Pas de passage ce matin',
            'description': "L'équipe n'est pas venue.",
        }, format='json')
        self.assertEqual(reponse.status_code, 201, reponse.content)

        ticket = Ticket.objects.get(pk=reponse.data['id'])
        self.assertEqual(ticket.contact_id, self.contact.id)
        self.assertEqual(ticket.source, 'portal')
        self.assertEqual(ticket.company_id, self.company.id)

    def test_le_client_ne_choisit_pas_la_priorite(self):
        """L'engagement de délai est celui de l'entreprise, pas une case à cocher."""
        reponse = self.client.post(f'{self.base}/tickets/', {
            'subject': 'Urgent !!', 'priority': 'urgent',
        }, format='json')
        ticket = Ticket.objects.get(pk=reponse.data['id'])
        self.assertEqual(ticket.priority, 'normal')

    def test_objet_vide_refuse(self):
        reponse = self.client.post(f'{self.base}/tickets/', {'subject': '   '},
                                   format='json')
        self.assertEqual(reponse.status_code, 400)

    def test_seuls_les_messages_publics_sortent(self):
        """Le défaut inverse enverrait un jour au client une remarque interne."""
        ticket = self._ticket()
        ct = ContentType.objects.get_for_model(Ticket)
        Comment.objects.create(
            company=self.company, content_type=ct, object_id=ticket.pk,
            target_key='helpdesk.ticket', body='Client pénible, à surveiller',
            is_internal=True)
        Comment.objects.create(
            company=self.company, content_type=ct, object_id=ticket.pk,
            target_key='helpdesk.ticket', body='Technicien envoyé demain 9 h',
            is_internal=False)

        detail = self.client.get(f'{self.base}/tickets/{ticket.id}/').data
        corps = [m['body'] for m in detail['messages']]
        self.assertEqual(corps, ['Technicien envoyé demain 9 h'])

    def test_message_supprime_ne_sort_pas(self):
        from django.utils import timezone

        ticket = self._ticket()
        Comment.objects.create(
            company=self.company,
            content_type=ContentType.objects.get_for_model(Ticket),
            object_id=ticket.pk, target_key='helpdesk.ticket',
            body='retiré', is_internal=False, deleted_at=timezone.now())
        detail = self.client.get(f'{self.base}/tickets/{ticket.id}/').data
        self.assertEqual(detail['messages'], [])

    def test_la_reponse_du_client_est_publique_et_signee(self):
        ticket = self._ticket()
        reponse = self.client.post(f'{self.base}/tickets/{ticket.id}/reply/',
                                   {'body': 'Toujours rien ce matin'}, format='json')
        self.assertEqual(reponse.status_code, 200, reponse.content)

        message = Comment.objects.get(object_id=ticket.pk)
        self.assertFalse(message.is_internal)
        self.assertEqual(message.author_contact_id, self.contact.id)
        self.assertIsNone(message.author_id)
        self.assertTrue(message.is_from_client)
        self.assertEqual(reponse.data['messages'][0]['author'], 'Clinique El Amen')

    def test_une_reponse_rouvre_un_ticket_resolu(self):
        """Un client qui écrit après coup est un client dont le problème tenait."""
        ticket = self._ticket()
        services.resolve(ticket, resolution='réglé')
        ticket.refresh_from_db()
        self.assertEqual(ticket.status, 'resolved')

        self.client.post(f'{self.base}/tickets/{ticket.id}/reply/',
                         {'body': 'Ce n\'est pas réglé'}, format='json')
        ticket.refresh_from_db()
        self.assertEqual(ticket.status, 'open')
        self.assertIsNone(ticket.resolved_at)

    def test_reponse_vide_refusee(self):
        ticket = self._ticket()
        reponse = self.client.post(f'{self.base}/tickets/{ticket.id}/reply/',
                                   {'body': '  '}, format='json')
        self.assertEqual(reponse.status_code, 400)

    def test_la_resolution_ne_sort_qu_une_fois_le_ticket_clos(self):
        ticket = self._ticket()
        ouvert = self.client.get(f'{self.base}/tickets/{ticket.id}/').data
        self.assertEqual(ouvert['resolution'], '')

        services.resolve(ticket, resolution='Vanne remplacée')
        ferme = self.client.get(f'{self.base}/tickets/{ticket.id}/').data
        self.assertEqual(ferme['resolution'], 'Vanne remplacée')


# --------------------------------------------------------------------------
# Contrats, interventions, pièces
# --------------------------------------------------------------------------
class DossierTests(PortalTestCase):

    def _contrat(self, **extra):
        champs = {
            'company': self.company, 'contact': self.contact,
            'contract_number': f'CT-{secrets.token_hex(3)}',
            'title': 'Maintenance', 'start_date': date.today() - timedelta(days=30),
            'end_date': date.today() + timedelta(days=335), 'status': 'active',
            'currency': get_tnd_currency(),
        }
        champs.update(extra)
        return Contract.objects.create(**champs)

    def test_contrats_du_client_seulement(self):
        self._contrat(title='Le mien')
        self._contrat(contact=self.autre, title='Chez le voisin')

        lignes = self.client.get(f'{self.base}/contracts/').data
        self.assertEqual([c['title'] for c in lignes], ['Le mien'])

    def test_les_brouillons_de_contrat_restent_internes(self):
        self._contrat(title='Brouillon', status='draft')
        self.assertEqual(self.client.get(f'{self.base}/contracts/').data, [])

    def test_le_montant_ne_sort_que_sur_un_contrat_actif(self):
        from decimal import Decimal

        self._contrat(title='Résilié', status='terminated',
                      total_value=Decimal('12000.000'))
        ligne = self.client.get(f'{self.base}/contracts/').data[0]
        self.assertIsNone(ligne['total_value'])

    def test_interventions_du_client(self):
        agent = User.objects.create_user(
            username='agent_portail', email='ap@example.com', password='pw')
        Appointment.objects.create(
            company=self.company, client=self.contact, site=self.site, agent=agent,
            date=date.today(), start_time='09:00', end_time='11:00')
        Appointment.objects.create(
            company=self.company, client=self.autre, site=self.site, agent=agent,
            date=date.today(), start_time='14:00', end_time='16:00')

        lignes = self.client.get(f'{self.base}/interventions/').data
        self.assertEqual(len(lignes), 1)
        self.assertEqual(lignes[0]['site'], 'Bloc A')
        self.assertTrue(lignes[0]['upcoming'])

    def test_les_pieces_confidentielles_ne_sortent_jamais(self):
        """La GED range aussi des pièces internes sur un client."""
        from django.core.files.uploadedfile import SimpleUploadedFile

        ct = ContentType.objects.get_for_model(Contact)
        Document.objects.create(
            company=self.company, content_type=ct, object_id=self.contact.pk,
            title='Contrat signé', is_confidential=False,
            file=SimpleUploadedFile('c.pdf', b'%PDF', content_type='application/pdf'))
        Document.objects.create(
            company=self.company, content_type=ct, object_id=self.contact.pk,
            title='Note de litige interne', is_confidential=True,
            file=SimpleUploadedFile('n.pdf', b'%PDF', content_type='application/pdf'))

        titres = [d['title'] for d in self.client.get(f'{self.base}/documents/').data]
        self.assertEqual(titres, ['Contrat signé'])

    def test_les_pieces_d_un_autre_client_ne_sortent_pas(self):
        from django.core.files.uploadedfile import SimpleUploadedFile

        Document.objects.create(
            company=self.company,
            content_type=ContentType.objects.get_for_model(Contact),
            object_id=self.autre.pk, title='Pièce du voisin',
            file=SimpleUploadedFile('v.pdf', b'%PDF', content_type='application/pdf'))
        self.assertEqual(self.client.get(f'{self.base}/documents/').data, [])
