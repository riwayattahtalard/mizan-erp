# backend/apps/core/checks.py
"""
Contrôles de démarrage sur les secrets du déploiement.

Un serveur qui démarre avec la clé d'exemple est plus dangereux qu'un serveur
qui refuse de démarrer : la faille est silencieuse et personne ne la voit
passer. Ces contrôles s'exécutent à chaque ``manage.py`` (donc au démarrage de
Gunicorn/Daphne) et bloquent uniquement hors DEBUG.

Pour les ignorer sciemment (recette jetable) :
``python manage.py runserver --skip-checks``.
"""
from django.conf import settings
from django.core.checks import Error, Warning, register

# Valeurs livrées avec le dépôt ou trop courantes pour être un secret.
WEAK_SECRET_KEYS = {
    'your-secret-key-here',
    'django-insecure-change-me',
    'change-me',
    'secret',
}
WEAK_DB_PASSWORDS = {'postgres', 'password', 'changeme', 'change-me', ''}

MIN_SECRET_KEY_LENGTH = 50


def _in_production():
    return not getattr(settings, 'DEBUG', False) and not getattr(settings, 'TESTING', False)


@register()
def check_secret_key(app_configs, **kwargs):
    """SECRET_KEY signe les sessions, les jetons et les liens de réinitialisation."""
    if not _in_production():
        return []

    key = getattr(settings, 'SECRET_KEY', '') or ''
    errors = []
    if key in WEAK_SECRET_KEYS:
        errors.append(Error(
            "SECRET_KEY vaut la valeur d'exemple du dépôt.",
            hint="Générez-la : python -c \"from django.core.management.utils import "
                 "get_random_secret_key; print(get_random_secret_key())\", puis "
                 "renseignez SECRET_KEY dans le fichier .env du serveur.",
            id='core.E001',
        ))
    elif len(key) < MIN_SECRET_KEY_LENGTH:
        errors.append(Error(
            f'SECRET_KEY fait {len(key)} caractères, minimum {MIN_SECRET_KEY_LENGTH}.',
            hint='Une clé courte se force hors ligne à partir de la moindre session volée.',
            id='core.E002',
        ))
    return errors


@register()
def check_database_password(app_configs, **kwargs):
    """Un mot de passe Postgres par défaut annule tout le reste."""
    if not _in_production():
        return []

    password = settings.DATABASES.get('default', {}).get('PASSWORD', '')
    if password in WEAK_DB_PASSWORDS:
        return [Error(
            'Le mot de passe PostgreSQL est vide ou trop courant.',
            hint='Renseignez DB_PASSWORD dans le fichier .env du serveur.',
            id='core.E003',
        )]
    return []


@register()
def check_encryption_keys(app_configs, **kwargs):
    """Les clés de chiffrement des colonnes doivent être réelles et lisibles."""
    if not _in_production():
        return []

    from apps.core import crypto

    problems = []
    try:
        keys = crypto.load_keys()
        crypto.active_version(keys)
    except crypto.EncryptionNotConfigured as exc:
        problems.append(Error(
            f'DATA_ENCRYPTION_KEYS inutilisable : {exc}',
            hint='Voir CHIFFREMENT_DONNEES.md §4.2. Générez une clé avec '
                 '« python manage.py generate_encryption_key ».',
            id='core.E004',
        ))
        keys = {}

    try:
        crypto._pepper()
    except crypto.EncryptionNotConfigured as exc:
        problems.append(Error(
            f'BLIND_INDEX_PEPPER inutilisable : {exc}',
            hint='Générez-le avec « python manage.py generate_encryption_key ».',
            id='core.E005',
        ))

    # Une clé dérivée de SECRET_KEY lierait la lisibilité des données à une
    # valeur qu'on est censé pouvoir tourner : à interdire en production.
    if keys and keys.get(1) == crypto._dev_key():
        problems.append(Error(
            'La clé de chiffrement est la clé de développement dérivée de SECRET_KEY.',
            hint='Déclarez DATA_ENCRYPTION_KEYS dans l\'environnement du serveur.',
            id='core.E006',
        ))
    return problems


@register()
def check_key_backup_reminder(app_configs, **kwargs):
    """Rappel : une clé non sauvegardée hors serveur = perte de données garantie."""
    if not _in_production():
        return []
    if getattr(settings, 'DATA_ENCRYPTION_KEYS_BACKED_UP', False):
        return []
    return [Warning(
        "Confirmez que les clés de chiffrement sont sauvegardées HORS du serveur.",
        hint='Les perdre rend les colonnes chiffrées définitivement illisibles — '
             'aucune sauvegarde de base ne les récupère. Une fois la copie faite '
             '(gestionnaire de mots de passe + copie hors ligne), posez '
             'DATA_ENCRYPTION_KEYS_BACKED_UP=True pour retirer cet avertissement.',
        id='core.W001',
    )]


@register()
def check_api_prefixes_declared(app_configs, **kwargs):
    """
    Toute section d'API doit être rattachée à un module, ou déclarée universelle.

    ``HasModuleAccess`` refuse les préfixes inconnus (voir sa docstring). Sans ce
    contrôle, l'oubli se découvrirait en production sous la forme d'un « Vous
    n'avez pas accès à cette section » incompréhensible sur une page qui vient
    d'être livrée. Ici, il se découvre au démarrage, avec le nom du préfixe et
    la marche à suivre.

    Ce contrôle tourne aussi en développement et en test : c'est au moment où
    l'on monte la nouvelle app qu'il faut le savoir, pas au déploiement.
    """
    from django.urls import get_resolver
    from django.urls.resolvers import URLPattern, URLResolver

    from apps.core.permissions import (
        _PREFIX_MODULES, _UNSCOPED_PREFIXES, api_prefix,
    )
    from apps.users.modules import APP_MODULES

    def walk(resolver, prefix=''):
        for pattern in resolver.url_patterns:
            if isinstance(pattern, URLResolver):
                yield from walk(pattern, prefix + str(pattern.pattern))
            elif isinstance(pattern, URLPattern):
                yield prefix + str(pattern.pattern)

    try:
        routes = list(walk(get_resolver()))
    except Exception:  # configuration d'URL incomplète : un autre check le dira
        return []

    declared = set(_PREFIX_MODULES) | _UNSCOPED_PREFIXES
    # Les routes de routeur DRF portent encore leurs métacaractères (« ^contacts »,
    # « contacts\.(?P<format>…) ») : on ne retient que les segments nus, seuls
    # capables de correspondre au préfixe qu'une vraie requête présentera.
    undeclared = {
        prefix for prefix in (api_prefix(route) for route in routes)
        if prefix and prefix.replace('-', '_').isidentifier()
    } - declared

    problems = []
    if undeclared:
        problems.append(Error(
            'Sections d\'API non déclarées : ' + ', '.join(sorted(undeclared)) + '.',
            hint="Chaque préfixe /api/v1/<section>/ doit être rattaché à un module "
                 "dans _PREFIX_MODULES, ou inscrit dans _UNSCOPED_PREFIXES s'il est "
                 "volontairement accessible à tous (apps/core/permissions.py). "
                 "Sans cela, HasModuleAccess refuse l'accès à la section.",
            id='core.E007',
        ))

    # Un module cité dans _PREFIX_MODULES mais absent d'APP_MODULES ne pourra
    # jamais être coché dans l'interface : la section serait inaccessible à tout
    # utilisateur restreint, sans message d'erreur exploitable.
    known_modules = set(APP_MODULES)
    for prefix, modules in _PREFIX_MODULES.items():
        unknown = set(modules) - known_modules
        if unknown:
            problems.append(Error(
                f"La section « {prefix} » exige un module inexistant : "
                + ', '.join(sorted(unknown)) + '.',
                hint='Ajoutez-le à APP_MODULES (apps/users/modules.py) et à MODULES '
                     '(frontend/src/config/modules.ts), ou corrigez _PREFIX_MODULES.',
                id='core.E008',
            ))
    return problems


@register()
def check_audited_models_exist(app_configs, **kwargs):
    """
    Les modèles déclarés comme tracés doivent exister.

    ``apps.core.audit.MODELES_SUIVIS`` est une liste de chaînes : une faute de
    frappe y passe inaperçue et le modèle cesse simplement d'être tracé — sans
    erreur, sans message, exactement le défaut silencieux que la traçabilité
    automatique corrige. Ce contrôle transforme la faute de frappe en refus de
    démarrer.
    """
    from apps.core.audit import modeles_suivis_manquants

    manquants = modeles_suivis_manquants()
    if not manquants:
        return []
    return [Error(
        'Modèles tracés introuvables : ' + ', '.join(sorted(manquants)) + '.',
        hint="Corrigez MODELES_SUIVIS dans apps/core/audit.py. Un modèle mal "
             "orthographié n'est pas tracé, et personne ne s'en aperçoit avant "
             "d'avoir besoin de l'historique.",
        id='core.E009',
    )]


@register()
def check_protected_models_exist(app_configs, **kwargs):
    """Les pièces déclarées inaltérables doivent exister (voir core.E009)."""
    from apps.core.retention import modeles_proteges_manquants

    manquants = modeles_proteges_manquants()
    if not manquants:
        return []
    return [Error(
        'Pièces protégées introuvables : ' + ', '.join(sorted(manquants)) + '.',
        hint="Corrigez PIECES_INALTERABLES dans apps/core/retention.py. Un modèle "
             "mal orthographié n'est plus protégé, et la suppression redevient "
             "possible sans que rien ne l'indique.",
        id='core.E010',
    )]
