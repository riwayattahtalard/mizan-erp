"""
La traçabilité automatique des écritures qui engagent la société.

Le journal existait mais était alimenté à la main, vue par vue : présent sur
les contacts et les factures, absent de la paie, des projets, du CRM, du fiscal
et du stock. Modifier un barème d'IRPP ne laissait aucune trace ; créer un
contact en laissait une.

Ces tests tiennent la propriété inverse : la trace ne dépend plus de celui qui
écrit la vue. Ils vérifient aussi ce qu'on ne trace **pas** — un journal qui
enregistre tout devient illisible, et le vrai signal s'y noie.
"""
from datetime import date

from apps.core.audit import MODELES_SUIVIS, modeles_suivis_manquants
from apps.core.models import ActivityLog
from apps.core.tests.crud_base import CompanyAPITestCase
from apps.users.models import User, UserCompanyRole


class TracabiliteAutomatiqueTests(CompanyAPITestCase):

    def setUp(self):
        super().setUp()
        ActivityLog.objects.all().delete()

    def _traces(self):
        return list(ActivityLog.objects.filter(activity_type='record_changed'))

    def test_une_ecriture_par_l_api_est_tracee_sans_appel_manuel(self):
        """
        L'attribution d'un rôle passe par une vue qui ne journalise rien
        d'elle-même sur ce chemin : la trace doit venir du signal.
        """
        cible = User.objects.create_user(
            username='cible_audit', email='cible@example.com', password='pw',
            default_company=self.company)

        response = self.client.post('/api/v1/auth/roles/', {
            'user': cible.id, 'role': 'user', 'is_active': True,
        }, format='json')
        self.assertEqual(response.status_code, 201, response.content)

        traces = self._traces()
        self.assertEqual(len(traces), 1, [t.description for t in traces])
        self.assertIn("rôle d'utilisateur", traces[0].description)
        self.assertEqual(traces[0].user_id, self.user.id)
        self.assertEqual(traces[0].company_id, self.company.id)

    def test_la_modification_et_la_suppression_sont_distinguees(self):
        role = UserCompanyRole.objects.get(user=self.user, company=self.company)
        ActivityLog.objects.all().delete()

        self.client.patch(f'/api/v1/auth/roles/{role.id}/',
                          {'role': 'manager'}, format='json')
        role.refresh_from_db()

        descriptions = [t.description for t in self._traces()]
        self.assertTrue(
            any(d.startswith('Modification') for d in descriptions),
            f"Une modification doit se distinguer d'une création : {descriptions}",
        )

    def test_ce_qui_n_engage_pas_la_societe_n_est_pas_trace(self):
        """
        Tracer chaque objet rendrait le journal inutilisable.

        Une note interne sur un contact n'engage personne ; un bulletin de paie
        si. Ce test protège ce choix : l'élargir se fait en connaissance de
        cause, en ajoutant le modèle à MODELES_SUIVIS.
        """
        from apps.contacts.models import Contact
        from apps.crm.models import Activity

        contact = Contact.objects.create(company=self.company, name='Client')
        ActivityLog.objects.all().delete()
        Activity.objects.create(
            company=self.company, contact=contact, summary='Rappeler demain',
            created_by=self.user)

        self.assertEqual(self._traces(), [])

    def test_une_ecriture_hors_requete_n_invente_pas_d_auteur(self):
        """
        Un import ou une tâche de fond n'a pas d'utilisateur.

        Plutôt que d'attribuer l'écriture au dernier connecté — ce qui serait
        pire que pas de trace du tout — on n'écrit rien : ces traitements se
        journalisent à leur propre maille.
        """
        from apps.core.audit import clear_request

        clear_request()
        UserCompanyRole.objects.create(
            user=User.objects.create_user(
                username='hors_requete', email='hr@example.com', password='pw'),
            company=self.company, role='user', is_active=True)

        self.assertEqual(self._traces(), [])


class DeclarationDesModelesTests(CompanyAPITestCase):

    def test_tous_les_modeles_declares_existent(self):
        """
        Une faute de frappe dans la liste rend un modèle silencieusement non
        tracé — exactement le défaut que ce mécanisme corrige.
        """
        self.assertEqual(
            modeles_suivis_manquants(), [],
            "Modèles tracés introuvables — corrigez MODELES_SUIVIS "
            "(apps/core/audit.py).",
        )

    def test_la_paie_et_les_baremes_sont_couverts(self):
        """
        Le point de départ du constat : la paie n'était pas tracée du tout.

        Ce test fige l'intention plutôt que la liste — si quelqu'un retire la
        paie de la traçabilité, il doit le faire délibérément.
        """
        for modele in ('hr.Payslip', 'hr.IncomeTaxBracket', 'hr.PayrollSettings',
                       'accounting.JournalEntry', 'users.UserCompanyRole'):
            self.assertIn(
                modele, MODELES_SUIVIS,
                f"{modele} engage la société vis-à-vis d'un tiers : sa "
                f"modification doit pouvoir être justifiée des mois plus tard.",
            )
