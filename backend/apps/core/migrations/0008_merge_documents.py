"""
Reprise des quatre modèles de documents dans ``core.Document``.

``ContactDocument``, ``SiteDocument``, ``ContractDocument`` et
``FiscalDocument`` décrivaient la même chose pour quatre propriétaires
différents. Cette migration recopie leurs lignes dans le document générique,
en conservant le fichier tel quel : on ne déplace pas les fichiers sur le
disque, seule la ligne de base de données change. Les chemins historiques
(``contact_documents/…``, ``site_documents/…``) restent donc valides.

Les champs propres à chaque origine sont conservés : version et signature pour
un contrat, numéro et validité pour une pièce fiscale, dates d'émission et
d'expiration partout où elles existaient.

Sur la base locale les quatre tables sont vides ; la reprise est écrite pour
fonctionner malgré tout sur un jeu de données réel.
"""
from django.db import migrations

# (app, modèle, champ propriétaire, champ titre, correspondances supplémentaires)
SOURCES = [
    ('contacts', 'ContactDocument', 'contact', 'name',
     {'expiry_date': 'expires_at'}),
    ('sites', 'SiteDocument', 'site', 'title',
     {'issue_date': 'issue_date', 'expiry_date': 'expiry_date'}),
    ('contracts', 'ContractDocument', 'contract', 'title',
     {'version': 'version', 'is_signed': 'is_signed', 'signed_date': 'signed_date'}),
    ('fiscal', 'FiscalDocument', 'fiscal_data', 'title',
     {'document_number': 'document_number', 'is_valid': 'is_valid',
      'issue_date': 'issue_date', 'expiry_date': 'expiry_date'}),
]


def reprendre(apps, schema_editor):
    Document = apps.get_model('core', 'Document')
    ContentType = apps.get_model('contenttypes', 'ContentType')

    total = 0
    for app_label, nom_modele, champ_owner, champ_titre, extras in SOURCES:
        try:
            Modele = apps.get_model(app_label, nom_modele)
        except LookupError:
            continue

        proprietaire = Modele._meta.get_field(champ_owner).related_model
        ct, _ = ContentType.objects.get_or_create(
            app_label=proprietaire._meta.app_label,
            model=proprietaire._meta.model_name,
        )

        lot = []
        for ancien in Modele.objects.all().iterator():
            valeurs = {
                'company_id': ancien.company_id,
                'content_type_id': ct.id,
                'object_id': getattr(ancien, f'{champ_owner}_id'),
                'document_type': getattr(ancien, 'document_type', '') or '',
                'title': getattr(ancien, champ_titre, '') or '',
                'description': getattr(ancien, 'description', '') or '',
                'file': ancien.file.name if ancien.file else '',
                'file_size': getattr(ancien, 'file_size', 0) or 0,
                'uploaded_by_id': getattr(ancien, 'uploaded_by_id', None),
                'is_confidential': getattr(ancien, 'is_confidential', False),
                'created_at': ancien.created_at,
                'updated_at': ancien.updated_at,
            }
            for cible, source in extras.items():
                valeur = getattr(ancien, source, None)
                if valeur not in (None, ''):
                    valeurs[cible] = valeur
            lot.append(Document(**valeurs))

        if lot:
            Document.objects.bulk_create(lot, batch_size=500)
            total += len(lot)
            print(f"    {nom_modele} : {len(lot)} document(s) repris")

    if total:
        print(f"\n  {total} document(s) rassemblés dans core.Document.")


def refuser_retour(apps, schema_editor):
    raise RuntimeError(
        "Redécouper les documents entre quatre modèles n'est pas possible sans "
        "ambiguïté. Restaurez la sauvegarde prise avant migration."
    )


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0007_document'),
        ('contacts', '0009_contact_portal_token_bidx_alter_contact_portal_token'),
        ('sites', '0007_delete_sitevisit'),
        ('contracts', '0008_drop_monthly_passage_config'),
        ('fiscal', '0004_obligationfiling'),
    ]

    operations = [
        migrations.RunPython(reprendre, refuser_retour),
    ]
