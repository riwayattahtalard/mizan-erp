# backend/apps/publicapi/tests.py
"""
Tests de l'API publique.

Ce module est celui où une erreur coûte le plus cher : une clé mal cadrée est
un accès permanent, à distance, que personne ne surveille. Trois propriétés
sont donc vérifiées avant tout — **une clé n'ouvre jamais plus que son
titulaire**, **elle meurt avec son accès**, et **le secret n'est lisible nulle
part après l'émission**.
"""
import json
from datetime import timedelta
from unittest.mock import patch

from django.utils import timezone
from rest_framework.test import APIClient

from apps.core.tests.crud_base import CompanyAPITestCase, make_admin
from apps.publicapi import events
from apps.publicapi.models import ApiKey, WebhookDelivery, WebhookEndpoint, hash_secret
from apps.publicapi.tasks import BACKOFF, MAX_ATTEMPTS, SEUIL_DESACTIVATION, deliver_webhook, sign
from apps.users.models import UserCompanyRole


class ApiPubliqueTestCase(CompanyAPITestCase):
    CLES = '/api/v1/platform/keys/'
    WEBHOOKS = '/api/v1/platform/webhooks/'
    LIVRAISONS = '/api/v1/platform/deliveries/'

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        for societe in (cls.company, cls.other_company):
            societe.plan = 'enterprise'
            societe.save(update_fields=['plan'])

    def _cle(self, **extra):
        champs = {'company': self.company, 'name': 'Intégration', 'user': self.user}
        champs.update(extra)
        return ApiKey.issue(**champs)

    def _client_cle(self, secret):
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f'Bearer {secret}')
        return client


# --------------------------------------------------------------------------
# Émission et secret
# --------------------------------------------------------------------------
class EmissionTests(ApiPubliqueTestCase):
    def test_secret_affiche_une_seule_fois(self):
        reponse = self.client.post(self.CLES, {'name': 'Zapier', 'scope': 'read'},
                                   format='json')
        self.assertEqual(reponse.status_code, 201)
        secret = reponse.data['secret']
        self.assertTrue(secret.startswith('mzn_live_'))

        relecture = self.client.get(f"{self.CLES}{reponse.data['id']}/")
        self.assertNotIn('secret', relecture.data)

    def test_secret_nest_pas_stocke_en_clair(self):
        """Une fuite de la base ne doit pas être une fuite des intégrations."""
        cle, secret = self._cle()
        self.assertNotIn(secret, json.dumps(ApiKeySerialized(cle)))
        self.assertEqual(cle.secret_hash, hash_secret(secret.split('.', 1)[1]))

    def test_titulaire_hors_societe_refuse(self):
        reponse = self.client.post(
            self.CLES, {'name': 'Fuite', 'user': self.other_user.id}, format='json',
        )
        self.assertEqual(reponse.status_code, 400)

    def test_section_inconnue_refusee(self):
        reponse = self.client.post(
            self.CLES, {'name': 'K', 'allowed_modules': ['comptabilite']}, format='json',
        )
        self.assertEqual(reponse.status_code, 400)

    def test_suppression_revoque_sans_effacer(self):
        """La trace de ce qui a existé est ce qui permet d'enquêter après coup."""
        cle, _ = self._cle()
        reponse = self.client.delete(f'{self.CLES}{cle.id}/')
        self.assertEqual(reponse.status_code, 204)
        cle.refresh_from_db()
        self.assertIsNotNone(cle.revoked_at)
        self.assertFalse(cle.is_active)


def ApiKeySerialized(cle):
    from apps.publicapi.serializers import ApiKeySerializer

    return ApiKeySerializer(cle).data


# --------------------------------------------------------------------------
# Authentification
# --------------------------------------------------------------------------
class AuthentificationTests(ApiPubliqueTestCase):
    def test_cle_valide_donne_acces_a_sa_societe(self):
        _, secret = self._cle()
        reponse = self._client_cle(secret).get('/api/v1/contacts/')
        self.assertEqual(reponse.status_code, 200)

    def test_mauvais_secret_refuse(self):
        cle, secret = self._cle()
        faux = f"{secret.rsplit('.', 1)[0]}.mauvais"
        self.assertEqual(self._client_cle(faux).get('/api/v1/contacts/').status_code, 401)

    def test_cle_inconnue_et_mauvais_secret_donnent_le_meme_message(self):
        """Distinguer les deux dirait à un attaquant quels identifiants existent."""
        _, secret = self._cle()
        faux_secret = self._client_cle(f"{secret.rsplit('.', 1)[0]}.mauvais")
        inconnue = self._client_cle('mzn_live_000000000000.peu-importe')
        a = faux_secret.get('/api/v1/contacts/')
        b = inconnue.get('/api/v1/contacts/')
        self.assertEqual(a.status_code, 401)
        self.assertEqual(str(a.data['detail']), str(b.data['detail']))

    def test_cle_revoquee_refusee(self):
        cle, secret = self._cle()
        cle.revoke()
        self.assertEqual(self._client_cle(secret).get('/api/v1/contacts/').status_code, 401)

    def test_cle_expiree_refusee(self):
        cle, secret = self._cle(expires_at=timezone.now() - timedelta(minutes=1))
        self.assertEqual(self._client_cle(secret).get('/api/v1/contacts/').status_code, 401)

    def test_cle_meurt_avec_lacces_de_son_titulaire(self):
        """
        Le titulaire quitte la société : sa clé doit tomber avec lui. Une clé
        qui survit à son porteur est un accès que plus personne ne rattache à
        quelqu'un.
        """
        porteur = make_admin(self.company, 'porteur')
        _, secret = self._cle(user=porteur)
        client = self._client_cle(secret)
        self.assertEqual(client.get('/api/v1/contacts/').status_code, 200)

        UserCompanyRole.objects.filter(user=porteur, company=self.company).update(
            is_active=False,
        )
        self.assertEqual(client.get('/api/v1/contacts/').status_code, 401)

    def test_compte_desactive_refuse(self):
        porteur = make_admin(self.company, 'parti')
        _, secret = self._cle(user=porteur)
        porteur.is_active = False
        porteur.save(update_fields=['is_active'])
        self.assertEqual(self._client_cle(secret).get('/api/v1/contacts/').status_code, 401)

    def test_entete_x_api_key_acceptee(self):
        _, secret = self._cle()
        client = APIClient()
        client.credentials(HTTP_X_API_KEY=secret)
        self.assertEqual(client.get('/api/v1/contacts/').status_code, 200)


# --------------------------------------------------------------------------
# Portée
# --------------------------------------------------------------------------
class PorteeTests(ApiPubliqueTestCase):
    def test_lecture_seule_refuse_lecriture(self):
        _, secret = self._cle(scope='read')
        client = self._client_cle(secret)
        self.assertEqual(client.get('/api/v1/contacts/').status_code, 200)
        reponse = client.post('/api/v1/contacts/', {'name': 'Nouveau'}, format='json')
        self.assertEqual(reponse.status_code, 403)

    def test_ecriture_autorisee_avec_la_bonne_portee(self):
        _, secret = self._cle(scope='write')
        reponse = self._client_cle(secret).post(
            '/api/v1/contacts/', {'name': 'Nouveau'}, format='json',
        )
        self.assertEqual(reponse.status_code, 201)

    def test_sections_restreintes(self):
        _, secret = self._cle(allowed_modules=['contacts'])
        client = self._client_cle(secret)
        self.assertEqual(client.get('/api/v1/contacts/').status_code, 200)
        self.assertEqual(client.get('/api/v1/billing/invoices/').status_code, 403)

    def test_cle_nelargit_jamais_les_droits_de_son_titulaire(self):
        """
        Le titulaire est cantonné aux contacts ; la clé demande toutes les
        sections. C'est le titulaire qui gagne — sinon une clé serait un moyen
        de s'accorder des droits qu'on n'a pas.
        """
        limite = make_admin(self.company, 'limite')
        UserCompanyRole.objects.filter(user=limite, company=self.company).update(
            role='agent', allowed_modules=['contacts'],
        )
        _, secret = self._cle(user=limite, allowed_modules=['contacts', 'billing'])
        client = self._client_cle(secret)
        self.assertEqual(client.get('/api/v1/contacts/').status_code, 200)
        self.assertEqual(client.get('/api/v1/billing/invoices/').status_code, 403)

    def test_isolation_entre_societes(self):
        from apps.contacts.models import Contact

        etranger = Contact.objects.create(company=self.other_company, name='Client B')
        _, secret = self._cle()
        reponse = self._client_cle(secret).get(f'/api/v1/contacts/{etranger.id}/')
        self.assertEqual(reponse.status_code, 404)


# --------------------------------------------------------------------------
# Webhooks : signature et livraison
# --------------------------------------------------------------------------
class WebhookTests(ApiPubliqueTestCase):
    def _endpoint(self, **extra):
        champs = {
            'company': self.company, 'name': 'Chez le client',
            'url': 'https://exemple.test/hook', 'secret': 'secret-de-test',
            'events': ['invoice.validated'],
        }
        champs.update(extra)
        return WebhookEndpoint.objects.create(**champs)

    def _envoi(self, endpoint, **extra):
        return WebhookDelivery.objects.create(
            endpoint=endpoint, event='invoice.validated',
            payload={'id': 1}, **extra,
        )

    def test_signature_couvre_lhorodatage(self):
        """Sans horodatage signé, un envoi capté se rejouerait indéfiniment."""
        a = sign('s', 1000, '{}')
        b = sign('s', 2000, '{}')
        self.assertNotEqual(a, b)
        self.assertTrue(a.startswith('t=1000,v1='))

    @patch('apps.publicapi.tasks.requests.post')
    def test_livraison_reussie(self, poste):
        poste.return_value.status_code = 200
        poste.return_value.text = 'ok'
        envoi = self._envoi(self._endpoint())
        deliver_webhook(envoi.id)
        envoi.refresh_from_db()
        self.assertEqual(envoi.status, 'succeeded')
        self.assertIsNotNone(envoi.delivered_at)

        entetes = poste.call_args.kwargs['headers']
        self.assertIn('X-Mizan-Signature', entetes)
        self.assertEqual(entetes['X-Mizan-Event'], 'invoice.validated')

    @patch('apps.publicapi.tasks.deliver_webhook.apply_async')
    @patch('apps.publicapi.tasks.requests.post')
    def test_echec_reprogramme_avec_attente_croissante(self, poste, replanifie):
        poste.return_value.status_code = 500
        poste.return_value.text = 'boom'
        envoi = self._envoi(self._endpoint())
        deliver_webhook(envoi.id)
        envoi.refresh_from_db()
        self.assertEqual(envoi.status, 'pending')
        self.assertEqual(envoi.attempts, 1)
        self.assertEqual(replanifie.call_args.kwargs['countdown'], BACKOFF[0])

    @patch('apps.publicapi.tasks.requests.post')
    def test_abandon_apres_le_dernier_essai(self, poste):
        poste.return_value.status_code = 500
        poste.return_value.text = ''
        endpoint = self._endpoint()
        envoi = self._envoi(endpoint, attempts=MAX_ATTEMPTS - 1)
        deliver_webhook(envoi.id)
        envoi.refresh_from_db()
        self.assertEqual(envoi.status, 'failed')
        endpoint.refresh_from_db()
        self.assertEqual(endpoint.consecutive_failures, 1)

    @patch('apps.publicapi.tasks.requests.post')
    def test_url_morte_finit_suspendue(self, poste):
        """Marteler une URL morte finit par faire blacklister l'expéditeur."""
        poste.return_value.status_code = 500
        poste.return_value.text = ''
        endpoint = self._endpoint(consecutive_failures=SEUIL_DESACTIVATION - 1)
        envoi = self._envoi(endpoint, attempts=MAX_ATTEMPTS - 1)
        deliver_webhook(envoi.id)
        endpoint.refresh_from_db()
        self.assertFalse(endpoint.is_active)
        self.assertIn('échecs consécutifs', endpoint.disabled_reason)

    @patch('apps.publicapi.tasks.requests.post')
    def test_une_reussite_efface_le_compteur(self, poste):
        poste.return_value.status_code = 200
        poste.return_value.text = 'ok'
        endpoint = self._endpoint(consecutive_failures=3)
        deliver_webhook(self._envoi(endpoint).id)
        endpoint.refresh_from_db()
        self.assertEqual(endpoint.consecutive_failures, 0)

    @patch('apps.publicapi.tasks.requests.post')
    def test_reponse_volumineuse_tronquee(self, poste):
        poste.return_value.status_code = 500
        poste.return_value.text = 'x' * 50000
        envoi = self._envoi(self._endpoint(), attempts=MAX_ATTEMPTS - 1)
        deliver_webhook(envoi.id)
        envoi.refresh_from_db()
        self.assertLessEqual(len(envoi.response_body), 1000)

    def test_endpoint_inactif_nest_pas_appele(self):
        endpoint = self._endpoint(is_active=False)
        envoi = self._envoi(endpoint)
        with patch('apps.publicapi.tasks.requests.post') as poste:
            deliver_webhook(envoi.id)
            poste.assert_not_called()


# --------------------------------------------------------------------------
# Émission des événements
# --------------------------------------------------------------------------
class EvenementTests(ApiPubliqueTestCase):
    def test_catalogue_explicite(self):
        cles = {e['key'] for e in events.catalogue()}
        self.assertIn('invoice.validated', cles)
        self.assertIn('contact.created', cles)

    @patch('apps.publicapi.tasks.deliver_webhook.delay')
    def test_creation_de_contact_publiee(self, envoyer):
        from apps.contacts.models import Contact

        WebhookEndpoint.objects.create(
            company=self.company, name='H', url='https://exemple.test/h',
            secret='s', events=['contact.created'],
        )
        Contact.objects.create(company=self.company, name='Nouveau client')
        self.assertEqual(
            WebhookDelivery.objects.filter(event='contact.created').count(), 1,
        )
        envoyer.assert_called_once()

    @patch('apps.publicapi.tasks.deliver_webhook.delay')
    def test_abonnement_a_un_autre_evenement_ne_recoit_rien(self, envoyer):
        from apps.contacts.models import Contact

        WebhookEndpoint.objects.create(
            company=self.company, name='H', url='https://exemple.test/h',
            secret='s', events=['invoice.paid'],
        )
        Contact.objects.create(company=self.company, name='Nouveau client')
        self.assertFalse(WebhookDelivery.objects.exists())

    @patch('apps.publicapi.tasks.deliver_webhook.delay')
    def test_correspondance_exacte_des_noms(self, envoyer):
        """
        ``events__contains`` en JSON accepte une sous-chaîne : sans
        revérification, « invoice.paid » partirait à un abonné de
        « invoice.paid_late ».
        """
        from apps.contacts.models import Contact

        WebhookEndpoint.objects.create(
            company=self.company, name='H', url='https://exemple.test/h',
            secret='s', events=['contact.created_at_night'],
        )
        Contact.objects.create(company=self.company, name='X')
        self.assertFalse(WebhookDelivery.objects.exists())

    @patch('apps.publicapi.tasks.deliver_webhook.delay')
    def test_evenement_cloisonne_par_societe(self, envoyer):
        from apps.contacts.models import Contact

        WebhookEndpoint.objects.create(
            company=self.other_company, name='H', url='https://exemple.test/h',
            secret='s', events=['contact.created'],
        )
        Contact.objects.create(company=self.company, name='Chez nous')
        self.assertFalse(WebhookDelivery.objects.exists())

    @patch('apps.publicapi.events.emit', side_effect=RuntimeError('boom'))
    def test_panne_de_publication_ne_bloque_pas_le_metier(self, _emit):
        """Une URL cassée chez un client ne doit pas empêcher de créer un contact."""
        from apps.contacts.models import Contact

        contact = Contact.objects.create(company=self.company, name='Malgré tout')
        self.assertIsNotNone(contact.pk)


# --------------------------------------------------------------------------
# Administration
# --------------------------------------------------------------------------
class AdministrationTests(ApiPubliqueTestCase):
    def test_secret_du_webhook_affiche_une_seule_fois(self):
        reponse = self.client.post(self.WEBHOOKS, {
            'name': 'Chez le client', 'url': 'https://exemple.test/h',
            'events': ['invoice.validated'],
        }, format='json')
        self.assertEqual(reponse.status_code, 201)
        self.assertTrue(reponse.data['secret'])

        relecture = self.client.get(f"{self.WEBHOOKS}{reponse.data['id']}/")
        self.assertNotIn('secret', relecture.data)

    def test_evenement_inconnu_refuse(self):
        reponse = self.client.post(self.WEBHOOKS, {
            'name': 'H', 'url': 'https://exemple.test/h', 'events': ['tout'],
        }, format='json')
        self.assertEqual(reponse.status_code, 400)

    def test_journal_cloisonne_par_societe(self):
        etranger = WebhookEndpoint.objects.create(
            company=self.other_company, name='H', url='https://exemple.test/h',
            secret='s', events=['invoice.paid'],
        )
        WebhookDelivery.objects.create(endpoint=etranger, event='invoice.paid', payload={})
        reponse = self.client.get(self.LIVRAISONS)
        self.assertEqual(len(self._results(reponse.data)), 0)

    def test_administration_reservee_aux_gestionnaires_de_comptes(self):
        """Une clé d'API est un accès permanent, au même titre qu'un compte."""
        simple = make_admin(self.company, 'simple')
        UserCompanyRole.objects.filter(user=simple, company=self.company).update(
            role='agent', can_manage_users=False,
        )
        client = APIClient()
        client.force_authenticate(simple)
        client.credentials(HTTP_X_COMPANY_ID=str(self.company.id))
        self.assertEqual(client.get(self.CLES).status_code, 403)

    def test_reactivation_dun_webhook_suspendu(self):
        endpoint = WebhookEndpoint.objects.create(
            company=self.company, name='H', url='https://exemple.test/h',
            secret='s', events=['invoice.paid'], is_active=False,
            consecutive_failures=25, disabled_reason='Suspendu.',
        )
        reponse = self.client.post(f'{self.WEBHOOKS}{endpoint.id}/reactivate/')
        self.assertEqual(reponse.status_code, 200)
        endpoint.refresh_from_db()
        self.assertTrue(endpoint.is_active)
        self.assertEqual(endpoint.consecutive_failures, 0)
