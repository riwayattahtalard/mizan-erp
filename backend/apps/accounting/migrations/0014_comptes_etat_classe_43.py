"""
Ramène les comptes d'État du plan français vers la classe 43 tunisienne.

Le droit de timbre était comptabilisé en 4458 et la TVA à décaisser en 4456 :
des codes du PCG français, où la classe 44 est « État ». Dans le SCE tunisien
la classe 44 est « Sociétés du groupe et associés » — une balance remise au
cabinet montrait donc le timbre collecté dans un compte courant d'associé.

Les écritures suivent leur compte : on renomme le compte plutôt que de le
recréer, pour que les pièces déjà passées restent rattachées. Si le compte
d'arrivée existe déjà (plan resemé entre-temps), on lui transfère les lignes et
on supprime le doublon.
"""
from django.db import migrations

# (ancien code, nouveau code, intitulé)
RENOMMAGES = [
    ('4458', '4369', 'État - droit de timbre'),
    ('4456', '4365', 'État - TVA à décaisser'),
]


def _deplacer(apps, ancien, nouveau, intitule):
    LedgerAccount = apps.get_model('accounting', 'LedgerAccount')
    JournalEntryLine = apps.get_model('accounting', 'JournalEntryLine')

    for compte in LedgerAccount.objects.filter(code=ancien):
        cible = LedgerAccount.objects.filter(
            company_id=compte.company_id, code=nouveau).first()
        if cible is None:
            compte.code = nouveau
            compte.name = intitule
            compte.account_class = 4
            compte.save(update_fields=['code', 'name', 'account_class'])
            continue
        # Doublon : les lignes rejoignent le compte cible, l'ancien disparaît.
        JournalEntryLine.objects.filter(account=compte).update(account=cible)
        compte.delete()


def en_avant(apps, schema_editor):
    for ancien, nouveau, intitule in RENOMMAGES:
        _deplacer(apps, ancien, nouveau, intitule)


def en_arriere(apps, schema_editor):
    for ancien, nouveau, intitule in RENOMMAGES:
        _deplacer(apps, nouveau, ancien, intitule)


class Migration(migrations.Migration):

    dependencies = [
        ('accounting', '0013_journalentry_source_pos_session'),
    ]

    operations = [
        migrations.RunPython(en_avant, en_arriere),
    ]
