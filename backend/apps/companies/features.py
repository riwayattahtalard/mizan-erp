"""
Fonctionnalités souscrites par une société (moteur d'entitlements).

Troisième axe de l'offre commerciale, à distinguer des deux autres :

* ``Company.enabled_apps``            → « a-t-elle payé l'app Terrain ? »        (apps.companies.entitlements)
* ``UserCompanyRole.allowed_modules`` → « ce comptable voit-il le CRM ? »        (apps.users.modules)
* **ici**                             → « a-t-elle droit à la signature ? »

Principe directeur : le plan ne fait que **préremplir** un jeu de fonctionnalités,
il ne le verrouille pas. ``Company.feature_overrides`` permet d'activer ou de
couper n'importe quelle clé pour n'importe quelle société — vente à la carte,
pilote, promo à durée limitée — sans changer de plan et sans redéploiement.

Toute vérification d'abonnement passe par ce registre. Un ``if company.plan ==
'enterprise'`` dans une vue métier est un bug : il rend la grille tarifaire
impossible à faire évoluer sans toucher au code.

Voir OFFRE_ET_ABONNEMENTS.md pour la grille commerciale correspondante.
"""
from dataclasses import dataclass, field as dc_field

from django.utils.dateparse import parse_date
from django.utils.timezone import now

# --------------------------------------------------------------------------
# Modes de dégradation
# --------------------------------------------------------------------------
# Ce qui arrive quand la société n'a PAS la fonctionnalité. Jamais une erreur
# brute : une fonction qu'on cache ne se vend pas, une fonction qui plante
# fait fuir.
HIDDEN = 'hidden'      # absente du menu et de l'API
TEASER = 'teaser'      # visible, grisée, clic -> page d'offre
READONLY = 'readonly'  # consultable, non modifiable
QUOTA = 'quota'        # utilisable jusqu'à un plafond, puis blocage doux

MODES = (HIDDEN, TEASER, READONLY, QUOTA)


@dataclass(frozen=True)
class Feature:
    """Une fonctionnalité vendable.

    ``mode``        : comportement quand elle n'est pas souscrite.
    ``visible_from``: plan à partir duquel on la met en avant (mode ``teaser``).
                      En dessous, elle reste totalement masquée — inutile de
                      vanter la gestion de tournées à un indépendant seul.
    ``module``      : section de l'app, pour regrouper l'affichage et croiser
                      avec les permissions par section.
    """
    key: str
    label: str
    module: str
    mode: str = TEASER
    visible_from: str = None
    description: str = ''


# --------------------------------------------------------------------------
# Registre
# --------------------------------------------------------------------------
_ALL = [
    # Facturation, devis & encaissement
    Feature('billing.core', "Devis, factures et avoirs", 'billing', QUOTA),
    Feature('billing.legal', "Numérotation légale et verrouillage", 'billing', HIDDEN),
    Feature('billing.templates', "Personnalisation des documents", 'billing'),
    Feature('billing.delivery_notes', "Bons de livraison", 'billing'),
    Feature('billing.recurring', "Facturation récurrente", 'billing'),
    Feature('billing.reminders', "Relances d'impayés automatiques", 'billing'),
    Feature('billing.reminders_whatsapp', "Relance WhatsApp en un clic", 'billing'),
    Feature('billing.portal', "Portail client", 'billing'),
    Feature('billing.online_payment', "Paiement en ligne", 'billing'),
    Feature('billing.esign', "Signature électronique à distance", 'billing', visible_from='starter'),
    Feature('billing.tracking', "Accusé d'ouverture des devis", 'billing', visible_from='starter'),
    Feature('billing.multicurrency', "Multi-devise", 'billing', visible_from='starter'),
    Feature('billing.pricelists', "Grilles tarifaires", 'billing', visible_from='starter'),
    Feature('billing.multilang_pdf', "Documents multilingues", 'billing', visible_from='starter'),
    Feature('billing.teif', "E-facturation TEIF / TTN", 'billing', visible_from='starter'),

    # Clients & CRM
    Feature('hr.employees', "Dossiers du personnel", 'hr'),
    Feature('hr.attendance', "Pointage et temps de travail", 'hr'),
    Feature('hr.leave', "Congés et absences", 'hr'),
    Feature('hr.payroll', "Bulletins de paie", 'hr', visible_from='starter'),
    Feature('hr.declarations', "Déclarations sociales (CNSS, employeur)", 'hr', visible_from='starter'),
    Feature('hr.recruitment', "Recrutement et intégration", 'hr', visible_from='starter'),
    Feature('crm.contacts', "Répertoire clients", 'contacts', HIDDEN),
    Feature('crm.sites', "Sites et agences par client", 'sites'),
    Feature('crm.pipeline', "Pipeline commercial", 'crm', visible_from='free'),
    Feature('crm.leadforms', "Formulaires de capture de leads", 'crm', visible_from='starter'),
    Feature('crm.campaigns', "Campagnes email et suivi d'ouverture", 'crm', visible_from='starter'),
    Feature('crm.ocr', "OCR de documents", 'crm', visible_from='starter'),

    # Terrain
    Feature('field.planning', "Planning des interventions", 'planning', visible_from='free'),
    Feature('field.passages', "Passages et pointage QR", 'passages', visible_from='free'),
    Feature('field.billing', "Facturation des passages", 'passages', visible_from='free'),
    Feature('field.reports', "Rapports d'intervention", 'passages', visible_from='free'),
    Feature('helpdesk.core', "Assistance et tickets", 'helpdesk', visible_from='free'),
    Feature('field.maps', "Carte et géolocalisation", 'planning', visible_from='starter'),
    Feature('field.routing', "Optimisation de tournées", 'planning', visible_from='starter'),
    Feature('fleet.core', "Parc automobile", 'fleet', visible_from='starter'),

    # Point de vente
    Feature('pos.core', "Point de vente", 'pos', visible_from='starter'),
    Feature('pos.restaurant', "Restauration : salle et cuisine", 'pos', visible_from='starter'),


    # Projets & rentabilité
    Feature('projects.core', "Projets et chantiers", 'projects', visible_from='starter'),
    Feature('projects.tasks', "Tâches et jalons", 'projects', visible_from='starter'),
    Feature('projects.time', "Suivi du temps", 'projects', visible_from='starter'),
    Feature('projects.profitability', "Rentabilité et marge", 'projects', visible_from='starter'),
    Feature('projects.expenses', "Notes de frais", 'projects', visible_from='starter'),

    # Comptabilité & fiscal
    Feature('accounting.books', "Livre des recettes et des achats", 'accounting', HIDDEN),
    Feature('accounting.core', "Comptabilité en partie double", 'accounting', visible_from='starter'),
    Feature('accounting.reports', "États financiers", 'accounting', visible_from='starter'),
    Feature('accounting.bank', "Relevés bancaires et rapprochement", 'accounting', visible_from='starter'),
    Feature('accounting.budgets', "Budgets et suivi des engagements", 'accounting', visible_from='starter'),
    Feature('accounting.tej_rs', "Retenues à la source et export TEJ", 'accounting', visible_from='free'),
    Feature('fiscal.deadlines', "Échéances fiscales", 'accounting', HIDDEN),
    Feature('fiscal.estimates', "Estimation des charges et alertes de seuil", 'accounting', HIDDEN),

    # Achats, stock & catalogue
    Feature('articles.core', "Catalogue d'articles", 'articles', HIDDEN),
    Feature('purchasing.core', "Achats fournisseurs", 'purchasing'),
    Feature('stock.core', "Gestion de stock", 'stock', visible_from='starter'),
    Feature('stock.alerts', "Alertes de seuil de stock", 'stock', visible_from='starter'),

    # Collaboration
    Feature('messaging.chat', "Messagerie interne", 'messaging', visible_from='free'),
    Feature('messaging.comments', "Discussions sur les fiches", 'messaging', visible_from='free'),
    Feature('messaging.push', "Notifications push", 'messaging', HIDDEN),
    Feature('messaging.calls', "Appels audio et vidéo", 'messaging', visible_from='starter'),

    # Intelligence artificielle
    Feature('ai.assistant', "Assistant IA", 'ai', visible_from='free'),
    Feature('ai.briefing', "Briefing quotidien du dirigeant", 'ai', visible_from='starter'),
    Feature('ai.anomalies', "Détection d'anomalies", 'ai', visible_from='starter'),
    Feature('ai.verification', "Vérification automatique de documents", 'ai', visible_from='starter'),
    Feature('ai.categorization', "Catégorisation automatique des dépenses", 'ai', visible_from='starter'),
    Feature('ai.actions', "Actions IA et saisie en langage naturel", 'ai', visible_from='professional'),

    # Plateforme
    Feature('platform.multi_company', "Multi-sociétés", 'my_companies', visible_from='starter'),
    Feature('platform.permissions', "Permissions par section", 'users'),
    Feature('platform.approvals', "Circuits de validation", 'users', visible_from='starter'),
    # Au palier du CRM, où ces champs vivaient déjà sans barrière : consolider
    # le mécanisme ne doit retirer la capacité à aucun client existant.
    Feature('platform.custom_fields', "Champs personnalisés", 'companies', visible_from='free'),
    Feature('platform.automations', "Règles d'automatisation", 'companies', visible_from='starter'),
    Feature('platform.reports', "Rapports paramétrables", 'analytics', visible_from='starter'),
    Feature('platform.import', "Import de données", 'companies'),
    Feature('platform.export', "Export complet des données", 'companies', HIDDEN),
    Feature('platform.ged', "GED : dossiers, versions et conservation", 'documents', visible_from='starter'),
    Feature('platform.api', "API publique et webhooks", 'companies', visible_from='starter'),
    Feature('platform.audit', "Journal d'audit", 'users', visible_from='professional'),
    Feature('platform.branding', "Marque blanche", 'companies', HIDDEN),
]

FEATURES = {f.key: f for f in _ALL}


# --------------------------------------------------------------------------
# Plans
# --------------------------------------------------------------------------
# Ordre croissant : chaque plan hérite de tout ce que contient le précédent.
# Les clés techniques sont celles déjà en base — seul ``free`` est nouveau.
PLAN_ORDER = ('free', 'starter', 'professional', 'enterprise')

PLAN_LABELS = {
    'free': "Mizan Essentiel",
    'starter': "Mizan Pro",
    'professional': "Mizan Business",
    'enterprise': "Mizan Entreprise",
}

# Fonctionnalités AJOUTÉES par chaque plan (cumulatif via PLAN_ORDER).
PLAN_ADDS = {
    'free': {
        'billing.core', 'billing.legal',
        'crm.contacts',
        'articles.core',
        'accounting.books', 'fiscal.deadlines', 'fiscal.estimates',
        'platform.export',
    },
    'starter': {
        'hr.employees', 'hr.attendance', 'hr.leave',
        'billing.templates', 'billing.delivery_notes', 'billing.recurring',
        'billing.reminders', 'billing.reminders_whatsapp', 'billing.portal',
        'billing.online_payment',
        'crm.sites', 'crm.pipeline',
        'field.planning', 'field.passages', 'field.billing', 'field.reports',
        'helpdesk.core',
        'accounting.tej_rs',
        'purchasing.core',
        'messaging.chat', 'messaging.push', 'messaging.comments',
        'platform.permissions', 'platform.import',
        'platform.ged',
        'platform.custom_fields',
    },
    'professional': {
        'hr.payroll', 'hr.declarations',
        'hr.recruitment',
        'platform.approvals',
        'platform.automations',
        'platform.reports',
        'billing.esign', 'billing.tracking', 'billing.multicurrency',
        'billing.multilang_pdf', 'billing.teif',
        'billing.pricelists',
        'crm.leadforms', 'crm.campaigns', 'crm.ocr',
        'field.maps', 'field.routing',
        'fleet.core',
        'pos.core', 'pos.restaurant',
        'projects.core', 'projects.tasks', 'projects.time',
        'projects.profitability', 'projects.expenses',
        'accounting.core', 'accounting.reports', 'accounting.bank',
        'accounting.budgets',
        'stock.core', 'stock.alerts',
        'messaging.calls',
        'ai.assistant', 'ai.briefing', 'ai.anomalies',
        'ai.verification', 'ai.categorization',
        'platform.multi_company',
    },
    'enterprise': {
        'ai.actions',
        'platform.api', 'platform.audit', 'platform.branding',
    },
}


def _build_plan_features():
    cumulative, out = set(), {}
    for plan in PLAN_ORDER:
        cumulative = cumulative | PLAN_ADDS.get(plan, set())
        out[plan] = frozenset(cumulative)
    return out


PLAN_FEATURES = _build_plan_features()

# Quotas. ``None`` = illimité. Voir OFFRE_ET_ABONNEMENTS.md § 6.
PLAN_QUOTAS = {
    'free': {
        'users': 1, 'storage_mb': 1024, 'sales_documents_per_month': 20,
        'sites_per_contact': 1, 'api_requests_per_day': 0, 'ai_requests_per_month': 0,
    },
    'starter': {
        'users': 5, 'storage_mb': 10240, 'sales_documents_per_month': None,
        'sites_per_contact': 10, 'api_requests_per_day': 0, 'ai_requests_per_month': 0,
    },
    'professional': {
        'users': 15, 'storage_mb': 51200, 'sales_documents_per_month': None,
        'sites_per_contact': None, 'api_requests_per_day': 0, 'ai_requests_per_month': 500,
    },
    'enterprise': {
        'users': None, 'storage_mb': 204800, 'sales_documents_per_month': None,
        'sites_per_contact': None, 'api_requests_per_day': 50000, 'ai_requests_per_month': 5000,
    },
}

DEFAULT_PLAN = 'starter'  # plan des sociétés historiques, avant l'offre gratuite


# --------------------------------------------------------------------------
# Dérogations par société
# --------------------------------------------------------------------------
def normalize_overrides(value):
    """
    Nettoie et valide ``Company.feature_overrides``.

    Formats acceptés par clé :
        "billing.esign": true
        "ai.actions": {"enabled": true, "until": "2026-12-31", "note": "promo"}

    Lève ``ValueError`` sur une clé inconnue : une faute de frappe ouvrirait ou
    fermerait silencieusement un produit facturé.
    """
    if not value:
        return {}
    if not isinstance(value, dict):
        raise ValueError("Les dérogations doivent être un objet {clé: valeur}.")

    unknown = sorted(set(value) - set(FEATURES))
    if unknown:
        raise ValueError(f"Fonctionnalités inconnues : {', '.join(unknown)}")

    cleaned = {}
    for key, raw in value.items():
        if isinstance(raw, bool):
            cleaned[key] = {'enabled': raw}
            continue
        if not isinstance(raw, dict) or 'enabled' not in raw:
            raise ValueError(f"« {key} » : attendu un booléen ou un objet avec « enabled ».")
        entry = {'enabled': bool(raw['enabled'])}
        until = raw.get('until')
        if until:
            if not parse_date(str(until)):
                raise ValueError(f"« {key} » : date « until » invalide (attendu AAAA-MM-JJ).")
            entry['until'] = str(until)
        if raw.get('note'):
            entry['note'] = str(raw['note'])
        cleaned[key] = entry
    return cleaned


def _override_active(entry):
    """Une dérogation expirée est ignorée, comme si elle n'existait pas."""
    until = entry.get('until')
    if not until:
        return True
    parsed = parse_date(str(until))
    return bool(parsed and parsed >= now().date())


# --------------------------------------------------------------------------
# Résolution
# --------------------------------------------------------------------------
def resolve_features(plan, overrides=None):
    """Fonctionnalités actives pour un plan et un jeu de dérogations.

    Fonction pure : testable et utilisable hors base (simulateur d'offre,
    page tarifs publique, commandes d'administration).
    """
    active = set(PLAN_FEATURES.get(plan, PLAN_FEATURES[DEFAULT_PLAN]))
    for key, entry in (overrides or {}).items():
        if key not in FEATURES or not _override_active(entry):
            continue
        active.add(key) if entry.get('enabled') else active.discard(key)
    return active


def _company(company_id):
    if not company_id:
        return None
    from apps.companies.models import Company
    return Company.objects.filter(id=company_id).only(
        'id', 'is_active', 'plan', 'feature_overrides',
    ).first()


def get_company_features(company_id):
    """Clés actives pour une société. Société inconnue ou désactivée : rien.

    Une requête par appel, sur trois colonnes — même coût que
    ``get_company_apps``. À mettre en cache le jour où le profilage le montre,
    pas avant : un abonnement en cache est un abonnement faux.
    """
    company = _company(company_id)
    if not company or not company.is_active:
        return set()
    return resolve_features(company.plan, company.feature_overrides)


def company_has_feature(company_id, key):
    """La société a-t-elle droit à cette fonctionnalité ?"""
    return key in get_company_features(company_id)


def feature_state(company_id, key):
    """État détaillé d'une fonctionnalité, pour piloter l'affichage.

    Retourne ``{'key', 'label', 'enabled', 'mode', 'source', 'required_plan'}``
    où ``mode`` vaut ``'enabled'`` quand elle est acquise, sinon le mode de
    dégradation à appliquer (``hidden`` si elle ne doit même pas être évoquée
    au plan actuel).
    """
    feature = FEATURES.get(key)
    if feature is None:
        return {'key': key, 'label': key, 'enabled': False, 'mode': HIDDEN,
                'source': 'unknown', 'required_plan': None}

    company = _company(company_id)
    plan = company.plan if company else DEFAULT_PLAN
    overrides = (company.feature_overrides if company else None) or {}
    enabled = key in resolve_features(plan, overrides)

    if enabled:
        source = 'override' if key in overrides and _override_active(overrides[key]) else 'plan'
        return {'key': key, 'label': feature.label, 'enabled': True, 'mode': 'enabled',
                'source': source, 'required_plan': None}

    # Une dérogation qui coupe explicitement la fonctionnalité est une décision
    # de l'éditeur, pas un manque à vendre : la laisser en teaser proposerait au
    # client d'acheter ce qu'on vient de lui retirer. Elle disparaît donc, comme
    # si l'offre ne l'avait jamais contenue.
    coupee = key in overrides and _override_active(overrides[key]) \
        and not overrides[key].get('enabled')

    return {
        'key': key,
        'label': feature.label,
        'enabled': False,
        'mode': feature.mode if _is_visible(feature, plan) and not coupee else HIDDEN,
        'source': 'override' if key in overrides else 'plan',
        'required_plan': required_plan(key),
    }


def _is_visible(feature, plan):
    """Faut-il seulement évoquer cette fonctionnalité au plan courant ?"""
    if feature.mode == HIDDEN:
        return False
    if not feature.visible_from:
        return True
    try:
        return PLAN_ORDER.index(plan) >= PLAN_ORDER.index(feature.visible_from)
    except ValueError:
        return True


def required_plan(key):
    """Plan le plus bas qui inclut cette fonctionnalité (``None`` si aucun)."""
    for plan in PLAN_ORDER:
        if key in PLAN_FEATURES[plan]:
            return plan
    return None


def get_company_quotas(company_id):
    """Quotas applicables, dérogations d'abonnement comprises.

    Les limites négociées au contrat (``CompanySubscription``) l'emportent sur
    celles du plan : c'est le commercial qui a le dernier mot, pas la grille.
    """
    company = _company(company_id)
    plan = company.plan if company else DEFAULT_PLAN
    quotas = dict(PLAN_QUOTAS.get(plan, PLAN_QUOTAS[DEFAULT_PLAN]))

    subscription = getattr(company, 'subscription', None) if company else None
    if subscription and subscription.status == 'active':
        for quota_key, sub_field in (('users', 'user_limit'),
                                     ('storage_mb', 'storage_limit_mb'),
                                     ('api_requests_per_day', 'api_requests_limit')):
            value = getattr(subscription, sub_field, None)
            if value:
                quotas[quota_key] = value
    return quotas


def get_quota(company_id, quota_key):
    """Plafond pour un quota donné. ``None`` = illimité."""
    return get_company_quotas(company_id).get(quota_key)


def quota_exceeded(company_id, quota_key, current):
    """Le plafond est-il atteint ? Un quota illimité ou nul en base ne bloque pas."""
    limit = get_quota(company_id, quota_key)
    return limit is not None and current >= limit


def describe_company(company_id):
    """Vue complète de l'abonnement, pour l'API et les écrans d'administration."""
    company = _company(company_id)
    plan = company.plan if company else DEFAULT_PLAN
    active = get_company_features(company_id)
    states = {key: feature_state(company_id, key) for key in FEATURES}
    return {
        'plan': plan,
        'plan_label': PLAN_LABELS.get(plan, plan),
        'features': sorted(active),
        'states': {k: v for k, v in states.items() if v['mode'] != HIDDEN or v['enabled']},
        'quotas': get_company_quotas(company_id),
    }
