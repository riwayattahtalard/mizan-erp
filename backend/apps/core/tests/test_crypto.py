# backend/apps/core/tests/test_crypto.py
"""
Socle de chiffrement : enveloppe, rotation de clé, blind index, et le contrôle
qui compte vraiment — la valeur en clair ne doit plus exister dans la base.
"""
import base64
import json

from django.test import SimpleTestCase, override_settings

from apps.core import crypto


KEY_1 = base64.b64encode(b'1' * 32).decode()
KEY_2 = base64.b64encode(b'2' * 32).decode()
TWO_KEYS = json.dumps({'1': KEY_1, '2': KEY_2})


@override_settings(DATA_ENCRYPTION_KEYS=json.dumps({'1': KEY_1}),
                   DATA_ENCRYPTION_ACTIVE_VERSION=1,
                   BLIND_INDEX_PEPPER=base64.b64encode(b'p' * 32).decode())
class EnvelopeTests(SimpleTestCase):

    def test_round_trip(self):
        token = crypto.encrypt('12345678', 'hr_employees.cin')
        self.assertEqual(crypto.decrypt(token, 'hr_employees.cin'), '12345678')

    def test_ciphertext_hides_the_plaintext(self):
        token = crypto.encrypt('s3cr3t-smtp', 'companies.email_settings')
        self.assertNotIn('s3cr3t-smtp', token)

    def test_two_encryptions_differ(self):
        """Nonce aléatoire : deux chiffrés du même clair ne se ressemblent pas.

        Sans cela, un dump révélerait quels salariés partagent un même salaire.
        """
        first = crypto.encrypt('même valeur', 'a.b')
        second = crypto.encrypt('même valeur', 'a.b')
        self.assertNotEqual(first, second)

    def test_version_is_carried_by_the_envelope(self):
        self.assertTrue(crypto.encrypt('x', 'a.b').startswith('v1:'))

    def test_a_ciphertext_moved_to_another_column_is_refused(self):
        """L'AAD lie le chiffré à sa colonne : pas de recopie d'une colonne à l'autre."""
        token = crypto.encrypt('12345678', 'hr_employees.cin')
        with self.assertRaises(crypto.DecryptionError):
            crypto.decrypt(token, 'contacts.cin_number')

    def test_a_tampered_ciphertext_is_refused(self):
        token = crypto.encrypt('1000.000', 'hr_payslips.net_salary')
        tampered = token[:-4] + ('AAAA' if not token.endswith('AAAA') else 'BBBB')
        with self.assertRaises(crypto.DecryptionError):
            crypto.decrypt(tampered, 'hr_payslips.net_salary')

    def test_plaintext_passes_through_untouched(self):
        """Indispensable pendant la bascule : la colonne est mi-clair mi-chiffrée."""
        self.assertEqual(crypto.decrypt('encore en clair', 'a.b'), 'encore en clair')

    def test_none_and_empty_are_preserved(self):
        self.assertIsNone(crypto.encrypt(None, 'a.b'))
        self.assertIsNone(crypto.decrypt(None, 'a.b'))

    def test_is_encrypted_does_not_mistake_ordinary_text(self):
        for value in ('v', 'v:', 'version:1', 'vX:abc', '', 'valeur normale'):
            self.assertFalse(crypto.is_encrypted(value), value)


class RotationTests(SimpleTestCase):

    def test_an_old_version_stays_readable_after_rotation(self):
        with override_settings(DATA_ENCRYPTION_KEYS=json.dumps({'1': KEY_1}),
                               DATA_ENCRYPTION_ACTIVE_VERSION=1):
            old = crypto.encrypt('valeur historique', 'a.b')

        with override_settings(DATA_ENCRYPTION_KEYS=TWO_KEYS,
                               DATA_ENCRYPTION_ACTIVE_VERSION=2):
            self.assertEqual(crypto.decrypt(old, 'a.b'), 'valeur historique')
            self.assertTrue(crypto.needs_rotation(old))
            fresh = crypto.encrypt('valeur historique', 'a.b')
            self.assertTrue(fresh.startswith('v2:'))
            self.assertFalse(crypto.needs_rotation(fresh))

    def test_removing_a_key_too_early_is_loud(self):
        """Le pire scénario : une clé retirée avant la fin de la rotation."""
        with override_settings(DATA_ENCRYPTION_KEYS=json.dumps({'1': KEY_1}),
                               DATA_ENCRYPTION_ACTIVE_VERSION=1):
            old = crypto.encrypt('donnée', 'a.b')

        with override_settings(DATA_ENCRYPTION_KEYS=json.dumps({'2': KEY_2}),
                               DATA_ENCRYPTION_ACTIVE_VERSION=2):
            with self.assertRaises(crypto.DecryptionError):
                crypto.decrypt(old, 'a.b')


class KeyConfigurationTests(SimpleTestCase):

    @override_settings(DATA_ENCRYPTION_KEYS='pas du json', DEBUG=False, TESTING=False)
    def test_malformed_configuration_is_rejected(self):
        with self.assertRaises(crypto.EncryptionNotConfigured):
            crypto.load_keys()

    @override_settings(DATA_ENCRYPTION_KEYS=json.dumps({'1': base64.b64encode(b'court').decode()}),
                       DEBUG=False, TESTING=False)
    def test_a_short_key_is_rejected(self):
        with self.assertRaises(crypto.EncryptionNotConfigured):
            crypto.load_keys()

    @override_settings(DATA_ENCRYPTION_KEYS='', DEBUG=False, TESTING=False)
    def test_production_refuses_the_development_fallback(self):
        with self.assertRaises(crypto.EncryptionNotConfigured):
            crypto.load_keys()

    @override_settings(DATA_ENCRYPTION_KEYS='', DEBUG=True)
    def test_development_falls_back_so_the_project_runs_unconfigured(self):
        self.assertEqual(len(crypto.load_keys()[1]), 32)

    @override_settings(DATA_ENCRYPTION_KEYS=json.dumps({'1': KEY_1}),
                       DATA_ENCRYPTION_ACTIVE_VERSION=9)
    def test_an_active_version_without_key_is_rejected(self):
        with self.assertRaises(crypto.EncryptionNotConfigured):
            crypto.active_version()

    def test_generated_keys_are_usable(self):
        with override_settings(DATA_ENCRYPTION_KEYS=json.dumps({'1': crypto.generate_key()}),
                               DATA_ENCRYPTION_ACTIVE_VERSION=1):
            self.assertEqual(crypto.decrypt(crypto.encrypt('ok', 'a.b'), 'a.b'), 'ok')


@override_settings(BLIND_INDEX_PEPPER=base64.b64encode(b'p' * 32).decode())
class BlindIndexTests(SimpleTestCase):

    def test_same_value_gives_same_index(self):
        self.assertEqual(crypto.blind_index('12345678'), crypto.blind_index('12345678'))

    def test_normalisation_ignores_case_and_spaces(self):
        self.assertEqual(crypto.blind_index('  Ali@Exemple.TN '),
                         crypto.blind_index('ali@exemple.tn'))

    def test_different_values_give_different_indexes(self):
        self.assertNotEqual(crypto.blind_index('12345678'), crypto.blind_index('12345679'))

    def test_index_does_not_contain_the_value(self):
        self.assertNotIn('12345678', crypto.blind_index('12345678'))

    def test_empty_stays_empty(self):
        self.assertEqual(crypto.blind_index(''), '')
        self.assertEqual(crypto.blind_index(None), '')

    def test_the_pepper_changes_everything(self):
        reference = crypto.blind_index('12345678')
        with override_settings(BLIND_INDEX_PEPPER=base64.b64encode(b'q' * 32).decode()):
            self.assertNotEqual(crypto.blind_index('12345678'), reference)

    @override_settings(BLIND_INDEX_PEPPER='', DEBUG=False, TESTING=False)
    def test_production_requires_a_pepper(self):
        with self.assertRaises(crypto.EncryptionNotConfigured):
            crypto.blind_index('12345678')
