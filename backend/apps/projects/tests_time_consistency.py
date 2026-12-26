"""
Le rapprochement entre temps payé et temps imputé.

Ce contrôle existe pour un risque précis : la même heure payée une fois par la
paie et refacturée une seconde fois par la rentabilité projet. Les tests
portent donc sur les cas où les deux séries se contredisent, pas sur le calcul
d'une somme.
"""
from datetime import date, timedelta

from apps.contacts.models import Contact
from apps.core.tests.crud_base import CompanyAPITestCase
from apps.hr.models import AttendanceDay, Employee
from apps.projects.models import Project, TimeEntry
from apps.projects.time_consistency import TOLERANCE_MINUTES, ecarts_de_temps

BASE = '/api/v1/projects/time-consistency/'


class CoherenceDuTempsTests(CompanyAPITestCase):

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.jour = date(2026, 6, 15)
        cls.employe = Employee.objects.create(
            company=cls.company, user=cls.user,
            first_name='Amine', last_name='Ben Salah',
            hire_date=date(2025, 1, 1),
        )
        cls.projet = Project.objects.create(
            company=cls.company, name='Chantier Nord',
            client=Contact.objects.create(company=cls.company, name='Client'),
        )

    def _pointer(self, minutes, jour=None):
        return AttendanceDay.objects.create(
            company=self.company, employee=self.employe,
            date=jour or self.jour, worked_minutes=minutes)

    def _imputer(self, minutes, jour=None):
        return TimeEntry.objects.create(
            company=self.company, project=self.projet, user=self.user,
            date=jour or self.jour, minutes=minutes)

    # ---- Ce qui ne doit PAS alerter -------------------------------------

    def test_imputer_moins_que_pointe_est_normal(self):
        """Le temps non imputé est du temps interne : c'est le cas courant."""
        self._pointer(480)   # 8 h payées
        self._imputer(300)   # 5 h sur le chantier

        self.assertEqual(ecarts_de_temps(self.company.id, self.jour, self.jour), [])

    def test_un_petit_depassement_reste_sous_le_seuil(self):
        """
        Un quart d'heure d'écart est du bruit, pas un signal.

        Sans tolérance, chaque arrondi de saisie produirait une alerte et
        personne ne regarderait plus la liste.
        """
        self._pointer(480)
        self._imputer(480 + TOLERANCE_MINUTES)

        self.assertEqual(ecarts_de_temps(self.company.id, self.jour, self.jour), [])

    # ---- Ce qui doit alerter --------------------------------------------

    def test_imputer_plus_que_pointe_est_signale(self):
        self._pointer(480)   # 8 h payées
        self._imputer(600)   # 10 h imputées

        ecarts = ecarts_de_temps(self.company.id, self.jour, self.jour)

        self.assertEqual(len(ecarts), 1, ecarts)
        self.assertEqual(ecarts[0]['gap_minutes'], 120)
        self.assertEqual(ecarts[0]['clocked_minutes'], 480)
        self.assertFalse(ecarts[0]['never_clocked_in'])

    def test_imputer_un_jour_sans_pointage_est_signale(self):
        """Le cas le plus net : huit heures facturées un jour sans présence."""
        self._imputer(480)

        ecarts = ecarts_de_temps(self.company.id, self.jour, self.jour)

        self.assertEqual(len(ecarts), 1)
        self.assertTrue(
            ecarts[0]['never_clocked_in'],
            "Une journée sans aucun pointage doit se distinguer d'un simple "
            "dépassement : la cause et la correction ne sont pas les mêmes.",
        )

    def test_les_ecarts_sortent_du_plus_grave_au_moins_grave(self):
        autre_jour = self.jour + timedelta(days=1)
        self._pointer(480); self._imputer(540)              # +1 h
        self._pointer(480, autre_jour); self._imputer(720, autre_jour)  # +4 h

        ecarts = ecarts_de_temps(self.company.id, self.jour, autre_jour)

        self.assertEqual([e['gap_minutes'] for e in ecarts], [240, 60])

    # ---- Cloisonnement ---------------------------------------------------

    def test_le_rapprochement_ne_franchit_pas_la_frontiere_de_societe(self):
        self._pointer(60)
        self._imputer(480)

        self.assertEqual(
            ecarts_de_temps(self.other_company.id, self.jour, self.jour), [],
            "Le contrôle d'une société ne doit rien voir d'une autre.",
        )

    def test_un_compte_sans_fiche_employe_est_ignore(self):
        """
        Sans fiche employé, il n'y a pas de temps payé auquel comparer.

        Un gérant qui impute des heures sans être salarié n'est pas une
        anomalie : l'inclure remplirait la liste de faux positifs permanents.
        """
        Employee.objects.filter(pk=self.employe.pk).update(user=None)
        self._imputer(480)

        self.assertEqual(ecarts_de_temps(self.company.id, self.jour, self.jour), [])

    # ---- L'API -----------------------------------------------------------

    def test_l_endpoint_resume_les_ecarts(self):
        self._pointer(480)
        self._imputer(660)

        response = self.client.get(
            BASE, {'from': self.jour.isoformat(), 'to': self.jour.isoformat()})

        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.data['count'], 1)
        self.assertEqual(response.data['total_gap_minutes'], 180)
        self.assertEqual(response.data['worst']['gap_minutes'], 180)

    def test_une_periode_saine_renvoie_une_liste_vide(self):
        self._pointer(480)
        self._imputer(300)

        response = self.client.get(BASE)

        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.data['count'], 0)
        self.assertIsNone(response.data['worst'])
