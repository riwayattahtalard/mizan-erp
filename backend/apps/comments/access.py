"""
Qui a le droit d'ouvrir, de lire et d'alimenter un fil.

Toute la sécurité du module tient dans une phrase : **on ne commente que ce
qu'on a le droit de voir**. Une mention envoie une notification portant le
libellé de l'objet ; sans ce contrôle, mentionner quelqu'un sur un bulletin de
paie lui apprendrait un salaire.
"""
from rest_framework.exceptions import NotFound, PermissionDenied

from apps.comments import registry
from apps.core.tenant import get_request_company_id
from apps.users.modules import get_user_modules


def resolve_target(request, target_key, object_id):
    """Objet visé par un fil, si l'utilisateur a le droit de le voir.

    Renvoie ``(commentable, objet, company_id)`` ou lève. On répond
    délibérément « introuvable » plutôt que « interdit » quand l'objet
    appartient à une autre société : distinguer les deux permettrait de tester
    l'existence d'un enregistrement chez un concurrent.
    """
    commentable = registry.get(target_key)
    if commentable is None:
        raise NotFound("Cette fiche n'accepte pas de discussion.")

    company_id = get_request_company_id(request, raise_exception=True)

    modules = get_user_modules(request.user, company_id)
    portee = None
    if modules is not None and commentable.module not in modules:
        if not modules & set(commentable.extra_modules):
            raise PermissionDenied("Vous n'avez pas accès à cette section.")
        portee = commentable.extra_scope

    objets = commentable.model.objects.filter(pk=object_id, company_id=company_id)
    if portee is not None:
        objets = portee(objets)
    objet = objets.first()
    if objet is None:
        raise NotFound('Enregistrement introuvable.')

    return commentable, objet, company_id


def can_moderate(request, comment):
    """Modifier ou effacer un message.

    L'auteur pour son propre message, l'administration pour tous. Un
    responsable qui efface le message d'un autre laisse une trace — le message
    reste, marqué comme supprimé — ce qui est la seule façon d'éviter qu'un fil
    de litige soit nettoyé après coup.
    """
    from apps.users.models import UserCompanyRole

    if request.user.is_superuser:
        return True
    if comment.author_id == request.user.id:
        return True
    return UserCompanyRole.objects.filter(
        user=request.user, company_id=comment.company_id, is_active=True,
        role__in=['super_admin', 'company_admin'],
    ).exists()


def mentionnables(company_id, module):
    """Comptes qu'on peut interpeller sur un fil de ce module.

    Restreint aux personnes qui ont elles-mêmes accès à la section : proposer
    dans l'autocomplétion quelqu'un qui ne pourra pas ouvrir le lien produit
    une notification frustrante et, pire, révèle l'existence du document.
    """
    from apps.users.models import User, UserCompanyRole

    roles = (UserCompanyRole.objects
             .filter(company_id=company_id, is_active=True)
             .values_list('user_id', 'role', 'allowed_modules'))

    autorises = [
        user_id for user_id, role, modules in roles
        if role in ('super_admin', 'company_admin')
        or modules is None
        or module in modules
    ]
    return User.objects.filter(id__in=autorises, is_active=True)
