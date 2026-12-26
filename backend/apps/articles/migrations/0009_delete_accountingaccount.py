"""
Suppression du plan comptable en double (3/3).

Plus rien ne le référence : les cinq imputations des catégories d'articles
pointent désormais vers ``accounting.LedgerAccount`` (articles/0008), le seul
plan que le moteur d'écritures sache lire.
"""
from django.db import migrations


def refuser_retour(apps, schema_editor):
    raise RuntimeError(
        "Recréer le plan comptable en double n'aurait pas de sens : ses lignes "
        "n'ont jamais alimenté d'écriture. Restaurez la sauvegarde si besoin."
    )


class Migration(migrations.Migration):

    dependencies = [
        ('articles', '0008_category_ledger_accounts'),
    ]

    operations = [
        migrations.RunPython(migrations.RunPython.noop, refuser_retour),
        migrations.DeleteModel(name='AccountingAccount'),
    ]
