"""Reprise des champs personnalisés du CRM dans le registre commun.

``OpportunityField`` faisait exactement ce que fait désormais
``customfields.CustomFieldDefinition``, mais pour une seule fiche. Le garder en
parallèle aurait laissé deux systèmes de champs personnalisés à maintenir, et
l'écran de paramétrage aurait dû expliquer pourquoi les opportunités se règlent
ailleurs que les clients.

Les définitions existantes sont recopiées avant suppression : les valeurs déjà
saisies dans ``Opportunity.custom_data`` ne bougent pas, ce sont leurs
définitions qui changent de table. Sans cette reprise, les valeurs seraient
toujours en base mais plus aucun formulaire ne saurait les afficher.
"""
from django.db import migrations


def reprendre_definitions(apps, schema_editor):
    OpportunityField = apps.get_model('crm', 'OpportunityField')
    CustomFieldDefinition = apps.get_model('customfields', 'CustomFieldDefinition')

    for ancien in OpportunityField.objects.all().iterator():
        CustomFieldDefinition.objects.update_or_create(
            company_id=ancien.company_id,
            target='crm.opportunity',
            key=ancien.key,
            defaults={
                'label': ancien.label,
                'field_type': ancien.field_type,
                'choices': ancien.choices or [],
                'position': ancien.position,
                'is_active': ancien.is_active,
                'created_at': ancien.created_at,
                'updated_at': ancien.updated_at,
            },
        )


def restituer_definitions(apps, schema_editor):
    """Retour en arrière : on reconstruit la table du CRM depuis la table commune.

    Seuls les types que l'ancien modèle savait représenter sont restitués ; un
    champ « oui/non » créé après la migration n'a pas d'équivalent et resterait
    perdu, ce qu'il vaut mieux savoir avant de faire marche arrière.
    """
    OpportunityField = apps.get_model('crm', 'OpportunityField')
    CustomFieldDefinition = apps.get_model('customfields', 'CustomFieldDefinition')

    anciens_types = {'text', 'number', 'date', 'choice'}
    for champ in CustomFieldDefinition.objects.filter(target='crm.opportunity').iterator():
        if champ.field_type not in anciens_types:
            continue
        OpportunityField.objects.update_or_create(
            company_id=champ.company_id, key=champ.key,
            defaults={
                'label': champ.label,
                'field_type': champ.field_type,
                'choices': champ.choices or [],
                'position': champ.position,
                'is_active': champ.is_active,
            },
        )


class Migration(migrations.Migration):

    dependencies = [
        ('crm', '0006_alter_salestarget_options'),
        # La table d'arrivée doit exister avant qu'on y copie quoi que ce soit.
        ('customfields', '0001_initial'),
    ]

    operations = [
        migrations.RunPython(reprendre_definitions, restituer_definitions),
        migrations.DeleteModel(name='OpportunityField'),
    ]
