"""
Effacement des données personnelles d'un contact, sur demande.

Le pendant obligatoire de l'inaltérabilité (``apps.core.retention``). Les deux
règles semblent se contredire — conserver les pièces, effacer les données — et
c'est la loi elle-même qui les réconcilie : on conserve la **pièce comptable**
et on efface les **données personnelles** qui ne sont pas nécessaires à sa
validité.

Concrètement :

  - le contact est **anonymisé**, pas supprimé : le supprimer emporterait ses
    factures en cascade, or elles doivent survivre ;
  - son nom devient « Client anonymisé #<id> » sur la fiche, mais les factures
    déjà émises gardent le leur : une facture est figée à son émission, la
    réécrire serait une falsification ;
  - téléphone, email, adresse, identifiants fiscaux personnels et notes sont
    effacés ;
  - les documents rattachés — pièce d'identité, justificatifs — sont supprimés,
    fichier compris : c'est là que se trouve le plus sensible.

Ce que l'effacement ne touche pas, et pourquoi : les montants, les dates, les
numéros de pièce. Ils ne désignent plus personne une fois le contact anonymisé,
et ils sont indispensables aux états financiers de la société.
"""
import logging

from django.db import transaction
from django.utils import timezone

logger = logging.getLogger(__name__)

# Champs textuels remis à blanc. Le blind index associé doit suivre, sinon
# l'ancienne valeur resterait retrouvable par recherche exacte — ce qui viderait
# l'effacement de son sens.
CHAMPS_A_EFFACER = [
    'email', 'phone', 'mobile', 'fax', 'website',
    'address', 'street', 'street2', 'city', 'zip_code', 'state',
    'contact_person_name', 'contact_person_email', 'contact_person_phone',
    'tax_id', 'registration_number', 'cin',
    'notes', 'internal_notes',
]


def anonymiser_contact(contact, demande_par=None, motif=''):
    """
    Efface les données personnelles d'un contact en conservant ses pièces.

    Retourne un compte rendu de ce qui a été effacé, destiné à être conservé :
    prouver qu'on a répondu à une demande d'effacement fait partie de la
    conformité au même titre que l'effacement lui-même.
    """
    from django.contrib.contenttypes.models import ContentType
    from apps.core.models import ActivityLog, Document

    compte_rendu = {
        'contact_id': contact.id,
        'nom_avant': contact.name,
        'champs_effaces': [],
        'documents_supprimes': 0,
        'notes_supprimees': 0,
    }

    with transaction.atomic():
        for champ in CHAMPS_A_EFFACER:
            if not hasattr(contact, champ):
                continue
            if getattr(contact, champ):
                setattr(contact, champ, '')
                compte_rendu['champs_effaces'].append(champ)
                # Le blind index rend une valeur chiffrée retrouvable : le
                # laisser en place laisserait fuiter l'ancienne donnée par
                # simple recherche.
                if hasattr(contact, f'{champ}_bidx'):
                    setattr(contact, f'{champ}_bidx', '')
                    compte_rendu['champs_effaces'].append(f'{champ}_bidx')

        contact.name = f'Contact anonymisé #{contact.id}'
        contact.is_anonymized = True
        contact.anonymized_at = timezone.now()
        contact.save()

        # Les documents : pièce d'identité, justificatifs de domicile. C'est le
        # gisement le plus sensible, et le fichier doit partir avec la ligne.
        documents = Document.objects.filter(
            company_id=contact.company_id,
            content_type=ContentType.objects.get_for_model(contact.__class__),
            object_id=contact.id,
        )
        for document in documents:
            try:
                if document.file:
                    document.file.delete(save=False)
            except Exception:
                logger.exception(
                    "Fichier non supprimé pour le document %s : à retirer du "
                    "stockage à la main", document.pk)
            compte_rendu['documents_supprimes'] += 1
        documents.delete()

        # L'historique commercial (échanges et rappels) est du texte libre sur
        # la personne : il part avec elle. La fiche, anonymisée, reste pour les
        # pièces comptables qui la référencent.
        from apps.crm.models import Activity, OpportunityTask
        activites = Activity.objects.filter(contact=contact)
        compte_rendu['notes_supprimees'] = activites.count()
        activites.delete()
        OpportunityTask.objects.filter(contact=contact).delete()

        ActivityLog.objects.create(
            company_id=contact.company_id,
            user=demande_par,
            activity_type='record_changed',
            description=(
                f"Effacement RGPD — contact #{contact.id} "
                f"({compte_rendu['nom_avant']}) : "
                f"{len(compte_rendu['champs_effaces'])} champ(s), "
                f"{compte_rendu['documents_supprimes']} document(s)"
                + (f" — motif : {motif}" if motif else '')
            )[:500],
        )

    return compte_rendu
