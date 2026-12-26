# backend/apps/contacts/migrations/0009_...py
"""
Chiffre le jeton du portail client et lui ajoute son blind index.

Ce jeton vaut mot de passe : le lien /portal/<jeton> ouvre tout le dossier de
facturation du contact. Il reste réversible car apps.billing.services
reconstruit le lien à chaque envoi de facture.

L'unicité migre du jeton (désormais chiffré, donc différent à chaque écriture)
vers son empreinte, et n'est posée qu'après le calcul des empreintes.

⚠ En production : ``VACUUM FULL contacts;`` après application.
"""
import apps.core.fields
from django.db import migrations

from apps.core.crypto_ops import backfill_historical

FIELDS = ['portal_token', 'portal_token_bidx']


def encrypt_tokens(apps, schema_editor):
    backfill_historical(apps, 'contacts', 'Contact', FIELDS)


def noop(apps, schema_editor):
    """Retour arrière : le champ tolère la lecture d'un chiffré, rien à défaire
    ici. La colonne redevient un CharField par l'AlterField inverse."""


class Migration(migrations.Migration):

    dependencies = [
        ('contacts', '0008_contact_geo_source_contact_geo_updated_at_and_more'),
    ]

    operations = [
        # 1. L'empreinte, sans contrainte d'unicité : les lignes existantes
        #    partagent encore la valeur par défaut.
        migrations.AddField(
            model_name='contact',
            name='portal_token_bidx',
            field=apps.core.fields.BlindIndexField(
                blank=True, db_index=False, default=None, editable=False,
                max_length=32, null=True, source='portal_token'),
        ),
        # 2. Le jeton devient chiffré.
        migrations.AlterField(
            model_name='contact',
            name='portal_token',
            field=apps.core.fields.EncryptedCharField(blank=True, max_length=64, null=True),
        ),
        # 3. Chiffrement des lignes existantes et calcul des empreintes.
        migrations.RunPython(encrypt_tokens, noop),
        # 4. Unicité, une fois les empreintes en place.
        migrations.AlterField(
            model_name='contact',
            name='portal_token_bidx',
            field=apps.core.fields.BlindIndexField(
                blank=True, default=None, editable=False,
                max_length=32, null=True, source='portal_token', unique=True, db_index=False),
        ),
    ]
