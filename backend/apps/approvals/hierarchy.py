"""
Résolution du responsable hiérarchique d'un demandeur.

Isolé du moteur pour une raison précise : l'organigramme vit dans les RH, et le
moteur de validation ne doit pas en dépendre. Si l'application RH n'est pas
installée — ou si l'employé n'a pas de rattachement —, la fonction renvoie une
liste vide et l'étape retombe sur son approbateur de secours.

C'est le seul endroit du module qui connaît l'existence de ``hr.Employee``.
"""
import logging

from django.apps import apps as django_apps

logger = logging.getLogger(__name__)


def manager_user_ids(company_id, user_id, level=1):
    """Comptes du responsable de rang ``level`` au-dessus de ``user_id``.

    ``level=1`` désigne le responsable direct, ``2`` le responsable de celui-ci.
    Renvoie un ensemble — vide plutôt qu'une exception : l'absence de
    rattachement est un cas de configuration courant, pas une erreur.
    """
    if not user_id or not django_apps.is_installed('apps.hr'):
        return set()

    Employee = django_apps.get_model('hr', 'Employee')
    employe = Employee.objects.filter(
        user_id=user_id, company_id=company_id,
    ).select_related('manager').first()
    if employe is None:
        return set()

    chaine = employe.chain_of_command(depth=max(level, 1))
    if len(chaine) < level:
        return set()

    responsable = chaine[level - 1]
    # Un responsable sans compte applicatif ne peut rien valider : le dire ici
    # évite de chercher pourquoi la demande reste en attente.
    if not responsable.user_id:
        logger.warning(
            "Validation : le responsable %s (employé %s) n'a pas de compte "
            "applicatif et ne peut pas approuver.",
            responsable.full_name, responsable.pk)
        return set()

    return {responsable.user_id}
