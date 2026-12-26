# backend/apps/accounting/migrations/0008_dedupe_entry_numbers.py
"""
Renumérote les pièces comptables en double, puis rend le numéro unique.

L'ancienne numérotation dérivait du *nombre* d'écritures de l'année : deux
pièces créées dans le même lot recevaient le même numéro, et supprimer une
écriture faisait réutiliser le sien. Sur les bases existantes, des séries
entières partagent une seule référence — or le numéro de pièce est ce par quoi
un comptable retrouve une écriture.

On conserve la première écriture de chaque numéro (la plus ancienne) et on
renumérote les suivantes à la suite de la série, sans jamais toucher aux
montants ni aux dates.
"""
from collections import defaultdict

from django.db import migrations, models


def _suffix(number, prefix):
    try:
        return int(number[len(prefix):])
    except (TypeError, ValueError):
        return 0


def dedupe(apps, schema_editor):
    JournalEntry = apps.get_model('accounting', 'JournalEntry')

    seen = defaultdict(set)          # (company_id, prefix) -> suffixes pris
    highest = defaultdict(int)       # (company_id, prefix) -> plus grand suffixe
    duplicates = []

    entries = (JournalEntry.objects
               .order_by('company_id', 'entry_number', 'date', 'id')
               .values('id', 'company_id', 'entry_number', 'journal', 'date'))

    for entry in entries.iterator(chunk_size=2000):
        number = entry['entry_number'] or ''
        if not number:
            continue
        prefix = number.rsplit('-', 1)[0] + '-' if '-' in number else number
        key = (entry['company_id'], prefix)
        suffix = _suffix(number, prefix)
        highest[key] = max(highest[key], suffix)

        if number in seen[entry['company_id']]:
            duplicates.append((entry['id'], key))
        else:
            seen[entry['company_id']].add(number)

    for entry_id, key in duplicates:
        company_id, prefix = key
        highest[key] += 1
        new_number = f"{prefix}{highest[key]:04d}"
        while new_number in seen[company_id]:
            highest[key] += 1
            new_number = f"{prefix}{highest[key]:04d}"
        seen[company_id].add(new_number)
        JournalEntry.objects.filter(pk=entry_id).update(entry_number=new_number)


def noop(apps, schema_editor):
    """Irréversible : on ne sait pas quel numéro chaque pièce portait avant."""


class Migration(migrations.Migration):

    dependencies = [
        ('accounting', '0007_fixedasset_depreciationline_and_more'),
    ]

    operations = [
        migrations.RunPython(dedupe, noop),
        migrations.AddConstraint(
            model_name='journalentry',
            constraint=models.UniqueConstraint(
                fields=['company', 'entry_number'],
                condition=~models.Q(entry_number=''),
                name='unique_entry_number_per_company',
            ),
        ),
    ]
