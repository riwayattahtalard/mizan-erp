# backend/apps/users/migrations/0008_...py
"""
Chiffre le jeton d'invitation utilisateur.

Ce jeton crée un compte dans une société : il vaut mot de passe. L'index posé
sur la colonne en clair disparaît au profit de celui du blind index.

⚠ En production : ``VACUUM FULL user_invitations;`` après application.
"""
import apps.core.fields
from django.db import migrations

from apps.core.crypto_ops import backfill_historical

FIELDS = ['token', 'token_bidx']


def encrypt_tokens(apps, schema_editor):
    backfill_historical(apps, 'users', 'UserInvitation', FIELDS)


def noop(apps, schema_editor):
    """L'AlterField inverse suffit au retour arrière."""


class Migration(migrations.Migration):

    dependencies = [
        ('users', '0007_user_city_user_region'),
    ]

    operations = [
        migrations.RemoveIndex(
            model_name='userinvitation',
            name='user_invita_token_59cb54_idx',
        ),
        migrations.AddField(
            model_name='userinvitation',
            name='token_bidx',
            field=apps.core.fields.BlindIndexField(
                blank=True, db_index=False, default='', editable=False,
                max_length=32, source='token'),
        ),
        migrations.AlterField(
            model_name='userinvitation',
            name='token',
            field=apps.core.fields.EncryptedCharField(max_length=100),
        ),
        migrations.RunPython(encrypt_tokens, noop),
        migrations.AlterField(
            model_name='userinvitation',
            name='token_bidx',
            field=apps.core.fields.BlindIndexField(
                blank=True, default='', editable=False,
                max_length=32, source='token', unique=True, db_index=False),
        ),
    ]
