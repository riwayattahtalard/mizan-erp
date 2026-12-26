from django.db import migrations

from apps.articles.defaults import DEFAULT_UNITS


def seed_units(apps, schema_editor):
    """Crée les unités par défaut manquantes pour chaque société existante."""
    Company = apps.get_model('companies', 'Company')
    Unit = apps.get_model('articles', 'Unit')
    for company in Company.objects.all():
        for unit in DEFAULT_UNITS:
            Unit.objects.get_or_create(
                name=unit['name'],
                company=company,
                defaults={'category': unit['category'], 'type': unit['type']},
            )


def noop(apps, schema_editor):
    # Pas de suppression au rollback : on ne peut pas distinguer les unités
    # par défaut de celles éventuellement modifiées/utilisées par l'utilisateur.
    pass


class Migration(migrations.Migration):

    dependencies = [
        ('articles', '0003_alter_accountingaccount_account_type'),
        ('companies', '0001_initial'),
    ]

    operations = [
        migrations.RunPython(seed_units, noop),
    ]
