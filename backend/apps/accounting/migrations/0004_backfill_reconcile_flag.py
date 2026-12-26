# backend/apps/accounting/migrations/0004_backfill_reconcile_flag.py
"""
Marque les comptes collectifs de tiers (40x fournisseurs, 41x clients) comme
lettrables.

Le plan comptable semé par ``seed_tunisian_accounts`` ne positionnait pas
``reconcile`` : le livre des tiers, la balance âgée et le reclassement des
soldes inverses au bilan (client créditeur -> passif) filtrent tous sur ce
drapeau et ne voyaient donc aucune ligne.
"""
from django.db import migrations
from django.db.models import Q


def set_reconcile(apps, schema_editor):
    LedgerAccount = apps.get_model('accounting', 'LedgerAccount')
    LedgerAccount.objects.filter(
        Q(code__startswith='40') | Q(code__startswith='41'), reconcile=False
    ).update(reconcile=True)


def unset_reconcile(apps, schema_editor):
    # Irréversible sans perte d'information : on laisse le drapeau en place.
    pass


class Migration(migrations.Migration):

    dependencies = [
        ('accounting', '0003_bankstatement_bankstatementline'),
    ]

    operations = [
        migrations.RunPython(set_reconcile, unset_reconcile),
    ]
