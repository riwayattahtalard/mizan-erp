# backend/apps/fleet/tests.py
"""Tests du parc automobile.

Deux choses décident si le module sert à quelque chose : le **compteur ne
recule pas** — sinon aucun coût kilométrique n'est calculable — et **payer une
échéance la repousse** — sinon l'alerte reste rouge après le paiement et plus
personne ne la regarde.
"""
from datetime import date, timedelta
from decimal import Decimal

from django.core.exceptions import ValidationError

from apps.core.tests.crud_base import CompanyAPITestCase
from apps.fleet import services
from apps.fleet.models import Vehicle, VehicleEvent


class ParcTestCase(CompanyAPITestCase):
    VEHICULES = '/api/v1/fleet/vehicles/'
    EVENEMENTS = '/api/v1/fleet/events/'

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.company.plan = 'enterprise'
        cls.company.save(update_fields=['plan'])

    def _vehicule(self, immat='123 TU 4567', **extra):
        champs = {'company': self.company, 'registration': immat,
                  'name': 'Fourgon Tunis', 'kind': 'van'}
        champs.update(extra)
        return Vehicle.objects.create(**champs)

    def _evenement(self, vehicule, **extra):
        champs = {'company': self.company, 'vehicle': vehicule, 'kind': 'fuel',
                  'date': date.today(), 'amount': Decimal('120.000')}
        champs.update(extra)
        return VehicleEvent.objects.create(**champs)


# --------------------------------------------------------------------------
# Compteur
# --------------------------------------------------------------------------
class CompteurTests(ParcTestCase):

    def test_un_releve_fait_avancer_le_compteur(self):
        vehicule = self._vehicule()
        self._evenement(vehicule, odometer=52000)
        vehicule.refresh_from_db()
        self.assertEqual(vehicule.odometer, 52000)

    def test_le_compteur_ne_recule_pas(self):
        """Un relevé antérieur ressaisi ne doit pas faire reculer le kilométrage."""
        vehicule = self._vehicule()
        self._evenement(vehicule, odometer=52000, date=date.today())
        self._evenement(vehicule, odometer=51000,
                        date=date.today() - timedelta(days=30))
        vehicule.refresh_from_db()
        self.assertEqual(vehicule.odometer, 52000)

    def test_un_releve_inferieur_au_precedent_est_refuse(self):
        """Il fausserait toutes les distances calculées ensuite."""
        vehicule = self._vehicule()
        self._evenement(vehicule, odometer=52000,
                        date=date.today() - timedelta(days=10))
        with self.assertRaises(ValidationError):
            VehicleEvent(company=self.company, vehicle=vehicule, kind='fuel',
                         date=date.today(), amount=Decimal('100'),
                         odometer=51000).clean()

    def test_le_kilometrage_ne_se_saisit_pas_par_l_api(self):
        """Le laisser libre rendrait tout coût kilométrique invérifiable."""
        vehicule = self._vehicule()
        reponse = self.client.patch(f'{self.VEHICULES}{vehicule.id}/',
                                    {'odometer': 999999}, format='json')
        self.assertEqual(reponse.status_code, 200, reponse.content)
        vehicule.refresh_from_db()
        self.assertEqual(vehicule.odometer, 0)


# --------------------------------------------------------------------------
# Échéances
# --------------------------------------------------------------------------
class EcheanceTests(ParcTestCase):

    def test_les_trois_echeances_sont_toujours_rendues(self):
        """Une échéance non renseignée est une information : « personne ne sait »."""
        vehicule = self._vehicule()
        libelles = {e['label'] for e in vehicule.expiries()}
        self.assertEqual(libelles, {'Assurance', 'Visite technique', 'Vignette'})
        self.assertTrue(all(e['status'] == 'unknown' for e in vehicule.expiries()))

    def test_etats_des_echeances(self):
        vehicule = self._vehicule(
            insurance_expiry=date.today() - timedelta(days=5),
            inspection_expiry=date.today() + timedelta(days=10),
            vignette_expiry=date.today() + timedelta(days=300))
        par_libelle = {e['label']: e['status'] for e in vehicule.expiries()}
        self.assertEqual(par_libelle['Assurance'], 'expired')
        self.assertEqual(par_libelle['Visite technique'], 'soon')
        self.assertEqual(par_libelle['Vignette'], 'ok')
        self.assertTrue(vehicule.has_alert)

    def test_payer_une_echeance_la_repousse(self):
        """Sinon l'alerte reste rouge après le paiement, et plus personne ne la regarde."""
        vehicule = self._vehicule(insurance_expiry=date.today() + timedelta(days=5))
        self._evenement(vehicule, kind='insurance', amount=Decimal('900.000'),
                        renews_until=date.today() + timedelta(days=370))
        vehicule.refresh_from_db()
        self.assertEqual(vehicule.insurance_expiry, date.today() + timedelta(days=370))
        self.assertFalse(vehicule.has_alert)

    def test_un_renouvellement_anterieur_ne_recule_pas_l_echeance(self):
        vehicule = self._vehicule(insurance_expiry=date.today() + timedelta(days=300))
        self._evenement(vehicule, kind='insurance',
                        renews_until=date.today() + timedelta(days=100))
        vehicule.refresh_from_db()
        self.assertEqual(vehicule.insurance_expiry, date.today() + timedelta(days=300))

    def test_liste_des_echeances_a_traiter(self):
        self._vehicule('111 TU 1', insurance_expiry=date.today() + timedelta(days=10))
        self._vehicule('222 TU 2', vignette_expiry=date.today() + timedelta(days=300))

        a_traiter = services.expiring(self.company.id)
        self.assertEqual(len(a_traiter), 1)
        self.assertEqual(a_traiter[0]['label'], 'Assurance')

    def test_un_vehicule_cede_ne_declenche_plus_d_alerte(self):
        self._vehicule('333 TU 3', status='sold',
                       insurance_expiry=date.today() - timedelta(days=100))
        self.assertEqual(services.expiring(self.company.id), [])


# --------------------------------------------------------------------------
# Coût
# --------------------------------------------------------------------------
class CoutTests(ParcTestCase):

    def test_cout_kilometrique(self):
        vehicule = self._vehicule()
        self._evenement(vehicule, odometer=50000, amount=Decimal('200.000'),
                        date=date.today() - timedelta(days=60))
        self._evenement(vehicule, odometer=52000, amount=Decimal('300.000'),
                        date=date.today())

        rapport = services.vehicle_cost(vehicule)
        self.assertEqual(rapport['distance_km'], 2000)
        self.assertEqual(Decimal(rapport['total_cost']), Decimal('500.000'))
        self.assertEqual(Decimal(rapport['cost_per_km']), Decimal('0.250'))

    def test_pas_de_cout_kilometrique_sans_deux_releves(self):
        """Un coût kilométrique inventé serait pire que pas de coût du tout."""
        vehicule = self._vehicule()
        self._evenement(vehicule, odometer=50000, amount=Decimal('200.000'))
        rapport = services.vehicle_cost(vehicule)
        self.assertIsNone(rapport['distance_km'])
        self.assertIsNone(rapport['cost_per_km'])

    def test_consommation_aux_cent(self):
        """C'est elle qui trahit un problème mécanique, pas la dépense."""
        vehicule = self._vehicule()
        self._evenement(vehicule, odometer=50000, liters=Decimal('50.00'),
                        date=date.today() - timedelta(days=30))
        self._evenement(vehicule, odometer=50800, liters=Decimal('56.00'),
                        date=date.today())

        rapport = services.vehicle_cost(vehicule)
        self.assertEqual(rapport['distance_km'], 800)
        self.assertEqual(Decimal(rapport['consumption_per_100km']), Decimal('13.25'))

    def test_ventilation_par_nature(self):
        vehicule = self._vehicule()
        self._evenement(vehicule, kind='fuel', amount=Decimal('300.000'))
        self._evenement(vehicule, kind='maintenance', amount=Decimal('450.000'))
        self._evenement(vehicule, kind='fine', amount=Decimal('60.000'))

        rapport = services.vehicle_cost(vehicule)
        self.assertEqual(Decimal(rapport['by_kind']['maintenance']), Decimal('450.000'))
        # Le coût d'usage exclut l'amende : elle dit quelque chose du conducteur,
        # pas de la voiture.
        self.assertEqual(Decimal(rapport['usage_cost']), Decimal('750.000'))
        self.assertEqual(Decimal(rapport['total_events']), Decimal('810.000'))

    def test_synthese_du_parc(self):
        cher = self._vehicule('111 TU 1')
        self._evenement(cher, amount=Decimal('900.000'))
        self._vehicule('222 TU 2')

        synthese = services.fleet_summary(self.company.id)
        self.assertEqual(synthese['vehicles'], 2)
        self.assertEqual(synthese['rows'][0]['vehicle_label'], 'Fourgon Tunis (111 TU 1)')
        self.assertEqual(synthese['unassigned'], 2)


# --------------------------------------------------------------------------
# API et intégration
# --------------------------------------------------------------------------
class ApiTests(ParcTestCase):

    def test_vehicle_crud_lifecycle(self):
        self.assert_crud_lifecycle(
            self.VEHICULES,
            create_payload={'registration': '999 TU 9', 'name': 'Camionnette',
                            'kind': 'van', 'fuel': 'diesel'},
            update_payload={'name': 'Camionnette Sfax'})

    def test_immatriculation_unique_par_societe(self):
        self._vehicule('123 TU 4567')
        reponse = self.client.post(self.VEHICULES, {'registration': '123 TU 4567'},
                                   format='json')
        self.assertEqual(reponse.status_code, 400)

    def test_meme_immatriculation_dans_deux_societes(self):
        Vehicle.objects.create(company=self.other_company, registration='123 TU 4567')
        reponse = self.client.post(self.VEHICULES, {'registration': '123 TU 4567'},
                                   format='json')
        self.assertEqual(reponse.status_code, 201, reponse.content)

    def test_synthese_par_l_api(self):
        vehicule = self._vehicule()
        self._evenement(vehicule, amount=Decimal('150.000'))
        reponse = self.client.get('/api/v1/fleet/summary/')
        self.assertEqual(reponse.status_code, 200, reponse.content)
        self.assertEqual(reponse.data['vehicles'], 1)

    def test_justificatif_joint_a_une_depense(self):
        """Un plein sans son ticket n'est pas déductible : la pièce se joint
        au moment de la saisie, en multipart."""
        from django.core.files.uploadedfile import SimpleUploadedFile

        vehicule = self._vehicule()
        ticket = SimpleUploadedFile('ticket.jpg', b'\xff\xd8\xff\xdb-photo',
                                    content_type='image/jpeg')
        reponse = self.client.post(self.EVENEMENTS, {
            'vehicle': vehicule.id, 'kind': 'fuel', 'date': str(date.today()),
            'amount': '120.000', 'liters': '45.00', 'receipt': ticket,
        }, format='multipart')
        self.assertEqual(reponse.status_code, 201, reponse.content)
        self.assertTrue(reponse.data['receipt'])
        self.assertTrue(reponse.data['receipt_name'].startswith('ticket'))

        evenement = VehicleEvent.objects.get(pk=reponse.data['id'])
        self.assertTrue(evenement.receipt.name.startswith('vehicle_receipts/'))
        evenement.receipt.delete(save=False)

    def test_depense_sans_justificatif_reste_possible(self):
        """La pièce manque parfois le jour même : elle ne bloque pas la saisie."""
        vehicule = self._vehicule()
        reponse = self.client.post(self.EVENEMENTS, {
            'vehicle': vehicule.id, 'kind': 'fuel', 'date': str(date.today()),
            'amount': '120.000', 'liters': '45.00',
        }, format='json')
        self.assertEqual(reponse.status_code, 201, reponse.content)
        self.assertIsNone(reponse.data['receipt_name'])

    def test_vehicule_d_une_autre_societe_invisible(self):
        etranger = Vehicle.objects.create(
            company=self.other_company, registration='000 TU 0')
        self.assert_tenant_isolated(self.VEHICULES, etranger.id)

    def test_le_vehicule_est_commentable_extensible_automatisable(self):
        from apps.automations import registry as auto
        from apps.comments import registry as com
        from apps.customfields import registry as cf

        for reg in (com, cf, auto):
            self.assertIsNotNone(reg.get('fleet.vehicle'))
        # Les dates d'échéance servent au déclencheur de rappel : elles doivent
        # être lisibles par le moteur d'automatisation.
        cible = auto.get('fleet.vehicle')
        self.assertIsNotNone(cible.field('insurance_expiry'))
        # Le kilométrage n'est pas modifiable par une règle : il vient des relevés.
        self.assertFalse(cible.field('odometer').writable)
