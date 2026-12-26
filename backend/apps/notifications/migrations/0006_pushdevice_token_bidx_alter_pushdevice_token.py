# backend/apps/notifications/migrations/0006_...py
"""
Chiffre le jeton push des appareils mobiles.

Ce jeton permet d'ENVOYER une notification sur le téléphone d'un salarié : dans
un dump volé, il donnerait de quoi pousser un message crédible à toute la
flotte. Réversible, puisqu'il faut le transmettre au service push.

L'unicité passe du jeton à son empreinte, posée après le calcul.

⚠ En production : ``VACUUM FULL push_devices;`` après application.
"""
import apps.core.fields
from django.db import migrations

from apps.core.crypto_ops import backfill_historical

FIELDS = ['token', 'token_bidx']


def encrypt_tokens(apps, schema_editor):
    backfill_historical(apps, 'notifications', 'PushDevice', FIELDS)


def noop(apps, schema_editor):
    """L'AlterField inverse suffit au retour arrière."""


class Migration(migrations.Migration):

    dependencies = [
        ('notifications', '0005_alter_notification_notification_type_and_more'),
    ]

    operations = [
        migrations.AddField(
            model_name='pushdevice',
            name='token_bidx',
            field=apps.core.fields.BlindIndexField(
                blank=True, db_index=False, default='', editable=False,
                max_length=32, source='token'),
        ),
        migrations.AlterField(
            model_name='pushdevice',
            name='token',
            field=apps.core.fields.EncryptedCharField(
                help_text='Jeton Expo (ExponentPushToken[...])', max_length=255),
        ),
        migrations.RunPython(encrypt_tokens, noop),
        # Unicité seulement maintenant : appliquée à l'étape précédente, elle
        # aurait buté sur les empreintes vides des lignes existantes.
        migrations.AlterField(
            model_name='pushdevice',
            name='token_bidx',
            field=apps.core.fields.BlindIndexField(
                blank=True, default='', editable=False,
                max_length=32, source='token', unique=True, db_index=False),
        ),
    ]
