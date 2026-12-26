"""
Évaluation et exécution des règles d'automatisation.

Trois précautions gouvernent ce module, chacune répondant à une manière connue
de transformer une commodité en incident.

**Une automatisation ne casse jamais une écriture métier.** Les règles
s'exécutent après validation de la transaction (``on_commit``) et chaque action
est isolée : une notification qui échoue laisse la facture enregistrée. L'inverse
— une facture perdue parce qu'un destinataire d'alerte a été supprimé — serait
indéfendable.

**Une automatisation ne se déclenche pas en boucle.** Une action qui modifie un
champ provoque une nouvelle sauvegarde, donc une nouvelle évaluation. Un garde
par fil d'exécution coupe la récursion ; ``set_field`` écrit d'ailleurs par
``update()``, qui ne réémet aucun signal.

**Une automatisation dit ce qu'elle a fait.** Chaque déclenchement laisse une
ligne dans ``AutomationRun``, y compris les échecs.
"""
import logging
import threading
from decimal import Decimal, InvalidOperation

from django.db import transaction
from django.db.models.signals import post_save, pre_save
from django.utils import timezone
from django.utils.dateparse import parse_date

from apps.automations import registry
from apps.automations.models import AutomationAction, AutomationRule, AutomationRun

logger = logging.getLogger(__name__)

# Garde de récursion, par fil d'exécution : les signaux Django sont synchrones
# et une variable globale mélangerait les requêtes concurrentes.
_local = threading.local()


def _en_cours():
    if not hasattr(_local, 'vus'):
        _local.vus = set()
    return _local.vus


# --------------------------------------------------------------------------
# Conditions
# --------------------------------------------------------------------------

def _valeur_objet(obj, nom):
    valeur = getattr(obj, nom, None)
    # Une clé étrangère se compare par son identifiant : comparer l'objet
    # obligerait à saisir une représentation textuelle instable.
    if hasattr(valeur, 'pk'):
        return valeur.pk
    return valeur


def _comparable(gauche, droite):
    """Aligne les types avant comparaison.

    Les valeurs de règle arrivent du JSON, donc en texte ; les valeurs d'objet
    sont des décimaux, des dates ou des booléens. Sans alignement, « montant >
    1000 » comparerait un Decimal à une chaîne et lèverait une exception au
    milieu d'une sauvegarde de facture.
    """
    if isinstance(gauche, bool):
        return gauche, str(droite).lower() in ('true', '1', 'oui')
    if isinstance(gauche, (int, float, Decimal)):
        try:
            return Decimal(str(gauche)), Decimal(str(droite))
        except (InvalidOperation, ValueError):
            return str(gauche), str(droite)
    if hasattr(gauche, 'isoformat'):
        jour = parse_date(str(droite))
        return (gauche, jour) if jour else (str(gauche), str(droite))
    return str(gauche), str(droite)


def _condition_vraie(obj, condition):
    champ = condition.get('field')
    op = condition.get('op', 'eq')
    attendu = condition.get('value')
    if not champ:
        return False

    valeur = _valeur_objet(obj, champ)

    if op == 'empty':
        return valeur in (None, '', [], {})
    if op == 'not_empty':
        return valeur not in (None, '', [], {})
    if valeur is None:
        # Un champ vide ne satisfait aucune comparaison — sauf « différent de »,
        # où « pas de date d'échéance » est bien différent d'une date donnée.
        return op == 'ne'

    if op == 'in':
        liste = attendu if isinstance(attendu, (list, tuple)) else [attendu]
        return str(valeur) in [str(v) for v in liste]
    if op == 'contains':
        return str(attendu).lower() in str(valeur).lower()

    g, d = _comparable(valeur, attendu)
    try:
        return {
            'eq': g == d, 'ne': g != d,
            'gt': g > d, 'gte': g >= d,
            'lt': g < d, 'lte': g <= d,
        }.get(op, False)
    except TypeError:
        return False


def conditions_remplies(obj, rule):
    """Toutes les conditions doivent être vraies (ET seulement, cf. models)."""
    return all(_condition_vraie(obj, c) for c in (rule.conditions or []))


# --------------------------------------------------------------------------
# Actions
# --------------------------------------------------------------------------

def _destinataires(action, obj, target, company_id):
    from apps.users.models import User, UserCompanyRole

    if action.recipient_type == 'user':
        ids = {action.recipient_user_id} if action.recipient_user_id else set()
    elif action.recipient_type == 'owner':
        responsable = target.owner_of(obj)
        ids = {responsable.pk} if responsable is not None else set()
    else:
        ids = set(
            UserCompanyRole.objects
            .filter(company_id=company_id, role=action.recipient_role, is_active=True)
            .values_list('user_id', flat=True))

    if not ids:
        return []
    # Seuls les membres actifs : une règle qui vise un compte désactivé ne doit
    # pas se déclarer réussie en n'ayant prévenu personne.
    actifs = set(
        UserCompanyRole.objects
        .filter(user_id__in=ids, company_id=company_id, is_active=True)
        .values_list('user_id', flat=True))
    return list(User.objects.filter(id__in=actifs))


def _executer_notify(action, obj, target, rule):
    from apps.notifications.models import NotificationPriority, NotificationType
    from apps.notifications.services import NotificationService

    libelle = target.describe_obj(obj)
    destinataires = _destinataires(action, obj, target, rule.company_id)
    if not destinataires:
        raise RuntimeError("aucun destinataire joignable")

    NotificationService.create_for_users(
        recipients=destinataires,
        company=rule.company,
        title=rule.name,
        message=action.message.replace('{objet}', libelle)[:500],
        notification_type=NotificationType.SYSTEM_ALERT,
        priority=NotificationPriority.MEDIUM,
        related_object=obj,
        action_url=target.url_for(obj),
    )
    return f'{len(destinataires)} destinataire(s)'


def _executer_set_field(action, obj, target, rule):
    champ = target.field(action.field_name)
    # Double contrôle : le serializer refuse déjà un champ non modifiable, mais
    # une règle créée avant un durcissement du registre doit échouer proprement
    # plutôt que réécrire un champ devenu sensible.
    if champ is None or not champ.writable:
        raise RuntimeError(f"champ « {action.field_name} » non modifiable")

    valeur = action.field_value
    if champ.kind == registry.BOOLEAN:
        valeur = str(valeur).lower() in ('true', '1', 'oui')
    elif champ.kind == registry.NUMBER:
        valeur = Decimal(str(valeur))
    elif champ.kind == registry.DATE:
        valeur = parse_date(str(valeur))
        if valeur is None:
            raise RuntimeError('date invalide')

    # ``update`` plutôt que ``save`` : n'émet aucun signal, donc ne peut pas
    # relancer le moteur, et ne rejoue pas la logique de sauvegarde du modèle
    # (numérotation, recalculs) qu'une règle n'a pas à déclencher.
    type(obj).objects.filter(pk=obj.pk).update(**{action.field_name: valeur})
    return f'{action.field_name} = {valeur}'


_EXECUTEURS = {'notify': _executer_notify, 'set_field': _executer_set_field}


# --------------------------------------------------------------------------
# Exécution
# --------------------------------------------------------------------------

def _deja_joue(rule, obj):
    return AutomationRun.objects.filter(
        rule_id=rule.pk, object_id=obj.pk, status='success').exists()


def executer(rule, obj, target=None):
    """Joue les actions d'une règle sur un objet et journalise le résultat."""
    target = target or registry.get(rule.target)
    if target is None:
        return None

    cle = (rule.pk, obj.pk)
    vus = _en_cours()
    if cle in vus:
        return None
    vus.add(cle)

    libelle = target.describe_obj(obj)
    details, echecs = [], []
    try:
        for action in rule.actions.all().order_by('order', 'id'):
            executeur = _EXECUTEURS.get(action.action_type)
            if executeur is None:
                echecs.append(f'action inconnue : {action.action_type}')
                continue
            try:
                details.append(executeur(action, obj, target, rule))
            except Exception as exc:   # noqa: BLE001 — aucune action ne doit
                # faire échouer les suivantes, ni remonter à l'appelant métier.
                logger.warning(
                    "Automatisation %s : action %s en échec sur %s — %s",
                    rule.pk, action.pk, obj.pk, exc)
                echecs.append(str(exc)[:200])
    finally:
        vus.discard(cle)

    return AutomationRun.objects.create(
        rule=rule, company_id=rule.company_id, object_id=obj.pk,
        object_label=libelle,
        status='failed' if echecs else 'success',
        detail='; '.join(echecs or details)[:500])


def _regles_applicables(target_key, company_id, triggers):
    return (
        AutomationRule.objects
        .filter(company_id=company_id, target=target_key,
                is_active=True, trigger__in=triggers)
        .prefetch_related('actions')
    )


def evaluer(obj, triggers, champ_modifie=None):
    """Évalue les règles d'un objet pour les déclencheurs donnés."""
    target = registry.for_instance(obj)
    company_id = getattr(obj, 'company_id', None)
    if target is None or not company_id:
        return

    for rule in _regles_applicables(target.key, company_id, triggers):
        if rule.trigger == 'field_changed' and rule.watched_field != champ_modifie:
            continue
        if rule.run_once and _deja_joue(rule, obj):
            continue
        if not conditions_remplies(obj, rule):
            continue
        executer(rule, obj, target)


# --------------------------------------------------------------------------
# Signaux
# --------------------------------------------------------------------------

def _avant_sauvegarde(sender, instance, **kwargs):
    """Mémorise les valeurs surveillées avant écriture.

    Détecter « le statut est passé à impayé » demande de connaître l'ancienne
    valeur : après la sauvegarde, elle n'existe plus nulle part. On ne relit que
    les champs réellement surveillés par une règle active, et seulement s'il en
    existe une — une société sans règle ne paie aucune requête supplémentaire
    au-delà de la recherche de règles elle-même.
    """
    if not instance.pk:
        instance._automation_avant = {}
        return

    target = registry.for_instance(instance)
    company_id = getattr(instance, 'company_id', None)
    if target is None or not company_id:
        return

    surveilles = set(
        _regles_applicables(target.key, company_id, ['field_changed'])
        .values_list('watched_field', flat=True))
    if not surveilles:
        instance._automation_avant = {}
        return

    ancien = (type(instance).objects.filter(pk=instance.pk)
              .values(*surveilles).first() or {})
    instance._automation_avant = ancien


def _apres_sauvegarde(sender, instance, created, **kwargs):
    avant = getattr(instance, '_automation_avant', {}) or {}
    changes = [
        nom for nom, valeur in avant.items()
        if valeur != _valeur_objet(instance, nom)
    ]

    def jouer():
        # Après validation de la transaction : une règle ne doit jamais prévenir
        # d'un enregistrement qui a fini par être annulé.
        if created:
            evaluer(instance, ['created'])
        else:
            evaluer(instance, ['updated'])
            for nom in changes:
                evaluer(instance, ['field_changed'], champ_modifie=nom)

    transaction.on_commit(jouer)


_connectes = False


def connect_signals():
    """Branche les signaux sur les modèles déclarés. Idempotent."""
    global _connectes
    if _connectes:
        return
    for target in registry.all_targets():
        modele = target.model
        pre_save.connect(
            _avant_sauvegarde, sender=modele,
            dispatch_uid=f'automations_pre_{target.key}')
        post_save.connect(
            _apres_sauvegarde, sender=modele,
            dispatch_uid=f'automations_post_{target.key}')
    _connectes = True


# --------------------------------------------------------------------------
# Déclencheurs de date
# --------------------------------------------------------------------------

def executer_regles_de_date(today=None, company_id=None):
    """Passe les règles à déclencheur de date. Appelé une fois par jour.

    Le décalage se compte par rapport à aujourd'hui : ``-30`` prévient trente
    jours avant l'échéance, ``+15`` relance quinze jours après. La comparaison
    est une égalité stricte sur le jour visé, et non « à partir de » : une règle
    « à partir de » se redéclencherait indéfiniment sur le même enregistrement
    dès qu'on la met en mode répétable.
    """
    from datetime import timedelta

    today = today or timezone.localdate()
    regles = (
        AutomationRule.objects
        .filter(is_active=True, trigger='date_reached')
        .prefetch_related('actions')
    )
    if company_id:
        regles = regles.filter(company_id=company_id)

    total = 0
    for rule in regles:
        target = registry.get(rule.target)
        if target is None or not rule.date_field:
            continue

        # Le jour de référence recherché : si la règle prévient 30 jours avant,
        # on cherche aujourd'hui les enregistrements datés dans 30 jours.
        vise = today - timedelta(days=rule.date_offset_days)
        objets = (target.model.objects
                  .filter(company_id=rule.company_id, **{rule.date_field: vise}))

        for obj in objets.iterator():
            if rule.run_once and _deja_joue(rule, obj):
                continue
            if not conditions_remplies(obj, rule):
                continue
            executer(rule, obj, target)
            total += 1
    return total
