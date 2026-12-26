# backend/apps/scheduling/tests_client_planning.py
"""Export Excel du planning d'équipe + envoi du planning aux clients par email."""
import io
from datetime import date, time

import openpyxl
from django.core import mail

from apps.contacts.models import Contact
from apps.core.tests.crud_base import CompanyAPITestCase
from apps.scheduling.client_planning import (
    DEFAULT_SUBJECT, get_planning_mail_settings, render_template, send_due_plannings,
)
from apps.scheduling.models import Appointment, PlanningMailLog
from apps.users.models import User, UserCompanyRole


class ClientPlanningTests(CompanyAPITestCase):
    URL = '/api/v1/scheduling/client-planning-mail/'

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.company.email = 'contact@societe-a.tn'   # adresse d'expéditeur
        cls.company.save()
        cls.alpha = Contact.objects.create(company=cls.company, name='Alpha', email='alpha@client.tn')
        cls.beta = Contact.objects.create(company=cls.company, name='Beta', email='beta@client.tn')
        cls.no_mail = Contact.objects.create(company=cls.company, name='Sans mail')
        for client, day in ((cls.alpha, 5), (cls.alpha, 19), (cls.beta, 12), (cls.no_mail, 8)):
            Appointment.objects.create(
                company=cls.company, agent=cls.user, client=client,
                date=date(2030, 3, day), start_time=time(9, 0), end_time=time(11, 0),
            )
        # Annulé : ne doit apparaître nulle part.
        Appointment.objects.create(
            company=cls.company, agent=cls.user, client=cls.beta,
            date=date(2030, 3, 20), start_time=time(14, 0), status='cancelled',
        )

    # ---- Export équipe ---------------------------------------------------

    def test_team_planning_excel(self):
        r = self.client.get('/api/v1/scheduling/team-month-planning/',
                            {'agent': self.user.id, 'month': '2030-03', 'output': 'xlsx'})
        self.assertEqual(r.status_code, 200, r.content[:300])
        self.assertIn('spreadsheetml', r['Content-Type'])
        wb = openpyxl.load_workbook(io.BytesIO(r.content))
        self.assertEqual(wb.sheetnames, ['Passages', 'Calendrier'])
        clients = [row[4] for row in wb['Passages'].iter_rows(min_row=5, values_only=True)]
        self.assertEqual(clients, ['Alpha', 'Sans mail', 'Beta', 'Alpha'])  # annulé exclu

    def test_team_planning_pdf_still_works(self):
        r = self.client.get('/api/v1/scheduling/team-month-planning/',
                            {'agent': self.user.id, 'month': '2030-03'})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r['Content-Type'], 'application/pdf')

    # ---- Réglages --------------------------------------------------------

    def test_defaults_auto_send_disabled(self):
        r = self.client.get(self.URL, {'month': '2030-03'})
        self.assertEqual(r.status_code, 200)
        self.assertFalse(r.data['settings']['enabled'])
        self.assertEqual(r.data['settings']['day'], 29)
        self.assertIsNone(r.data['next_auto_run'])
        by_name = {c['name']: c for c in r.data['clients']}
        self.assertEqual(set(by_name), {'Alpha', 'Beta', 'Sans mail'})
        self.assertEqual(by_name['Alpha']['passages'], 2)
        self.assertEqual(by_name['Beta']['passages'], 1)
        self.assertEqual(by_name['Sans mail']['email'], '')

    def test_save_settings(self):
        r = self.client.put(self.URL, {'enabled': True, 'day': 45, 'subject': 'Planning {mois}',
                                       'body': ''}, format='json')
        self.assertEqual(r.status_code, 200)
        self.company.refresh_from_db()
        s = get_planning_mail_settings(self.company)
        self.assertTrue(s['enabled'])
        self.assertEqual(s['day'], 31)               # borné
        self.assertEqual(s['subject'], 'Planning {mois}')
        self.assertIn('{planning}', s['body'])       # vide → texte par défaut

    def test_agent_role_refused(self):
        agent = User.objects.create_user(username='agent_x', password='pw', default_company=self.company)
        UserCompanyRole.objects.create(user=agent, company=self.company, role='agent', is_active=True)
        self.client.force_authenticate(agent)
        self.assertEqual(self.client.get(self.URL).status_code, 403)
        self.assertEqual(self.client.post(self.URL + 'send/', {'month': '2030-03'}, format='json').status_code, 403)

    # ---- Envoi manuel ----------------------------------------------------

    def test_send_custom_subject_and_body(self):
        r = self.client.post(self.URL + 'send/', {
            'month': '2030-03',
            'subject': 'Planning {mois} — {client}',
            'body': 'Bonjour {client}, {nb_passages} passage(s) :\n{planning}\nMàj {date_maj} {accolade}',
        }, format='json')
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual((r.data['sent'], r.data['failed'], r.data['no_email']), (2, 0, 1))
        msgs = {m.to[0]: m for m in mail.outbox}
        alpha = msgs['alpha@client.tn']
        self.assertEqual(alpha.subject, 'Planning Mars 2030 — Alpha')
        self.assertIn('2 passage(s)', alpha.body)
        self.assertIn('Mardi 05/03/2030 — 09:00 – 11:00 — Siège', alpha.body)
        self.assertIn('{accolade}', alpha.body)      # variable inconnue laissée telle quelle
        self.assertEqual(alpha.attachments[0][2], 'application/pdf')
        self.assertNotIn('20/03/2030', msgs['beta@client.tn'].body)  # annulé exclu
        self.assertEqual(PlanningMailLog.objects.filter(company=self.company, trigger='manual').count(), 2)

    def test_send_selected_clients_only(self):
        r = self.client.post(self.URL + 'send/', {'month': '2030-03', 'client_ids': [self.beta.id]},
                             format='json')
        self.assertEqual(r.data['sent'], 1)
        self.assertEqual([m.to[0] for m in mail.outbox], ['beta@client.tn'])
        self.assertTrue(mail.outbox[0].subject.startswith("Votre planning d'intervention"))

    def test_send_ignores_foreign_clients(self):
        foreign = Contact.objects.create(company=self.other_company, name='Autre', email='x@autre.tn')
        Appointment.objects.create(company=self.other_company, agent=self.other_user, client=foreign,
                                   date=date(2030, 3, 4), start_time=time(9, 0))
        r = self.client.post(self.URL + 'send/', {'month': '2030-03', 'client_ids': [foreign.id]},
                             format='json')
        self.assertEqual(r.data['sent'], 0)
        self.assertEqual(mail.outbox, [])

    # ---- Envoi automatique -----------------------------------------------

    def test_auto_send_disabled_by_default(self):
        self.assertIsNone(send_due_plannings(self.company, today=date(2030, 2, 28)))
        self.assertEqual(mail.outbox, [])

    def test_auto_send_from_chosen_day_once(self):
        self.company.planning_mail_settings = {'enabled': True, 'day': 29}
        self.company.save()
        # Février 2030 a 28 jours : le 29 devient le 28.
        self.assertIsNone(send_due_plannings(self.company, today=date(2030, 2, 27)))
        result = send_due_plannings(self.company, today=date(2030, 2, 28))
        self.assertEqual(result['sent'], 2)
        self.assertTrue(all(m.subject == DEFAULT_SUBJECT.replace('{mois}', 'Mars 2030') for m in mail.outbox))
        # Passage suivant dans le même mois : déjà servis, rien ne repart.
        again = send_due_plannings(self.company, today=date(2030, 2, 28))
        self.assertEqual((again['sent'], again['skipped']), (0, 2))
        self.assertEqual(len(mail.outbox), 2)

    def test_render_template_tolerates_braces(self):
        self.assertEqual(render_template('{a} {b} { }', {'a': 1}), '1 {b} { }')
