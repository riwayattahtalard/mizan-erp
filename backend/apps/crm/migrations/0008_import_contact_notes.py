"""Les notes de contact (contacts.ContactNote) rejoignent l'historique CRM.

Deux journaux d'échanges coexistaient sur la même fiche : ContactNote, sans
écran, et crm.Activity, affiché dans « Historique commercial ». Chaque note
devient une activité ; une relance encore ouverte devient en plus un rappel
(OpportunityTask), là où l'écran CRM les montre.
"""
from django.db import migrations

KINDS = {'call': 'call', 'meeting': 'meeting', 'email': 'email'}


def importer(apps, schema_editor):
    ContactNote = apps.get_model('contacts', 'ContactNote')
    Activity = apps.get_model('crm', 'Activity')
    OpportunityTask = apps.get_model('crm', 'OpportunityTask')

    for note in ContactNote.objects.all().iterator():
        titre = note.title or note.content[:80] or 'Note'
        Activity.objects.create(
            company_id=note.company_id, contact_id=note.contact_id,
            kind=KINDS.get(note.note_type, 'note'),
            summary=titre[:250],
            details=note.content if note.content != titre else '',
            happened_at=note.completed_date or note.scheduled_date or note.created_at,
            created_by_id=note.created_by_id,
        )
        if note.follow_up_date and not note.follow_up_completed:
            echeance = note.follow_up_date
        elif (note.note_type in ('task', 'follow_up') and note.scheduled_date
                and not note.is_completed):
            echeance = note.scheduled_date.date()
        else:
            echeance = None
        if echeance:
            OpportunityTask.objects.create(
                company_id=note.company_id, contact_id=note.contact_id,
                title=titre[:200], due_date=echeance,
                assigned_to_id=note.assigned_to_id or note.created_by_id,
                created_by_id=note.created_by_id,
            )


class Migration(migrations.Migration):

    dependencies = [
        ('crm', '0007_delete_opportunityfield'),
        ('contacts', '0012_contact_custom_data'),
    ]

    operations = [
        migrations.RunPython(importer, migrations.RunPython.noop),
    ]
