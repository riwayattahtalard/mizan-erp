# backend/apps/recruitment/tests.py
"""Tests du recrutement et de l'intégration.

Le test central est ``test_embauche_sans_ressaisie`` : c'est le lien entre les
deux moitiés du module, et ce qui justifie de les traiter ensemble. Sans lui,
on a un suivi de candidatures et une liste de tâches qui s'ignorent.
"""
from datetime import date, timedelta
from decimal import Decimal

from django.core.files.uploadedfile import SimpleUploadedFile
from rest_framework.test import APIClient

from apps.core.tests.crud_base import CompanyAPITestCase
from apps.hr.models import Employee
from apps.recruitment import services
from apps.recruitment.models import (
    JobApplication, JobPosting, OnboardingTask, OnboardingTemplate,
    OnboardingTemplateStep,
)


class RecrutementTestCase(CompanyAPITestCase):
    POSTES = '/api/v1/recruitment/postings/'
    CANDIDATURES = '/api/v1/recruitment/applications/'

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.company.plan = 'enterprise'
        cls.company.save(update_fields=['plan'])

    def _poste(self, **extra):
        champs = {'company': self.company, 'title': 'Technicien de maintenance',
                  'status': 'open', 'contract_type': 'cdi', 'positions': 1}
        champs.update(extra)
        return JobPosting.objects.create(**champs)

    def _candidature(self, poste=None, **extra):
        champs = {'company': self.company, 'posting': poste,
                  'first_name': 'Ali', 'last_name': 'Ben Salah',
                  'email': 'ali@example.com', 'phone': '20 000 000'}
        champs.update(extra)
        return JobApplication.objects.create(**champs)

    def _parcours(self, **extra):
        champs = {'company': self.company, 'name': 'Parcours technicien',
                  'is_default': True}
        champs.update(extra)
        parcours = OnboardingTemplate.objects.create(**champs)
        for rang, (libelle, decalage, role) in enumerate([
            ('Commander le matériel', -5, 'company_admin'),
            ('Créer le compte applicatif', -1, 'company_admin'),
            ('Remettre les EPI', 0, 'manager'),
            ('Formation sécurité', 3, 'manager'),
        ], start=1):
            OnboardingTemplateStep.objects.create(
                template=parcours, order=rang, label=libelle,
                day_offset=decalage, owner_role=role)
        return parcours


# --------------------------------------------------------------------------
# Embauche
# --------------------------------------------------------------------------
class EmbaucheTests(RecrutementTestCase):

    def test_embauche_sans_ressaisie(self):
        """Le lien qui justifie de traiter recrutement et intégration ensemble."""
        poste = self._poste()
        candidature = self._candidature(poste)

        employe, taches = services.hire(candidature, hire_date=date(2026, 9, 1))

        self.assertEqual(employe.first_name, 'Ali')
        self.assertEqual(employe.email, 'ali@example.com')
        self.assertEqual(employe.job_title, 'Technicien de maintenance')
        self.assertEqual(employe.contract_type, 'cdi')

        candidature.refresh_from_db()
        self.assertEqual(candidature.employee_id, employe.id)
        self.assertEqual(candidature.stage, 'hired')
        self.assertIsNotNone(candidature.decided_at)

    def test_le_matricule_suit_la_serie_existante(self):
        """Compter les fiches reproduirait un matricule déjà utilisé après suppression."""
        Employee.objects.create(
            company=self.company, matricule='E007', first_name='A', last_name='B',
            hire_date=date(2025, 1, 1))
        employe, _ = services.hire(self._candidature(self._poste()))
        self.assertEqual(employe.matricule, 'E008')

    def test_un_type_de_contrat_inconnu_retombe_sur_cdi(self):
        """Un intitulé libre sur l'annonce ne doit pas produire une fiche invalide."""
        poste = self._poste(contract_type='Contrat de mission')
        employe, _ = services.hire(self._candidature(poste))
        self.assertEqual(employe.contract_type, 'cdi')

    def test_une_candidature_ne_s_embauche_qu_une_fois(self):
        candidature = self._candidature(self._poste())
        services.hire(candidature)
        candidature.refresh_from_db()
        with self.assertRaises(services.RecruitmentError):
            services.hire(candidature)

    def test_une_candidature_ecartee_ne_s_embauche_pas(self):
        candidature = self._candidature(self._poste(), stage='rejected')
        with self.assertRaises(services.RecruitmentError):
            services.hire(candidature)

    def test_le_poste_se_ferme_quand_il_est_pourvu(self):
        """Le laisser ouvert ferait recevoir des candidatures pour un poste inexistant."""
        poste = self._poste(positions=1)
        services.hire(self._candidature(poste))
        poste.refresh_from_db()
        self.assertEqual(poste.status, 'closed')
        self.assertIsNotNone(poste.closed_at)

    def test_un_poste_a_plusieurs_places_reste_ouvert(self):
        poste = self._poste(positions=3)
        services.hire(self._candidature(poste))
        poste.refresh_from_db()
        self.assertEqual(poste.status, 'open')


# --------------------------------------------------------------------------
# Intégration
# --------------------------------------------------------------------------
class IntegrationTests(RecrutementTestCase):

    def test_le_parcours_demarre_a_l_embauche(self):
        """Le déclencher plus tard revient à le déclencher trop tard."""
        self._parcours()
        employe, taches = services.hire(
            self._candidature(self._poste()), hire_date=date(2026, 9, 1))

        self.assertEqual(len(taches), 4)
        self.assertEqual(
            OnboardingTask.objects.filter(employee=employe).count(), 4)

    def test_les_taches_se_datent_par_rapport_a_l_entree(self):
        """La moitié des tâches utiles se font avant l'arrivée."""
        self._parcours()
        employe, _ = services.hire(
            self._candidature(self._poste()), hire_date=date(2026, 9, 1))

        par_libelle = {t.label: t.due_date for t in employe.onboarding_tasks.all()}
        self.assertEqual(par_libelle['Commander le matériel'], date(2026, 8, 27))
        self.assertEqual(par_libelle['Remettre les EPI'], date(2026, 9, 1))
        self.assertEqual(par_libelle['Formation sécurité'], date(2026, 9, 4))

    def test_le_parcours_du_poste_prime_sur_le_defaut(self):
        self._parcours()   # défaut, 4 étapes
        cible = OnboardingTemplate.objects.create(
            company=self.company, name='Technicien',
            job_title='Technicien de maintenance')
        OnboardingTemplateStep.objects.create(
            template=cible, order=1, label='Habilitation électrique')

        employe, taches = services.hire(self._candidature(self._poste()))
        self.assertEqual(len(taches), 1)
        self.assertEqual(taches[0].label, 'Habilitation électrique')

    def test_sans_parcours_l_embauche_reussit_quand_meme(self):
        employe, taches = services.hire(self._candidature(self._poste()))
        self.assertEqual(taches, [])
        self.assertIsNotNone(employe.pk)

    def test_tache_en_retard(self):
        self._parcours()
        employe, _ = services.hire(
            self._candidature(self._poste()), hire_date=date(2026, 1, 1))
        tache = employe.onboarding_tasks.first()
        self.assertTrue(tache.is_overdue)

    def test_rouvrir_une_tache_efface_sa_date_de_cloture(self):
        self._parcours()
        employe, _ = services.hire(self._candidature(self._poste()))
        tache = employe.onboarding_tasks.first()

        tache.done = True
        tache.save()
        self.assertIsNotNone(tache.done_at)

        tache.done = False
        tache.save()
        self.assertIsNone(tache.done_at)


# --------------------------------------------------------------------------
# Pipeline
# --------------------------------------------------------------------------
class PipelineTests(RecrutementTestCase):

    def test_le_delai_ne_porte_que_sur_les_dossiers_tranches(self):
        """Sinon le délai moyen croît chaque jour sans que rien ne se passe."""
        from django.utils import timezone

        poste = self._poste(positions=5)
        ouverte = self._candidature(poste)
        tranchee = self._candidature(poste, first_name='Sana', stage='rejected')
        JobApplication.objects.filter(pk=tranchee.pk).update(
            decided_at=timezone.now())

        stats = services.pipeline_stats(self.company.id)
        self.assertEqual(stats['total'], 2)
        self.assertEqual(stats['open'], 1)
        self.assertIsNotNone(stats['avg_days_to_decide'])
        self.assertIsNone(ouverte.decided_at)

    def test_le_vivier_est_compte(self):
        """Ce qu'un suivi de candidatures produit gratuitement."""
        poste = self._poste(positions=5)
        self._candidature(poste, stage='pool')
        self._candidature(poste, first_name='Mehdi', stage='pool')

        self.assertEqual(services.pipeline_stats(self.company.id)['pool'], 2)


# --------------------------------------------------------------------------
# API
# --------------------------------------------------------------------------
class ApiTests(RecrutementTestCase):

    def test_posting_crud_lifecycle(self):
        self.assert_crud_lifecycle(
            self.POSTES,
            create_payload={'title': 'Comptable', 'contract_type': 'cdi',
                            'positions': 1},
            update_payload={'department': 'Administration'})

    def test_application_crud_lifecycle(self):
        poste = self._poste(positions=5)
        self.assert_crud_lifecycle(
            self.CANDIDATURES,
            create_payload={'posting': poste.id, 'first_name': 'Nour',
                            'last_name': 'Trabelsi', 'email': 'n@example.com'},
            update_payload={'rating': 4})

    def test_appreciation_hors_bornes_refusee(self):
        candidature = self._candidature(self._poste())
        reponse = self.client.patch(f'{self.CANDIDATURES}{candidature.id}/',
                                    {'rating': 9}, format='json')
        self.assertEqual(reponse.status_code, 400)

    def test_la_decision_s_horodate_au_passage_en_etape_finale(self):
        candidature = self._candidature(self._poste())
        reponse = self.client.patch(f'{self.CANDIDATURES}{candidature.id}/',
                                    {'stage': 'rejected'}, format='json')
        self.assertEqual(reponse.status_code, 200, reponse.content)
        candidature.refresh_from_db()
        self.assertIsNotNone(candidature.decided_at)

    def test_l_embauche_ne_passe_pas_par_un_patch(self):
        """Elle crée une fiche employé : un PATCH ne doit pas la déclencher."""
        candidature = self._candidature(self._poste())
        self.client.patch(f'{self.CANDIDATURES}{candidature.id}/',
                          {'stage': 'hired'}, format='json')
        candidature.refresh_from_db()
        self.assertIsNone(candidature.employee_id)

    def test_embauche_par_l_api(self):
        self._parcours()
        candidature = self._candidature(self._poste())
        reponse = self.client.post(f'{self.CANDIDATURES}{candidature.id}/hire/',
                                   {'hire_date': '2026-09-01',
                                    'base_salary': '1400.000'}, format='json')
        self.assertEqual(reponse.status_code, 200, reponse.content)
        self.assertEqual(reponse.data['onboarding_tasks'], 4)
        self.assertTrue(reponse.data['employee_matricule'])

    def test_candidature_d_une_autre_societe_invisible(self):
        etrangere = JobApplication.objects.create(
            company=self.other_company, first_name='X', last_name='Y')
        self.assert_tenant_isolated(self.CANDIDATURES, etrangere.id)


# --------------------------------------------------------------------------
# Formulaire public
# --------------------------------------------------------------------------
class AnnoncePubliqueTests(RecrutementTestCase):

    def setUp(self):
        super().setUp()
        self.public = APIClient()

    def _url(self, poste):
        return f'/api/v1/jobs/{poste.token}/'

    def test_consultation_et_candidature(self):
        poste = self._poste(is_public=True, description='Poste terrain')

        lecture = self.public.get(self._url(poste))
        self.assertEqual(lecture.status_code, 200, lecture.content)
        self.assertEqual(lecture.data['title'], 'Technicien de maintenance')

        depot = self.public.post(self._url(poste), {
            'first_name': 'Yassine', 'last_name': 'Gharbi',
            'email': 'y@example.com',
            'resume': SimpleUploadedFile('cv.pdf', b'%PDF', content_type='application/pdf'),
        }, format='multipart')
        self.assertEqual(depot.status_code, 201, depot.content)

        candidature = JobApplication.objects.get(pk=depot.data['id'])
        self.assertEqual(candidature.source, 'form')
        self.assertEqual(candidature.company_id, self.company.id)

    def test_offre_non_publiee_introuvable(self):
        poste = self._poste(is_public=False)
        self.assertEqual(self.public.get(self._url(poste)).status_code, 404)

    def test_offre_close_introuvable(self):
        poste = self._poste(is_public=True, status='closed')
        self.assertEqual(self.public.get(self._url(poste)).status_code, 404)

    def test_nom_manquant_refuse(self):
        poste = self._poste(is_public=True)
        reponse = self.public.post(self._url(poste), {'first_name': '  '},
                                   format='multipart')
        self.assertEqual(reponse.status_code, 400)

    def test_regenerer_le_lien_revoque_l_ancien(self):
        poste = self._poste(is_public=True)
        ancien = poste.token
        self.client.post(f'{self.POSTES}{poste.id}/regenerate_link/', {}, format='json')

        self.assertEqual(self.public.get(f'/api/v1/jobs/{ancien}/').status_code, 404)
