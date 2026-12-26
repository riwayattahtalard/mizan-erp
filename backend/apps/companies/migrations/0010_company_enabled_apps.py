from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('companies', '0009_company_sms_settings'),
    ]

    operations = [
        # null = toutes les apps : les sociétés existantes gardent l'accès
        # complet (agent + web) sans intervention. Voir apps.companies.entitlements.
        migrations.AddField(
            model_name='company',
            name='enabled_apps',
            field=models.JSONField(blank=True, default=None, null=True),
        ),
    ]
