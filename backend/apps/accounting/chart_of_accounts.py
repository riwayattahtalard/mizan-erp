# backend/apps/accounting/chart_of_accounts.py
"""
Plan Comptable tunisien (Système Comptable des Entreprises - SCE).

A pragmatic subset of the standard chart, sufficient to book the sales and
treasury cycle and to produce the Balance, Grand Livre, État de résultat and
Bilan. Each tuple is ``(code, name, statement)``; the SCE class is derived from
the first digit of the code.

**Les comptes d'État sont en classe 43, jamais en 44.** C'est la différence la
plus piégeuse entre le plan tunisien et le plan français, dont les codes se
ressemblent assez pour qu'on les confonde : en France la classe 44 est « État »,
en Tunisie c'est « Sociétés du groupe et associés ». Le droit de timbre et la
TVA à décaisser étaient logés en 4458 et 4456 — donc, pour un lecteur tunisien,
dans des comptes courants d'associés. Ils sont désormais en 4369 et 4365, dans
la même famille 436x que la TVA collectée et la TVA déductible.

Le sous-compte exact reste une convention de cabinet : ce qui compte est la
classe. À ajuster avec l'expert-comptable de la société si le sien diffère.
"""

# Well-known account codes referenced by the posting engine.
ACC_CLIENTS = '411'             # Clients
ACC_SUPPLIERS = '401'           # Fournisseurs
ACC_VAT_COLLECTED = '4367'      # État - TVA collectée
ACC_VAT_DEDUCTIBLE = '4366'     # État - TVA déductible
ACC_FODEC_COLLECTED = '4368'    # État - autres taxes sur CA (FODEC)
ACC_STAMP_DUTY = '4369'         # État - droit de timbre
ACC_WHT_SUFFERED = '4364'       # État - RS subie sur nos ventes (avance d'impôt)
ACC_WHT_PAYABLE = '4362'        # État - RS opérée sur les fournisseurs (à reverser)
ACC_SALES_GOODS = '707'         # Ventes de marchandises
ACC_SALES_SERVICES = '706'      # Prestations de services
ACC_BANK = '532'                # Banque
ACC_CASH = '54'                 # Caisse
ACC_RESULT = '120'              # Résultat de l'exercice

# --- Stocks --------------------------------------------------------------- #
ACC_STOCK_GOODS = '37'          # Stocks de marchandises
ACC_STOCK_VARIATION = '603'     # Variation des stocks

# --- Cycle achats -------------------------------------------------------- #
ACC_PURCHASES_GOODS = '607'     # Achats de marchandises (ligne rattachée à un article)
ACC_PURCHASES_SERVICES = '61'   # Services extérieurs (ligne sans article)
ACC_TAXES_EXPENSE = '63'        # Impôts et taxes supportés (dont le timbre subi)

# --- Immobilisations ------------------------------------------------------ #
ACC_ASSET_TANGIBLE = '22'       # Immobilisations corporelles (valeur brute)
ACC_ASSET_DEPRECIATION = '28'   # Amortissements des immobilisations
ACC_DEPRECIATION_EXPENSE = '68' # Dotations aux amortissements
ACC_DISPOSAL_EXPENSE = '675'    # Valeur comptable des immobilisations cédées
ACC_DISPOSAL_INCOME = '775'     # Produits de cession d'immobilisations

# --- Paie et notes de frais ---------------------------------------------- #
ACC_PAYROLL_EXPENSE = '64'      # Charges de personnel (brut + charges patronales)
ACC_STAFF_PAYABLE = '425'       # Personnel - rémunérations dues
ACC_SOCIAL_SECURITY = '432'     # Sécurité sociale (CNSS salariale + patronale)
ACC_STAFF_EXPENSE_CLAIMS = '4257'   # Personnel - notes de frais à rembourser
ACC_EXPENSE_CLAIMS = '62'       # Autres services extérieurs (nature par défaut des frais)

TUNISIAN_CHART = [
    # --- Classe 1 : Comptes de capitaux ---
    ('101', 'Capital social', 'equity'),
    ('110', 'Report à nouveau (solde créditeur)', 'equity'),
    ('119', 'Report à nouveau (solde débiteur)', 'equity'),
    ('120', 'Résultat de l\'exercice', 'equity'),
    ('140', 'Réserves', 'equity'),

    # --- Classe 2 : Immobilisations ---
    ('22', 'Immobilisations corporelles', 'asset'),
    ('218', 'Autres immobilisations corporelles', 'asset'),
    ('28', 'Amortissements des immobilisations', 'asset'),

    # --- Classe 3 : Stocks ---
    ('31', 'Matières premières et fournitures', 'asset'),
    ('37', 'Stocks de marchandises', 'asset'),

    # --- Classe 4 : Comptes de tiers ---
    ('401', 'Fournisseurs', 'liability'),
    ('411', 'Clients', 'asset'),
    ('4366', 'État - TVA déductible', 'asset'),
    ('4367', 'État - TVA collectée', 'liability'),
    ('4368', 'État - autres taxes sur le chiffre d\'affaires (FODEC)', 'liability'),
    ('4369', 'État - droit de timbre', 'liability'),
    ('4362', 'État - retenues à la source à reverser', 'liability'),
    ('4364', 'État - retenues à la source subies (avance d\'impôt)', 'asset'),
    ('4365', 'État - TVA à décaisser', 'liability'),
    ('432', 'Sécurité sociale (CNSS)', 'liability'),
    ('425', 'Personnel - rémunérations dues', 'liability'),
    ('4257', 'Personnel - notes de frais à rembourser', 'liability'),

    # --- Classe 5 : Comptes financiers ---
    ('532', 'Banque', 'asset'),
    ('54', 'Caisse', 'asset'),

    # --- Classe 6 : Charges ---
    ('603', 'Variation des stocks', 'expense'),
    ('607', 'Achats de marchandises', 'expense'),
    ('61', 'Services extérieurs', 'expense'),
    ('62', 'Autres services extérieurs', 'expense'),
    ('63', 'Impôts, taxes et versements assimilés', 'expense'),
    ('64', 'Charges de personnel', 'expense'),
    ('65', 'Autres charges d\'exploitation', 'expense'),
    ('66', 'Charges financières', 'expense'),
    ('68', 'Dotations aux amortissements', 'expense'),
    ('675', 'Valeur comptable des immobilisations cédées', 'expense'),

    # --- Classe 7 : Produits ---
    ('706', 'Prestations de services', 'income'),
    ('707', 'Ventes de marchandises', 'income'),
    ('75', 'Autres produits d\'exploitation', 'income'),
    ('76', 'Produits financiers', 'income'),
    ('775', 'Produits de cession d\'immobilisations', 'income'),
]


def class_of(code):
    """Return the SCE class (int 1..7) for an account code."""
    try:
        return int(code[0])
    except (ValueError, IndexError, TypeError):
        return 0


# Comptes collectifs de tiers : leurs mouvements portent un partenaire et sont
# lettrables. Le livre des tiers, la balance âgée et le reclassement des soldes
# inverses au bilan reposent tous sur ce drapeau.
RECONCILE_PREFIXES = ('40', '41')


def is_reconcile(code):
    """True si le compte est un compte collectif de tiers (client/fournisseur)."""
    return bool(code) and code.startswith(RECONCILE_PREFIXES)


def longest_prefix(code, table):
    """Valeur associée au plus long préfixe de ``code`` présent dans ``table``.

    Les tables de rubriques (bilan, résultat, flux de trésorerie) sont indexées
    par préfixe de compte : « 411 » l'emporte sur « 41 » pour le compte 41100.
    """
    for length in range(len(code), 0, -1):
        hit = table.get(code[:length])
        if hit is not None:
            return hit
    return None
