# backend/apps/ai/briefing.py
"""Le briefing du matin : trois phrases sur ce qui mérite l'attention aujourd'hui.

Rien de nouveau n'est calculé ici. Les chiffres viennent des mêmes outils que le
chat (``apps.ai.tools``), donc du même code que les rapports : le briefing ne
peut pas annoncer un impayé différent de celui de la page Facturation.

Le modèle n'a qu'un rôle, et c'est le seul qu'un 4B tient de façon fiable :
transformer un JSON en une phrase qu'on lit en dix secondes. Il ne choisit pas
les données, ne les agrège pas, et ce qu'il écrit repasse par
``verifier_montants`` avant d'être stocké.
"""
import json
import logging

from django.conf import settings
from django.utils.timezone import localdate

from apps.ai import tools
from apps.ai.providers import AIUnavailable, ChatProvider
from apps.ai.verification import verifier_montants

logger = logging.getLogger(__name__)

# Ce qui compose le briefing : (nom de l'outil, fonctionnalité qui le finance,
# appel). Une société qui n'a pas souscrit le stock n'a pas de ligne stock —
# ni dans les données, ni dans le texte.
SOURCES = [
    ('factures_impayees', 'billing.core', lambda company: tools.factures_impayees(company)),
    ('passages', 'field.passages', lambda company: tools.passages(company, periode='aujourdhui')),
    ('alertes_stock', 'stock.alerts', lambda company: tools.alertes_stock(company)),
    # En dernier, et volontairement : le briefing commence par l'attendu (ce
    # qu'on savait déjà) et finit par l'inattendu (ce qu'on a oublié).
    ('anomalies', 'ai.anomalies', lambda company: tools.anomalies(company)),
]

SYSTEM = """Tu es l'assistant de gestion intégré à l'ERP de « {company} ».
Tu rédiges le briefing du matin destiné au dirigeant.

Règles absolues :
- N'invente AUCUN chiffre. Tu ne peux citer que ce qui figure dans les données.
- Les montants sont DÉJÀ FORMATÉS (ex. « 35 855,775 DT »). Recopie-les à la
  virgule près. Le dinar a TROIS décimales. Ne recalcule rien, n'additionne rien.
- N'énumère pas les clients ni les articles : le détail est affiché sous ton
  texte. Donne le nombre et l'essentiel.
- Trois phrases maximum, en français, ton chaleureux mais direct.
- Commence par un bonjour. Termine sur ce qui mérite d'être traité en premier.
- Si tout est calme, dis-le simplement plutôt que de dramatiser un chiffre.
- Le bloc « anomalies » recense ce qui a été OUBLIÉ (facture jamais envoyée,
  passage jamais facturé). S'il n'est pas vide, c'est en général le plus utile
  à mentionner : c'est de l'argent ou du travail qui dort."""

PROMPT = """Voici les données de la journée du {today} :

{donnees}

Rédige le briefing."""


def collect_signals(company):
    """Résultats bruts des outils qui alimentent le briefing.

    Un outil qui échoue (module absent de l'installation, données incohérentes)
    est simplement omis : un briefing partiel vaut mieux que pas de briefing.
    """
    from apps.companies.features import company_has_feature

    signaux = []
    for nom, feature, appel in SOURCES:
        if not company_has_feature(company.id, feature):
            continue
        try:
            signaux.append({'outil': nom, 'resultat': appel(company)})
        except Exception:
            logger.exception("Briefing %s : outil %s indisponible", company.id, nom)
    return signaux


def generate_briefing(company, provider=None, today=None, save=True):
    """Produit (et range) le briefing du jour pour une société.

    Retourne l'``AIBriefing`` créé ou mis à jour, ou ``None`` s'il n'y avait
    rien à dire ou que le modèle n'a rien rendu d'exploitable.
    """
    from apps.ai.models import AIBriefing

    today = today or localdate()
    signaux = collect_signals(company)
    if not signaux:
        return None

    provider = provider or ChatProvider()
    message = provider.chat([
        {'role': 'system', 'content': SYSTEM.format(company=company.name)},
        {'role': 'user', 'content': PROMPT.format(
            today=today.strftime('%d/%m/%Y'),
            donnees=json.dumps(signaux, ensure_ascii=False, default=str, indent=1),
        )},
    ], temperature=0.3)

    # Dernier rempart, identique à celui du chat : tout montant qui ne
    # correspond à rien de calculé est remplacé par un renvoi au détail.
    texte, faux = verifier_montants((message.get('content') or '').strip(), signaux)
    if not texte:
        logger.warning("Briefing %s : le modèle n'a rien rédigé.", company.id)
        return None

    if not save:
        return AIBriefing(company=company, for_date=today, content=texte,
                          data=signaux, tools=[s['outil'] for s in signaux],
                          neutralized_amounts=faux)

    briefing, _ = AIBriefing.objects.update_or_create(
        company=company, for_date=today,
        defaults={
            'content': texte,
            'data': signaux,
            'tools': [s['outil'] for s in signaux],
            'model': getattr(settings, 'AI_MODEL', '') or provider.model,
            'neutralized_amounts': faux,
        },
    )
    notify_briefing(briefing)
    return briefing


def notify_briefing(briefing):
    """Pousse le briefing vers les dirigeants (push mobile, cloche, WebSocket).

    Le briefing n'a de valeur que lu, et il est lu à 7 h sur un téléphone, pas
    en ouvrant l'ERP. On ne cible que les rôles à accès complet : le texte
    agrège plusieurs modules et ne se découpe pas, exactement comme dans
    ``ai_briefing_today``. Un envoi qui échoue ne perd pas le briefing — il
    reste sur le tableau de bord.
    """
    from apps.notifications.models import NotificationPriority, NotificationType
    from apps.notifications.services import NotificationService
    from apps.users.modules import FULL_ACCESS_ROLES

    try:
        NotificationService.create_for_company_roles(
            company=briefing.company,
            roles=list(FULL_ACCESS_ROLES),
            title='Votre briefing du matin',
            message=briefing.content,
            notification_type=NotificationType.AI_BRIEFING,
            priority=NotificationPriority.LOW,
            action_url='/dashboard',
            related_object=briefing,
        )
    except Exception:
        logger.exception("Briefing %s : notification impossible", briefing.id)


def generate_all(today=None):
    """Briefings du jour pour toutes les sociétés qui y ont droit.

    Une société qui échoue n'interrompt pas les autres : le moteur peut être
    lent, une société peut avoir des données bancales, et le dirigeant suivant
    n'a pas à en pâtir.
    """
    from apps.companies.features import company_has_feature
    from apps.companies.models import Company

    if not getattr(settings, 'AI_ENABLED', False):
        return {'skipped': "L'assistant n'est pas activé sur cette instance."}

    provider = ChatProvider()
    if not provider.configured:
        return {'skipped': "Moteur d'IA non configuré (AI_BASE_URL / AI_MODEL)."}

    created = failed = skipped = 0
    for company in Company.objects.filter(is_active=True).only('id', 'name'):
        if not company_has_feature(company.id, 'ai.briefing'):
            skipped += 1
            continue
        try:
            briefing = generate_briefing(company, provider=provider, today=today)
        except AIUnavailable as exc:
            # Le moteur est en panne ou saturé : inutile d'insister société par
            # société, elles échoueraient toutes de la même façon.
            logger.warning("Briefings interrompus : %s", exc)
            return {'created': created, 'failed': failed, 'skipped': skipped,
                    'aborted': str(exc)}
        except Exception:
            logger.exception("Briefing impossible pour la société %s", company.id)
            failed += 1
            continue
        if briefing is None:
            skipped += 1
        else:
            created += 1
    return {'created': created, 'failed': failed, 'skipped': skipped}
