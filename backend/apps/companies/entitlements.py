"""
Applications clientes souscrites par une société (entitlement d'abonnement).

À ne pas confondre avec les permissions par section (``apps.users.modules``) :

* ``Company.enabled_apps``      → « cette société a-t-elle **payé** l'app Admin ? »
* ``UserCompanyRole.allowed_modules`` → « cet utilisateur voit-il la compta ? »

Les deux se cumulent : une société abonnée à l'app Admin peut très bien y donner
un accès restreint à certains de ses utilisateurs.

``enabled_apps = None`` signifie « toutes les apps » (valeur par défaut, et
comportement des sociétés existantes avant l'introduction du champ). Une liste
restreint l'accès à ces seules clés.

Portée : il s'agit d'une **application du contrat commercial**, pas d'une
frontière de sécurité — la clé d'app est déclarée par le client (en-tête
``X-App-ID``). Ce qui protège réellement les données reste l'authentification,
le cloisonnement par société et les permissions par section.
"""

# Clé -> libellé commercial. Une clé = un produit facturable séparément.
# Les libellés sont montrés au client (message de refus au login, écran Compte
# des apps mobiles) : ce sont les noms produit, jamais des noms techniques.
CLIENT_APPS = {
    'web': "Mizan Web",
    'agent': "Mizan Terrain",
    'admin': "Mizan Direction",
}

# App supposée quand le client ne déclare rien (navigateur, anciens clients).
DEFAULT_APP = 'web'

# En-tête par lequel une app cliente s'identifie.
APP_HEADER = 'HTTP_X_APP_ID'


def normalize_apps(value):
    """
    Nettoie une valeur d'abonnement saisie (admin Django, API, import).

    Retourne ``None`` (toutes les apps) ou une liste triée de clés connues.
    Lève ``ValueError`` si une clé est inconnue, pour ne pas laisser passer
    silencieusement une faute de frappe qui ouvrirait ou fermerait un produit.
    """
    if value is None:
        return None
    unknown = sorted(set(value) - set(CLIENT_APPS))
    if unknown:
        raise ValueError(f"Applications inconnues : {', '.join(unknown)}")
    return sorted(set(value))


def get_company_apps(company_id):
    """
    Apps souscrites par une société.

    Retourne ``None`` si toutes les apps sont ouvertes, sinon un ``set`` de clés.
    Une société inconnue ou désactivée ne donne accès à rien.
    """
    if not company_id:
        return set()

    from apps.companies.models import Company
    company = Company.objects.filter(id=company_id).only('is_active', 'enabled_apps').first()
    if not company or not company.is_active:
        return set()
    if company.enabled_apps is None:
        return None
    return set(company.enabled_apps)


def company_has_app(company_id, app_key):
    """Indique si la société a souscrit à l'app demandée."""
    apps = get_company_apps(company_id)
    return True if apps is None else app_key in apps


def get_request_app(request):
    """Clé de l'app cliente déclarée par la requête (``web`` par défaut)."""
    declared = (request.META.get(APP_HEADER) or '').strip().lower()
    return declared if declared in CLIENT_APPS else DEFAULT_APP
