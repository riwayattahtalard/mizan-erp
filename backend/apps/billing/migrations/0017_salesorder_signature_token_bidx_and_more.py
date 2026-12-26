# backend/apps/billing/migrations/0017_...py
"""
Chiffre le jeton de signature d'un devis et lui ajoute son blind index.

Qui détient ce jeton peut consulter et signer le devis : il vaut signature.
Réversible, puisque le lien est réaffiché et renvoyé par email.

⚠ En production : ``VACUUM FULL sales_orders;`` après application.
"""
import apps.core.fields
from django.db import migrations

from apps.core.crypto_ops import backfill_historical

FIELDS = ['signature_token', 'signature_token_bidx']


def encrypt_tokens(apps, schema_editor):
    backfill_historical(apps, 'billing', 'SalesOrder', FIELDS)


def noop(apps, schema_editor):
    """Rien à défaire : la lecture d'un chiffré reste possible tant que la clé
    est déclarée, et l'AlterField inverse remet un CharField."""


class Migration(migrations.Migration):

    dependencies = [
        ('billing', '0016_backfill_credited_amount'),
    ]

    operations = [
        migrations.AddField(
            model_name='salesorder',
            name='signature_token_bidx',
            field=apps.core.fields.BlindIndexField(
                blank=True, db_index=True, default='', editable=False,
                max_length=32, source='signature_token'),
        ),
        migrations.AlterField(
            model_name='salesorder',
            name='signature_token',
            field=apps.core.fields.EncryptedCharField(blank=True, default='', max_length=64),
        ),
        # Sans ce passage, les liens de signature déjà envoyés aux clients
        # n'auraient pas d'empreinte et cesseraient de fonctionner.
        migrations.RunPython(encrypt_tokens, noop),
    ]
