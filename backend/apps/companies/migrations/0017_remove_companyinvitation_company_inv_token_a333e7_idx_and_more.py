# backend/apps/companies/migrations/0017_...py
"""
Chiffre le jeton d'invitation société.

Ce jeton crée une société et son compte administrateur : il vaut mot de passe.
L'index posé sur la colonne en clair disparaît au profit de celui du blind
index.

⚠ En production : ``VACUUM FULL company_invitations;`` après application.
"""
import apps.core.fields
from django.db import migrations

from apps.core.crypto_ops import backfill_historical

FIELDS = ['token', 'token_bidx']


def encrypt_tokens(apps, schema_editor):
    backfill_historical(apps, 'companies', 'CompanyInvitation', FIELDS)


def noop(apps, schema_editor):
    """L'AlterField inverse suffit au retour arrière."""


class Migration(migrations.Migration):

    dependencies = [
        ('companies', '0016_encrypt_company_secrets'),
    ]

    operations = [
        migrations.RemoveIndex(
            model_name='companyinvitation',
            name='company_inv_token_a333e7_idx',
        ),
        migrations.AddField(
            model_name='companyinvitation',
            name='token_bidx',
            field=apps.core.fields.BlindIndexField(
                blank=True, db_index=False, default='', editable=False,
                max_length=32, source='token'),
        ),
        migrations.AlterField(
            model_name='companyinvitation',
            name='token',
            field=apps.core.fields.EncryptedCharField(max_length=100),
        ),
        migrations.RunPython(encrypt_tokens, noop),
        migrations.AlterField(
            model_name='companyinvitation',
            name='token_bidx',
            field=apps.core.fields.BlindIndexField(
                blank=True, default='', editable=False,
                max_length=32, source='token', unique=True, db_index=False),
        ),
    ]
