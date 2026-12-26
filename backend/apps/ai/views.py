# backend/apps/ai/views.py
"""API de l'assistant. La société est résolue côté serveur, jamais négociée."""
from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from apps.ai.actions import ActionRefused, actions_for, cancel_action, confirm_action
from apps.ai.agent import run_agent
from apps.ai.models import AIBriefing, PendingAction
from apps.ai.providers import AIUnavailable, ChatProvider
from apps.ai.tools import TOOLS_BY_NAME, tools_for
from apps.core.permissions import HasCompanyAccess
from apps.core.tenant import get_request_company_id
from apps.core.tenant import get_request_company as _company
from apps.users.modules import get_user_modules

MAX_QUESTION_LENGTH = 2000


@api_view(['GET'])
@permission_classes([IsAuthenticated, HasCompanyAccess])
def ai_status(request):
    """État de l'assistant et outils réellement disponibles pour cet utilisateur.

    Le front s'en sert pour n'afficher le chat que s'il peut fonctionner, et
    pour proposer des questions correspondant aux modules de l'utilisateur.
    """
    from django.conf import settings

    provider = ChatProvider()
    company_id = get_request_company_id(request)
    modules = get_user_modules(request.user, company_id)
    outils = tools_for(modules)
    ecritures = actions_for(company_id, modules) if company_id else []

    return Response({
        'enabled': bool(getattr(settings, 'AI_ENABLED', False)) and provider.configured,
        'model': provider.model,
        'self_hosted': True,
        'tools': [{'name': t.name, 'description': t.description} for t in outils],
        # Ce que l'assistant peut PROPOSER d'écrire. Vide = assistant en
        # lecture seule, et l'interface le dit clairement.
        'actions': [{'name': a.name, 'description': a.description} for a in ecritures],
    })


@api_view(['POST'])
@permission_classes([IsAuthenticated, HasCompanyAccess])
def ai_chat(request):
    """Pose une question à l'assistant.

    Corps : ``{question, history: [{role, content}]}``. L'historique vient du
    client : il n'influence que la formulation, jamais le périmètre des données
    — celui-ci est fixé par la société et les modules de l'utilisateur.
    """
    from django.conf import settings

    if not getattr(settings, 'AI_ENABLED', False):
        return Response({'error': "L'assistant n'est pas activé sur cette instance."},
                        status=status.HTTP_503_SERVICE_UNAVAILABLE)

    company = _company(request)
    if not company:
        return Response({'error': 'No company selected'}, status=status.HTTP_400_BAD_REQUEST)

    question = (request.data.get('question') or '').strip()
    if not question:
        return Response({'error': 'Question vide.'}, status=status.HTTP_400_BAD_REQUEST)
    if len(question) > MAX_QUESTION_LENGTH:
        return Response({'error': 'Question trop longue.'}, status=status.HTTP_400_BAD_REQUEST)

    history = request.data.get('history') or []
    if not isinstance(history, list):
        history = []

    try:
        result = run_agent(
            company,
            question,
            history=history,
            allowed_modules=get_user_modules(request.user, company.id),
            user=request.user,
        )
    except AIUnavailable as exc:
        return Response({'error': str(exc)}, status=status.HTTP_503_SERVICE_UNAVAILABLE)

    return Response(result)


def _pending(request, action_id):
    """Proposition de l'utilisateur courant, dans sa société courante."""
    company_id = get_request_company_id(request)
    if not company_id:
        return None
    return PendingAction.objects.filter(
        id=action_id, company_id=company_id, user=request.user,
    ).first()


@api_view(['POST'])
@permission_classes([IsAuthenticated, HasCompanyAccess])
def ai_action_confirm(request, action_id):
    """Exécute une action proposée par l'assistant.

    Le corps de la requête est ignoré : ce qui s'exécute est la charge utile
    préparée par le serveur au moment de la proposition. Le client ne peut donc
    pas modifier l'action entre le récapitulatif qu'il a lu et ce qui part en
    base — c'est tout l'intérêt du passage en deux temps.
    """
    pending = _pending(request, action_id)
    if not pending:
        return Response({'error': "Proposition introuvable."},
                        status=status.HTTP_404_NOT_FOUND)
    try:
        result = confirm_action(pending, request.user)
    except ActionRefused as exc:
        return Response({'error': str(exc)}, status=status.HTTP_400_BAD_REQUEST)
    except Exception:
        return Response({'error': pending.error or "L'action a échoué."},
                        status=status.HTTP_400_BAD_REQUEST)
    return Response({'statut': 'confirmee', **result})


@api_view(['POST'])
@permission_classes([IsAuthenticated, HasCompanyAccess])
def ai_action_cancel(request, action_id):
    """Abandonne une proposition sans l'exécuter."""
    pending = _pending(request, action_id)
    if not pending:
        return Response({'error': "Proposition introuvable."},
                        status=status.HTTP_404_NOT_FOUND)
    try:
        cancel_action(pending, request.user)
    except ActionRefused as exc:
        return Response({'error': str(exc)}, status=status.HTTP_400_BAD_REQUEST)
    return Response({'statut': 'annulee'})


@api_view(['GET'])
@permission_classes([IsAuthenticated, HasCompanyAccess])
def ai_action_history(request):
    """Journal des actions proposées par l'assistant : qui a demandé quoi, et l'issue."""
    company_id = get_request_company_id(request)
    rows = PendingAction.objects.filter(company_id=company_id).select_related('user')[:50]
    return Response([{
        'id': row.id,
        'outil': row.tool,
        'recapitulatif': row.summary,
        'statut': 'expired' if row.is_expired else row.status,
        'demande_par': row.user.get_full_name() or row.user.username,
        'cree_le': row.created_at,
        'resolu_le': row.resolved_at,
        'resultat': row.result,
        'erreur': row.error,
    } for row in rows])


@api_view(['GET'])
@permission_classes([IsAuthenticated, HasCompanyAccess])
def ai_briefing_today(request):
    """Briefing du matin de la société courante.

    Préparé de nuit par ``apps.ai.tasks.generate_daily_briefings`` : on ne le
    calcule pas ici. S'il n'existe pas (tâche non passée, assistant désactivé,
    journée sans signal), on répond 204 — le tableau de bord n'affiche alors
    tout simplement pas la carte, plutôt qu'une erreur qui n'appelle aucune
    action de l'utilisateur.

    ``donnees`` porte les chiffres exacts ; ``contenu`` n'est que la rédaction.
    """
    company_id = get_request_company_id(request)
    if not company_id:
        return Response({'error': 'No company selected'}, status=status.HTTP_400_BAD_REQUEST)

    from django.utils.timezone import localdate

    briefing = AIBriefing.objects.filter(
        company_id=company_id, for_date=localdate(),
    ).first()
    if not briefing:
        return Response(status=status.HTTP_204_NO_CONTENT)

    # Le briefing agrège plusieurs modules en un seul texte, impossible à
    # découper après coup. Un utilisateur qui n'a pas TOUS les modules qui l'ont
    # alimenté ne le reçoit donc pas : la carte disparaît, elle ne fuit pas.
    modules = get_user_modules(request.user, company_id)
    if modules is not None:
        for nom in briefing.tools:
            tool = TOOLS_BY_NAME.get(nom)
            if tool and tool.modules and not (tool.modules & modules):
                return Response(status=status.HTTP_204_NO_CONTENT)

    return Response({
        'date': briefing.for_date,
        'contenu': briefing.content,
        'donnees': briefing.data,
        'outils': briefing.tools,
        'modele': briefing.model,
        'genere_le': briefing.created_at,
    })


# Un scan de facture dépasse rarement quelques mégaoctets ; au-delà, c'est une
# photo non compressée qu'on refuse avant de la charger en mémoire.
MAX_DOCUMENT_SIZE = 15 * 1024 * 1024


@api_view(['POST'])
@permission_classes([IsAuthenticated, HasCompanyAccess])
def ai_ocr_purchase_invoice(request):
    """Lit une facture fournisseur et en PROPOSE la saisie.

    Le document est extrait par ``apps.purchasing.ocr`` — le même moteur que le
    formulaire d'achat, entièrement local — puis rangé dans une ``PendingAction``.
    Le modèle de langage n'intervient à aucun moment : l'OCR est déterministe,
    et une facture d'achat mal lue est une écriture comptable fausse.

    Corps : multipart ``file``, plus ``fournisseur_id`` quand le rapprochement
    automatique s'est trompé ou n'a rien trouvé.

    Ce qui sort est une proposition, pas une facture : elle se confirme par
    ``/ai/actions/<id>/confirm/``, comme toutes les autres.
    """
    from django.core.files.storage import default_storage

    from apps.ai.actions import ACTIONS_BY_NAME
    from apps.ai.models import PendingAction
    from apps.purchasing.ocr import (
        extract_text, match_supplier, parse_invoice_text, tesseract_available,
    )

    company = _company(request)
    if not company:
        return Response({'error': 'No company selected'}, status=status.HTTP_400_BAD_REQUEST)

    modules = get_user_modules(request.user, company.id)
    action = next((a for a in actions_for(company.id, modules)
                   if a.name == 'saisir_facture_achat'), None)
    if action is None:
        return Response(
            {'error': "La saisie assistée de factures d'achat n'est pas disponible "
                      "pour votre compte."},
            status=status.HTTP_403_FORBIDDEN)

    upload = request.FILES.get('file')
    if not upload:
        return Response({'error': 'Aucun fichier reçu.'}, status=status.HTTP_400_BAD_REQUEST)
    if upload.size > MAX_DOCUMENT_SIZE:
        return Response({'error': 'Fichier trop volumineux (max 15 Mo).'},
                        status=status.HTTP_400_BAD_REQUEST)

    contenu = upload.read()
    try:
        texte, methode = extract_text(contenu, upload.name)
    except Exception:
        return Response({'error': "Fichier illisible (PDF ou image attendu)."},
                        status=status.HTTP_400_BAD_REQUEST)

    if methode == 'none' or not texte.strip():
        return Response({
            'error': ("Aucun texte détecté. Ce document semble scanné et l'OCR "
                      "n'est pas installé sur le serveur (paquets tesseract-ocr "
                      "et tesseract-ocr-fra)."),
            'tesseract_available': tesseract_available(),
        }, status=status.HTTP_422_UNPROCESSABLE_ENTITY)

    champs = parse_invoice_text(texte)

    # Le fournisseur choisi par l'utilisateur prime sur le rapprochement
    # automatique : il a le document sous les yeux, pas nous.
    fournisseur_id = request.data.get('fournisseur_id')
    if not fournisseur_id:
        rapproche = match_supplier(texte, champs.get('tax_id'), company.id)
        fournisseur_id = rapproche.id if rapproche else None

    # Le justificatif est rangé maintenant : la confirmation ne recevra que des
    # données JSON, et la pièce doit exister pour être rattachée. Une
    # proposition abandonnée laisse donc un fichier orphelin — le prix à payer
    # pour ne jamais faire transiter un binaire par la charge utile.
    from django.core.files.base import ContentFile
    chemin = default_storage.save(
        f'purchase_invoices/pending/{upload.name}', ContentFile(contenu))

    try:
        prepared = action.preview(
            company, request.user,
            champs=champs, fournisseur_id=fournisseur_id,
            document=chemin, nom_document=upload.name, methode=methode,
        )
    except ActionRefused as exc:
        default_storage.delete(chemin)
        return Response({
            'error': str(exc),
            # Ce que l'OCR a tout de même lu : l'interface peut pré-remplir un
            # formulaire de correction plutôt que de tout faire ressaisir.
            'champs': champs,
            'fournisseur_id': fournisseur_id,
            'methode': methode,
        }, status=status.HTTP_422_UNPROCESSABLE_ENTITY)

    pending = PendingAction.objects.create(
        company=company, user=request.user, tool=action.name,
        payload=prepared['payload'], summary=prepared['summary'],
    )
    return Response({
        'action_proposee': {
            'id': pending.id,
            'outil': pending.tool,
            'recapitulatif': pending.summary,
            'expire_a': pending.expires_at.isoformat(),
        },
        'champs': champs,
        'methode': methode,
    }, status=status.HTTP_201_CREATED)
