# backend/apps/companies/migrations/0016_encrypt_company_secrets.py
"""
Chiffre les réglages qui portent des identifiants : mot de passe SMTP, clé API
de la passerelle de paiement, URL SMS porteuse d'une clé, webhooks.

Le changement de type (jsonb -> text) est suivi d'un passage de chiffrement des
lignes existantes. La lecture d'une valeur encore en clair est tolérée par
``apps.core.crypto`` : la migration est donc rejouable et ne casse rien si elle
est interrompue.

⚠ Après application en production : ``VACUUM FULL companies, company_settings;``
Chiffrer une ligne la réécrit ; l'ancienne version reste physiquement présente
dans le fichier de données (tuple mort) jusqu'au VACUUM FULL. Un ``pg_dump``
n'exporte que les lignes vivantes et sera propre, mais quiconque lit le disque
— carte SD volée, image du volume, copie du répertoire de données — y retrouve
le clair. C'est exactement le scénario contre lequel on chiffre.
"""
import json

import apps.core.fields
from django.db import migrations

COMPANY_FIELDS = ['email_settings', 'payment_settings', 'sms_settings']
SETTINGS_FIELDS = ['slack_webhook_url', 'teams_webhook_url', 'webhook_endpoints']


def encrypt_existing(apps, schema_editor):
    """Réécrit chaque ligne : le champ chiffre à l'enregistrement."""
    Company = apps.get_model('companies', 'Company')
    for company in Company.objects.all().iterator():
        company.save(update_fields=COMPANY_FIELDS)

    CompanySettings = apps.get_model('companies', 'CompanySettings')
    for row in CompanySettings.objects.all().iterator():
        row.save(update_fields=SETTINGS_FIELDS)


def decrypt_existing(apps, schema_editor):
    """Remet les valeurs en clair pour permettre le retour arrière.

    Passe par du SQL brut : l'ORM rechiffrerait à l'enregistrement puisque le
    modèle historique porte encore les champs chiffrés.
    """
    Company = apps.get_model('companies', 'Company')
    CompanySettings = apps.get_model('companies', 'CompanySettings')
    cursor = schema_editor.connection.cursor()

    for row in Company.objects.all().iterator():
        values = [json.dumps(getattr(row, name)) for name in COMPANY_FIELDS]
        assignments = ', '.join(f'{name} = %s' for name in COMPANY_FIELDS)
        cursor.execute(f'UPDATE companies SET {assignments} WHERE id = %s',
                       values + [row.pk])

    for row in CompanySettings.objects.all().iterator():
        values = [
            getattr(row, 'slack_webhook_url') or '',
            getattr(row, 'teams_webhook_url') or '',
            json.dumps(getattr(row, 'webhook_endpoints')),
        ]
        assignments = ', '.join(f'{name} = %s' for name in SETTINGS_FIELDS)
        cursor.execute(f'UPDATE company_settings SET {assignments} WHERE id = %s',
                       values + [row.pk])


class Migration(migrations.Migration):

    dependencies = [
        ('companies', '0015_company_corporate_tax_rate'),
    ]

    operations = [
        migrations.AlterField(
            model_name='company',
            name='email_settings',
            field=apps.core.fields.EncryptedJSONField(blank=True, default=dict),
        ),
        migrations.AlterField(
            model_name='company',
            name='payment_settings',
            field=apps.core.fields.EncryptedJSONField(blank=True, default=dict),
        ),
        migrations.AlterField(
            model_name='company',
            name='sms_settings',
            field=apps.core.fields.EncryptedJSONField(blank=True, default=dict),
        ),
        migrations.AlterField(
            model_name='companysettings',
            name='slack_webhook_url',
            field=apps.core.fields.EncryptedTextField(blank=True, default=''),
        ),
        migrations.AlterField(
            model_name='companysettings',
            name='teams_webhook_url',
            field=apps.core.fields.EncryptedTextField(blank=True, default=''),
        ),
        migrations.AlterField(
            model_name='companysettings',
            name='webhook_endpoints',
            field=apps.core.fields.EncryptedJSONField(blank=True, default=list),
        ),
        migrations.RunPython(encrypt_existing, decrypt_existing),
    ]
