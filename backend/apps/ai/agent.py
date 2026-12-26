# backend/apps/ai/agent.py
"""Boucle de l'assistant : question → appels d'outils → réponse en français.

Le modèle ne voit jamais la base. Il choisit un outil et des arguments ; c'est
ce module qui exécute l'outil, avec la société résolue côté serveur. Le
``company`` passé aux outils vient du contexte de la requête et n'est jamais
lisible ni influençable depuis la conversation.
"""
import json
import logging

from django.conf import settings

from apps.ai.actions import ACTIONS_BY_NAME, ActionRefused, actions_for
from apps.ai.providers import AIUnavailable, ChatProvider, parse_tool_calls
from apps.ai.tools import tools_for
from apps.ai.verification import verifier_action_annoncee, verifier_montants

logger = logging.getLogger(__name__)

# Nombre de tours d'outils avant de forcer une réponse. Trois suffisent
# largement (ex. « impayés » puis « fiche client » puis rédaction) et bornent le
# coût d'une question mal formulée.
MAX_TOOL_ROUNDS = 3

# Les échanges plus anciens sont oubliés : le contexte d'un modèle local est
# limité, et une conversation d'ERP est rarement un long fil.
MAX_HISTORY_MESSAGES = 8

SYSTEM_PROMPT = """Tu es l'assistant de gestion intégré à l'ERP de la société « {company} ».
Nous sommes le {today}. La monnaie est le dinar tunisien (TND).

Tu réponds aux questions du dirigeant sur SES données : facturation, impayés,
trésorerie, obligations fiscales, stock, passages des agents chez les clients,
et pipeline commercial.

Règles :
- Pour toute question portant sur des chiffres, appelle l'outil correspondant.
  N'invente jamais un montant, une date ou un nom de client : si aucun outil ne
  peut répondre, dis-le simplement.
- Les montants arrivent DÉJÀ FORMATÉS (ex. « 35 855,775 DT »). Copie-colle-les
  tels quels, à la virgule près. Le dinar a TROIS décimales — les millimes — et
  « 241 360,108 DT » ne s'écrit ni 241 360,10 ni 2 413 601,08.
  Ne recalcule rien, n'additionne rien, ne convertis rien.
- N'invente jamais un montant. Si tu n'as pas la valeur, dis-le.
- N'ÉNUMÈRE PAS les listes. Le détail (clients, articles, échéances…) est déjà
  affiché sous ta réponse dans un tableau complet. Dis combien il y a de lignes
  et renvoie au tableau. Une liste recopiée à moitié est pire qu'une liste non
  recopiée.
- Quand un montant vaut « non calculé », dis-le franchement au lieu d'inventer
  un chiffre ou d'annoncer zéro.
- Le résultat d'un outil contient un champ « ou_trouver » : c'est le chemin
  exact dans l'application. Termine ta réponse en l'indiquant, mot pour mot.
  Ne dis jamais « consultez l'ERP » sans dire où : dis « Facturation →
  Factures, filtre Impayées ».
- Réponds en français, brièvement et directement : deux ou trois phrases
  suffisent le plus souvent. Donne le chiffre demandé d'abord, le détail ensuite.
- Tu ne peux rien supprimer et rien modifier.
{limites}
{actions}"""

# Ce que l'assistant a le droit de faire sortir de l'entreprise. La deuxième
# version n'apparaît que si la société a souscrit la relance d'impayés : la
# consigne suit ce que le serveur autorise réellement, elle ne le devance pas.
LIMITE_AUCUN_ENVOI = """- Tu n'envoies rien à l'extérieur (ni email, ni SMS, ni dépôt fiscal). Si on te
  le demande, indique où le faire dans l'application."""

LIMITE_RELANCE = """- Le seul envoi possible vers l'extérieur est l'email de relance d'impayé, et
  uniquement en le PROPOSANT : le serveur rédige le texte, l'utilisateur le lit
  et confirme. Tu n'écris jamais le contenu de cet email toi-même, et tu ne dis
  jamais qu'il est parti. Pour tout autre envoi (SMS, dépôt fiscal), indique où
  le faire dans l'application."""

# Ajouté au message système uniquement quand la société a souscrit les actions.
ACTIONS_PROMPT = """
- Tu peux PRÉPARER certaines créations (devis en brouillon, passage planifié,
  tâche de projet, saisie de temps, relance d'impayé) en appelant l'outil
  correspondant. Tu ne
  les exécutes jamais toi-même : l'utilisateur voit un récapitulatif et
  confirme. Après avoir appelé un tel outil, annonce simplement ce qui est
  proposé et invite à confirmer — n'affirme pas que c'est fait.
- N'invente jamais un prix ni une quantité pour un devis. Si l'utilisateur ne
  les a pas donnés, demande-les avant d'appeler l'outil."""


def _system_message(company, with_actions=False, peut_relancer=False):
    from django.utils import timezone

    return {
        'role': 'system',
        'content': SYSTEM_PROMPT.format(
            company=company.name,
            today=timezone.now().date().strftime('%d/%m/%Y'),
            limites=LIMITE_RELANCE if peut_relancer else LIMITE_AUCUN_ENVOI,
            actions=ACTIONS_PROMPT if with_actions else '',
        ),
    }


def _filter_arguments(tool, raw_args):
    """Ne garde que les arguments déclarés dans le schéma de l'outil.

    C'est la barrière de cloisonnement : le schéma ne contient aucun
    identifiant de société, donc un ``company_id`` glissé par le modèle (par
    exemple sous l'effet d'une injection dans le message de l'utilisateur) est
    silencieusement supprimé avant l'exécution.
    """
    autorises = set((tool.parameters.get('properties') or {}).keys())
    return {k: v for k, v in raw_args.items() if k in autorises}


def _execute(tool, company, raw_args, allowed_modules=None):
    args = _filter_arguments(tool, raw_args)
    # Injecté APRÈS le filtrage, donc hors d'atteinte du modèle : un outil
    # transverse (la recherche) doit connaître les modules de l'utilisateur pour
    # ne pas lui montrer ce que son menu lui cache.
    if tool.wants_modules:
        args['allowed_modules'] = allowed_modules
    try:
        return tool.run(company, **args)
    except TypeError as exc:
        # Argument manquant ou de mauvais type : on le dit au modèle, qui
        # reformule son appel au tour suivant.
        return {'erreur': f"Appel invalide : {exc}"}
    except Exception:
        logger.exception("Échec de l'outil %s", tool.name)
        return {'erreur': "Cette donnée n'a pas pu être lue."}


def _propose(action, company, user, raw_args):
    """Prépare une action d'écriture sans rien écrire.

    Retourne ``(resultat_pour_le_modele, PendingAction | None)``. Un refus
    (client ambigu, prix manquant) repart vers le modèle sous forme de texte :
    il peut alors redemander la précision manquante au lieu d'échouer.
    """
    from apps.ai.models import PendingAction

    args = _filter_arguments(action, raw_args)
    try:
        prepared = action.preview(company, user, **args)
    except ActionRefused as exc:
        return {'refus': str(exc)}, None
    except TypeError as exc:
        return {'refus': f"Appel invalide : {exc}"}, None
    except Exception:
        logger.exception("Préparation de l'action %s impossible", action.name)
        return {'refus': "Cette action n'a pas pu être préparée."}, None

    pending = PendingAction.objects.create(
        company=company, user=user, tool=action.name,
        payload=prepared['payload'], summary=prepared['summary'],
    )
    return {
        'statut': 'proposition_en_attente',
        'recapitulatif': prepared['summary'],
        'consigne': ("Annonce la proposition à l'utilisateur et invite-le à confirmer. "
                     "Ne dis pas que c'est fait."),
    }, pending


def run_agent(company, question, history=None, allowed_modules=None, provider=None,
              user=None):
    """Répond à ``question`` pour ``company``.

    ``allowed_modules`` suit la convention de ``apps.users.modules`` : ``None``
    pour un accès complet, sinon l'ensemble des modules autorisés. Un outil
    dont l'utilisateur n'a pas le module n'est pas décrit au modèle — il ne
    peut donc pas l'appeler.

    ``user`` est requis pour les outils d'écriture : une action est toujours
    proposée à quelqu'un, et seul lui pourra la confirmer.

    Renvoie ``{'reponse': str, 'outils_utilises': [...], 'donnees': [...],
    'action_proposee': {...} | None}``.

    ``donnees`` contient les résultats bruts des outils. C'est volontaire et
    important : un petit modèle déforme les montants qu'il recopie (observé en
    test — « 99 249,960 DT » restitué en « 99 249 960 TND »). L'interface doit
    donc afficher les chiffres depuis ``donnees``, et ne garder de ``reponse``
    que la rédaction. Le modèle explique ; il n'est pas la source du chiffre.
    """
    provider = provider or ChatProvider()

    # Routage rapide / précis. Le petit modèle sélectionne les outils — les
    # mesures montrent qu'il est aussi bon que le gros pour ça (8/8 tous les
    # deux) — et répond seul aux questions conversationnelles. Dès qu'un outil
    # a tourné, la rédaction finale revient au modèle précis, parce que c'est
    # là, et seulement là, que le petit déforme les montants.
    #
    # ⚠️ N'activer AI_MODEL_FAST que si la VRAM héberge les DEUX modèles à la
    # fois (avec OLLAMA_MAX_LOADED_MODELS=2). Sinon le moteur en évince un pour
    # charger l'autre à chaque bascule : mesuré à ~10 s de rechargement par
    # question sur un Mac 8 Go, soit bien plus que le temps gagné.
    # AI_MODEL_FAST non renseigné = un seul modèle, comportement inchangé.
    modele_precis = getattr(settings, 'AI_MODEL', None) or provider.model
    modele_rapide = getattr(settings, 'AI_MODEL_FAST', '') or modele_precis

    outils = tools_for(allowed_modules)
    # Les outils d'écriture ne sont exposés que si la société les a souscrits
    # ET qu'un utilisateur est identifié pour porter la confirmation.
    ecritures = actions_for(company.id, allowed_modules) if user else []
    # Les actions que le serveur propose lui-même (saisie OCR) ne sont pas
    # décrites au modèle : il ne peut pas fournir un document, et un outil
    # qu'il appellerait toujours à vide ne fait que polluer son contexte.
    conversationnelles = [a for a in ecritures if a.llm_callable]
    schemas = [t.schema() for t in outils] + [a.schema() for a in conversationnelles]
    disponibles = {t.name: t for t in outils}
    actions_dispo = {a.name: a for a in conversationnelles}

    messages = [_system_message(
        company,
        with_actions=bool(conversationnelles),
        peut_relancer=any(a.name == 'relancer_client' for a in conversationnelles),
    )]
    for m in (history or [])[-MAX_HISTORY_MESSAGES:]:
        if m.get('role') in ('user', 'assistant') and m.get('content'):
            messages.append({'role': m['role'], 'content': m['content']})
    messages.append({'role': 'user', 'content': question})

    utilises = []
    donnees = []
    proposition = None
    # Un outil d'écriture a-t-il été appelé, quelle qu'en soit l'issue ? Sert au
    # contrôle des annonces d'achèvement : un refus est le cas où le modèle est
    # le plus tenté d'improviser, et c'est justement là qu'il a menti en
    # production.
    action_tentee = False

    for tour in range(MAX_TOOL_ROUNDS):
        # Tant qu'aucun outil n'a tourné, le modèle rapide suffit : il choisit
        # aussi bien les outils, et répond seul au conversationnel. Une fois des
        # données en main, on passe au modèle précis pour la rédaction.
        modele = modele_rapide if not donnees else modele_precis

        # Au dernier tour on retire les outils : le modèle doit conclure avec
        # ce qu'il a, plutôt que boucler indéfiniment.
        message = provider.chat(
            messages,
            tools=schemas if tour < MAX_TOOL_ROUNDS - 1 else None,
            model=modele,
        )
        appels = parse_tool_calls(message)

        if not appels:
            # Dernier rempart : tout montant que le modèle aurait écrit malgré
            # la consigne est confronté aux valeurs réellement calculées. Ce
            # qui ne correspond à rien ne sort pas.
            texte, montants_faux = verifier_montants(
                (message.get('content') or '').strip(), donnees,
            )
            # Un échange de chat n'écrit jamais : toute annonce d'achèvement est
            # fausse par construction. Voir apps.ai.verification.
            texte, action_mentie = verifier_action_annoncee(
                texte,
                action_tentee=action_tentee,
                proposition_en_attente=proposition is not None,
            )
            return {
                'reponse': texte,
                'action_annoncee_a_tort': action_mentie,
                'outils_utilises': utilises,
                'donnees': donnees,
                'modele': modele,
                'montants_neutralises': montants_faux,
                'action_proposee': {
                    'id': proposition.id,
                    'outil': proposition.tool,
                    'recapitulatif': proposition.summary,
                    'expire_a': proposition.expires_at.isoformat(),
                } if proposition else None,
            }

        messages.append({
            'role': 'assistant',
            'content': message.get('content') or '',
            'tool_calls': message.get('tool_calls'),
        })

        for call_id, nom, raw_args in appels:
            action = actions_dispo.get(nom)
            if action is not None:
                action_tentee = True
                # Une seule proposition par échange : deux actions enchaînées
                # sans confirmation intermédiaire seraient invalidables d'un
                # coup d'œil par l'utilisateur.
                if proposition is not None:
                    resultat = {'refus': "Une action est déjà en attente de confirmation."}
                else:
                    resultat, proposition = _propose(action, company, user, raw_args)
                    utilises.append(nom)
                messages.append({
                    'role': 'tool', 'tool_call_id': call_id, 'name': nom,
                    'content': json.dumps(resultat, ensure_ascii=False, default=str),
                })
                continue

            tool = disponibles.get(nom)
            if tool is None:
                # Outil inconnu, ou connu mais hors des modules de l'utilisateur :
                # dans les deux cas la réponse est la même — il n'existe pas.
                resultat = {'erreur': f"L'outil « {nom} » n'existe pas."}
            else:
                resultat = _execute(tool, company, raw_args, allowed_modules)
                utilises.append(nom)
                # Conservé tel quel pour l'affichage : c'est la version exacte,
                # celle que le modèle n'a pas eu l'occasion de réécrire.
                donnees.append({'outil': nom, 'resultat': resultat})

            messages.append({
                'role': 'tool',
                'tool_call_id': call_id,
                'name': nom,
                'content': json.dumps(resultat, ensure_ascii=False, default=str),
            })

    # MAX_TOOL_ROUNDS atteint sans réponse rédigée.
    raise AIUnavailable("L'assistant n'a pas réussi à formuler une réponse.")
