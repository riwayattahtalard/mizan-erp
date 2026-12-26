# backend/apps/core/crypto_ops.py
"""
Opérations de masse sur les colonnes chiffrées : premier chiffrement
(« backfill ») et rotation de clé.

Les deux se ramènent au même geste : relire chaque ligne — le champ déchiffre
si besoin et laisse le clair intact — puis la réécrire, ce qui la (re)chiffre
avec la version active. L'opération est donc **idempotente et relançable**,
qu'elle ait été interrompue au milieu ou lancée deux fois.

Après un backfill sur une base de production, penser au ``VACUUM FULL`` de la
table : chiffrer une ligne la réécrit, et l'ancienne version en clair reste
physiquement dans le fichier de données (tuple mort) jusque-là. Un ``pg_dump``
sera propre, mais pas le disque (voir CHIFFREMENT_DONNEES.md §5.1).
"""
from django.apps import apps as django_apps
from django.db import transaction

from apps.core.fields import BlindIndexField, EncryptedFieldMixin


def encrypted_fields(model):
    """Champs chiffrés déclarés par un modèle."""
    return [f for f in model._meta.get_fields()
            if isinstance(f, EncryptedFieldMixin)]


def blind_index_fields(model):
    return [f for f in model._meta.get_fields() if isinstance(f, BlindIndexField)]


def models_with_encrypted_fields():
    """Tous les modèles du projet portant au moins un champ chiffré."""
    found = []
    for model in django_apps.get_models():
        if encrypted_fields(model) or blind_index_fields(model):
            found.append(model)
    return found


def backfill_historical(apps, label, model_name, fields, batch_size=500):
    """Chiffre les lignes existantes depuis une migration.

    ``fields`` liste les colonnes à réécrire, blind index compris : une colonne
    absente de ``update_fields`` ne serait pas recalculée, et un jeton dont
    l'empreinte reste vide devient introuvable — le lien envoyé au client
    cesserait de fonctionner sans le moindre message d'erreur.
    """
    model = apps.get_model(label, model_name)
    processed = 0
    queryset = model.objects.all().order_by('pk')
    while True:
        batch = list(queryset[processed:processed + batch_size])
        if not batch:
            return processed
        with transaction.atomic():
            for instance in batch:
                instance.save(update_fields=fields)
        processed += len(batch)


def rewrite_model(model, batch_size=500, stdout=None):
    """Réécrit toutes les lignes d'un modèle. Retourne le nombre traité.

    Les champs mis à jour sont limités aux colonnes chiffrées et à leurs blind
    index : rien d'autre n'est touché, et aucun signal métier n'est déclenché
    par des valeurs inchangées.
    """
    fields = encrypted_fields(model)
    indexes = blind_index_fields(model)
    if not fields and not indexes:
        return 0

    # pre_save() du blind index recalcule l'empreinte, à condition que la
    # colonne figure dans update_fields.
    update_fields = [f.attname for f in fields] + [f.attname for f in indexes]
    processed = 0
    # Tri par pk : la pagination par décalage reste stable puisqu'une
    # réécriture ne change pas la clé primaire.
    queryset = model._default_manager.all().order_by('pk')

    while True:
        batch = list(queryset[processed:processed + batch_size])
        if not batch:
            break
        with transaction.atomic():
            for instance in batch:
                instance.save(update_fields=update_fields)
        processed += len(batch)
        if stdout is not None:
            stdout.write(f'  {model._meta.label} : {processed} lignes')
    return processed
