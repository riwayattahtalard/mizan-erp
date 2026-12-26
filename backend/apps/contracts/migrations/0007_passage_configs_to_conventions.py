"""
Reprise des calendriers de passages dans les conventions client.

``MonthlyPassageConfig`` portait, pour un client, douze booléens « ce mois-ci
est-il visité ? » et une fréquence mensuelle. ``contacts.Convention`` porte,
pour le même client, douze entiers « combien de passages ce mois-ci » — donc
strictement plus d'information — plus l'article facturé et la période de
validité.

La conversion est directe : un mois coché avec une fréquence de 2 devient un
mois à 2 passages ; un mois décoché devient 0.

**Un client qui a déjà une convention n'est pas touché.** Sa convention vient
de l'import Odoo ou de la saisie courante, et fait foi ; le calendrier
parallèle, lui, n'était lu par aucun traitement. Écraser l'un par l'autre
serait remplacer la donnée vivante par la donnée morte.
"""
from django.db import migrations

MOIS = ['january', 'february', 'march', 'april', 'may', 'june',
        'july', 'august', 'september', 'october', 'november', 'december']


def vers_conventions(apps, schema_editor):
    MonthlyPassageConfig = apps.get_model('contracts', 'MonthlyPassageConfig')
    Convention = apps.get_model('contacts', 'Convention')

    reprises = ignorees = 0
    for config in MonthlyPassageConfig.objects.all().iterator():
        if Convention.objects.filter(
            company_id=config.company_id, contact_id=config.contact_id,
        ).exists():
            ignorees += 1
            continue

        par_mois = config.frequency_per_month or 1
        valeurs = {mois: (par_mois if getattr(config, mois, False) else 0)
                   for mois in MOIS}
        Convention.objects.create(
            company_id=config.company_id,
            contact_id=config.contact_id,
            date_start=getattr(config, 'start_date', None),
            date_end=getattr(config, 'end_date', None),
            **valeurs,
        )
        reprises += 1

    if reprises or ignorees:
        print(f"\n  Calendriers de passages : {reprises} converti(s) en convention, "
              f"{ignorees} ignoré(s) (le client avait déjà une convention).")


def refuser_retour(apps, schema_editor):
    raise RuntimeError(
        "Le calendrier de passages en double ne se reconstitue pas : les "
        "conventions créées ici sont indiscernables des conventions d'origine. "
        "Restaurez la sauvegarde prise avant migration."
    )


class Migration(migrations.Migration):

    dependencies = [
        ('contracts', '0006_alter_monthlypassageconfig_options'),
        ('contacts', '0001_initial'),
    ]

    operations = [
        migrations.RunPython(vers_conventions, refuser_retour),
    ]
