# backend/apps/companies/tests_secrets.py
"""
Les identifiants de passerelles (SMTP, Konnect/Paymee, SMS) ne
doivent jamais sortir de l'API en clair, et un aller-retour du formulaire ne
doit jamais les écraser par leur masque.
"""
from django.db import connection

from apps.companies.models import Company
from apps.companies.secrets import MASK
from apps.core import crypto
from apps.core.tests.crud_base import CompanyAPITestCase
from apps.users.models import User, UserCompanyRole


SMTP = {'method': 'smtp', 'smtp_host': 'smtp.exemple.tn', 'smtp_port': 587,
        'smtp_user': 'facturation@exemple.tn', 'smtp_password': 's3cr3t-smtp'}
KONNECT = {'gateway': 'konnect', 'api_key': 'kk-live-0001', 'wallet_id': 'w-42'}
SMS = {'enabled': True, 'method': 'GET',
       'url': 'https://api.exemple.tn/send?key=SMSKEY&to={phone}&msg={message}'}


class CompanySecretMaskingTests(CompanyAPITestCase):

    def setUp(self):
        super().setUp()
        self.company.email_settings = dict(SMTP)
        self.company.payment_settings = dict(KONNECT)
        self.company.sms_settings = dict(SMS)
        self.company.save(update_fields=['email_settings', 'payment_settings', 'sms_settings'])
        self.url = f'/api/v1/companies/{self.company.id}/'

    # ---- Lecture --------------------------------------------------------

    def test_admin_sees_a_mask_never_the_secret(self):
        data = self.client.get(self.url).data
        self.assertEqual(data['email_settings']['smtp_password'], MASK)
        self.assertEqual(data['payment_settings']['api_key'], MASK)
        self.assertEqual(data['sms_settings']['url'], MASK)
        # Le reste de la configuration reste lisible : c'est ce qui permet à
        # l'écran de réglages de fonctionner.
        self.assertEqual(data['email_settings']['smtp_host'], 'smtp.exemple.tn')
        self.assertEqual(data['payment_settings']['gateway'], 'konnect')

    def test_mask_is_flagged_as_configured(self):
        data = self.client.get(self.url).data
        self.assertTrue(data['email_settings']['smtp_password_set'])
        self.assertTrue(data['payment_settings']['api_key_set'])

    def test_unset_secret_is_not_flagged(self):
        self.company.payment_settings = {'gateway': 'none'}
        self.company.save(update_fields=['payment_settings'])
        data = self.client.get(self.url).data
        self.assertFalse(data['payment_settings']['api_key_set'])
        self.assertNotEqual(data['payment_settings'].get('api_key'), MASK)

    def test_secret_never_appears_in_the_raw_payload(self):
        """Le test qui compte : la chaîne secrète est absente du corps entier."""
        body = self.client.get(self.url).content.decode()
        for secret in ('s3cr3t-smtp', 'kk-live-0001', 'SMSKEY'):
            self.assertNotIn(secret, body)

    def test_list_endpoint_masks_too(self):
        body = self.client.get('/api/v1/companies/').content.decode()
        self.assertNotIn('s3cr3t-smtp', body)

    def test_non_admin_does_not_even_see_the_settings(self):
        member = User.objects.create_user(username='employe', email='e@exemple.tn',
                                          password='pw', default_company=self.company)
        UserCompanyRole.objects.create(user=member, company=self.company,
                                       role='employee', is_active=True)
        self.client.force_authenticate(member)
        data = self.client.get(self.url).data
        self.assertNotIn('email_settings', data)
        self.assertNotIn('payment_settings', data)
        self.assertNotIn('sms_settings', data)

    def test_admin_of_another_company_sees_nothing(self):
        """Le masquage se juge société par société, pas sur la société active."""
        self.client.force_authenticate(self.other_user)
        self.client.credentials(HTTP_X_COMPANY_ID=str(self.other_company.id))
        response = self.client.get(self.url)
        # Soit 404 (hors périmètre), soit sans les réglages : jamais le secret.
        self.assertNotIn('s3cr3t-smtp', response.content.decode())

    # ---- Écriture -------------------------------------------------------

    def test_saving_the_mask_keeps_the_stored_secret(self):
        """Le scénario réel : le formulaire relit puis réenregistre la société."""
        data = self.client.get(self.url).data
        response = self.client.patch(self.url, {
            'email_settings': data['email_settings'],
            'payment_settings': data['payment_settings'],
            'sms_settings': data['sms_settings'],
        }, format='json')
        self.assertEqual(response.status_code, 200, response.content)

        self.company.refresh_from_db()
        self.assertEqual(self.company.email_settings['smtp_password'], 's3cr3t-smtp')
        self.assertEqual(self.company.payment_settings['api_key'], 'kk-live-0001')
        self.assertEqual(self.company.sms_settings['url'], SMS['url'])

    def test_display_flags_are_not_stored(self):
        data = self.client.get(self.url).data
        self.client.patch(self.url, {'email_settings': data['email_settings']}, format='json')
        self.company.refresh_from_db()
        self.assertNotIn('smtp_password_set', self.company.email_settings)

    def test_a_new_secret_replaces_the_old_one(self):
        self.client.patch(self.url, {
            'email_settings': {**SMTP, 'smtp_password': 'nouveau-mdp'},
        }, format='json')
        self.company.refresh_from_db()
        self.assertEqual(self.company.email_settings['smtp_password'], 'nouveau-mdp')

    def test_an_empty_string_clears_the_secret(self):
        self.client.patch(self.url, {
            'payment_settings': {**KONNECT, 'api_key': ''},
        }, format='json')
        self.company.refresh_from_db()
        self.assertEqual(self.company.payment_settings.get('api_key', ''), '')

    def test_a_non_admin_cannot_wipe_the_configuration(self):
        """Il n'a jamais reçu les blobs : les renvoyer vides ne doit rien effacer."""
        member = User.objects.create_user(username='employe2', email='e2@exemple.tn',
                                          password='pw', default_company=self.company)
        UserCompanyRole.objects.create(user=member, company=self.company,
                                       role='employee', is_active=True,
                                       can_manage_company_settings=False)
        self.client.force_authenticate(member)
        self.client.patch(self.url, {'name': 'Renommée', 'email_settings': {}}, format='json')
        self.company.refresh_from_db()
        self.assertEqual(self.company.email_settings.get('smtp_password'), 's3cr3t-smtp')


class StoredCiphertextTests(CompanyAPITestCase):
    """Ce que voit quelqu'un qui lit la base, un dump ou une sauvegarde."""

    def _raw(self, table, column, pk):
        with connection.cursor() as cursor:
            cursor.execute(f'SELECT {column} FROM {table} WHERE id = %s', [pk])
            return str(cursor.fetchone()[0])

    def test_company_settings_are_stored_encrypted(self):
        self.company.email_settings = dict(SMTP)
        self.company.payment_settings = dict(KONNECT)
        self.company.sms_settings = dict(SMS)
        self.company.save()

        for column, secret in (('email_settings', 's3cr3t-smtp'),
                               ('payment_settings', 'kk-live-0001'),
                               ('sms_settings', 'SMSKEY')):
            stored = self._raw('companies', column, self.company.id)
            self.assertNotIn(secret, stored, f'{column} est encore lisible en base')
            self.assertTrue(crypto.is_encrypted(stored), f'{column} n\'est pas chiffré')

    def test_the_application_reads_them_back_unchanged(self):
        self.company.payment_settings = dict(KONNECT)
        self.company.save(update_fields=['payment_settings'])
        reloaded = Company.objects.get(pk=self.company.pk)
        self.assertEqual(reloaded.payment_settings, KONNECT)

    def test_the_gateway_helper_still_works(self):
        """Le déchiffrement doit être transparent pour le code métier."""
        from apps.billing.online_payments import get_payment_settings, is_enabled

        self.company.payment_settings = dict(KONNECT)
        self.company.save(update_fields=['payment_settings'])
        reloaded = Company.objects.get(pk=self.company.pk)
        self.assertEqual(get_payment_settings(reloaded)['api_key'], 'kk-live-0001')
        self.assertTrue(is_enabled(reloaded))

    def test_an_empty_blob_is_not_encrypted_for_nothing(self):
        self.company.payment_settings = {}
        self.company.save(update_fields=['payment_settings'])
        self.assertEqual(Company.objects.get(pk=self.company.pk).payment_settings, {})


class EmailTestEndpointTests(CompanyAPITestCase):
    """``email-test`` sert de relais SMTP : il doit rester aux administrateurs."""

    def test_a_non_admin_is_refused(self):
        member = User.objects.create_user(username='employe3', email='e3@exemple.tn',
                                          password='pw', default_company=self.company)
        UserCompanyRole.objects.create(user=member, company=self.company,
                                       role='employee', is_active=True)
        self.client.force_authenticate(member)
        response = self.client.post(
            f'/api/v1/companies/{self.company.id}/email-test/',
            {'to': 'x@exemple.tn', 'settings': {'method': 'smtp', 'smtp_host': 'evil.tn'}},
            format='json')
        self.assertEqual(response.status_code, 403)
