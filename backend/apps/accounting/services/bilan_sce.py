# backend/apps/accounting/services/bilan_sce.py
"""
Bilan au format du Système Comptable des Entreprises tunisien (SCE, NC 01).

La norme comptable tunisienne NC 01 impose une présentation par rubriques (et
non une simple liste de comptes) :

    ACTIFS                                  Brut | Amort. & prov. | Net N | Net N-1
      Actifs non courants
        Immobilisations incorporelles / corporelles / financières
        Autres actifs non courants
      Actifs courants
        Stocks, Clients et comptes rattachés, Autres actifs courants,
        Placements, Liquidités et équivalents de liquidités

    CAPITAUX PROPRES ET PASSIFS                                Net N | Net N-1
      Capitaux propres : capital, réserves, résultats reportés,
                         résultat de l'exercice
      Passifs non courants : emprunts, provisions
      Passifs courants : fournisseurs, autres passifs courants,
                         concours bancaires

Trois règles portent la justesse du calcul :

1. **Le résultat est borné à l'exercice.** Les classes 6 et 7 sont sommées sur
   [début d'exercice, ``as_of``] ; leur cumul antérieur alimente les
   « Résultats reportés ». Sans ce bornage le bilan afficherait, dès le
   deuxième exercice, un résultat cumulé depuis l'origine.
2. **Aucun montant ne disparaît.** Un compte dont le code ne correspond à
   aucune rubrique connue est reclassé d'après sa classe SCE, son ``statement``
   puis le sens de son solde, et signalé dans ``unclassified``.
3. **Les comptes de tiers sont reclassés d'après le sens du solde**, partenaire
   par partenaire pour les comptes lettrables : un client créditeur (avance
   reçue) figure au passif, un fournisseur débiteur à l'actif.

Le solde éventuellement porté au compte de résultat (120) est rattaché aux
résultats reportés : le résultat de l'exercice affiché provient exclusivement
des classes 6 et 7, ce qui interdit tout double comptage le jour où des
écritures de clôture seront passées.
"""
from datetime import date, timedelta
from decimal import Decimal

from django.db.models import Sum

from apps.core.money import to_millime
from apps.accounting.chart_of_accounts import longest_prefix as _longest_prefix

ZERO = Decimal('0.000')

# --------------------------------------------------------------------------- #
# Structure normalisée du bilan (NC 01)
# --------------------------------------------------------------------------- #
ACTIF_SECTIONS = [
    ('actifs_non_courants', 'Actifs non courants', [
        ('immo_incorporelles', 'Immobilisations incorporelles'),
        ('immo_corporelles', 'Immobilisations corporelles'),
        ('immo_financieres', 'Immobilisations financières'),
        ('autres_actifs_nc', 'Autres actifs non courants'),
    ]),
    ('actifs_courants', 'Actifs courants', [
        ('stocks', 'Stocks'),
        ('clients', 'Clients et comptes rattachés'),
        ('autres_actifs_courants', 'Autres actifs courants'),
        ('placements', 'Placements et autres actifs financiers'),
        ('liquidites', 'Liquidités et équivalents de liquidités'),
    ]),
]

PASSIF_SECTIONS = [
    ('capitaux_propres', 'Capitaux propres', [
        ('capital', 'Capital social'),
        ('reserves', 'Réserves et primes liées au capital'),
        ('autres_capitaux', 'Autres capitaux propres'),
        ('resultats_reportes', 'Résultats reportés'),
        ('resultat_exercice', "Résultat de l'exercice"),
    ]),
    ('passifs_non_courants', 'Passifs non courants', [
        ('emprunts', 'Emprunts et dettes financières'),
        ('provisions_nc', 'Provisions pour risques et charges'),
    ]),
    ('passifs_courants', 'Passifs courants', [
        ('fournisseurs', 'Fournisseurs et comptes rattachés'),
        ('autres_passifs_courants', 'Autres passifs courants'),
        ('concours_bancaires', 'Concours bancaires et autres passifs financiers'),
    ]),
]

# rubrique -> ('actif' | 'passif'), dérivé de la structure ci-dessus.
RUBRIQUE_SIDE = {
    rubrique_key: side
    for side, sections in (('actif', ACTIF_SECTIONS), ('passif', PASSIF_SECTIONS))
    for _, _, rubriques in sections
    for rubrique_key, _ in rubriques
}

# Comptes soustractifs : ils s'imputent dans la colonne « Amortissements et
# provisions » de la rubrique qu'ils viennent diminuer, jamais au passif.
CONTRA_PREFIXES = {
    '280': 'immo_incorporelles',
    '281': 'immo_incorporelles',
    '282': 'immo_corporelles',
    '283': 'immo_corporelles',
    '28': 'immo_corporelles',   # plan abrégé : « Amortissements des immobilisations »
    '290': 'immo_incorporelles',
    '291': 'immo_incorporelles',
    '292': 'immo_corporelles',
    '295': 'immo_financieres',
    '296': 'immo_financieres',
    '29': 'immo_corporelles',
    '39': 'stocks',
    '491': 'clients',
    '49': 'autres_actifs_courants',
    '59': 'placements',
}

# Rattachement des comptes de bilan aux rubriques (le préfixe le plus long gagne).
PREFIX_RUBRIQUE = {
    # Classe 1 — capitaux propres et passifs non courants
    '10': 'capital',
    '11': 'reserves',
    '110': 'resultats_reportes',
    '119': 'resultats_reportes',
    '12': 'resultats_reportes',   # solde éventuel du compte de résultat
    '13': 'autres_capitaux',
    '14': 'reserves',
    '15': 'provisions_nc',
    '16': 'emprunts',
    '17': 'emprunts',
    '18': 'autres_capitaux',
    # Classe 2 — immobilisations
    '20': 'immo_incorporelles',
    '21': 'immo_incorporelles',
    '22': 'immo_corporelles',
    '23': 'immo_corporelles',
    '24': 'immo_corporelles',
    '25': 'immo_financieres',
    '26': 'immo_financieres',
    '27': 'autres_actifs_nc',
    # Classe 3 — stocks
    '3': 'stocks',
    # Classe 4 — tiers. Les comptes d'État, de personnel et de régularisation
    # sont rattachés aux passifs courants puis basculés à l'actif par le jeu de
    # SIGN_FLIP lorsqu'ils sont débiteurs (TVA déductible, RS subie…).
    '40': 'fournisseurs',
    '41': 'clients',
    '42': 'autres_passifs_courants',
    '43': 'autres_passifs_courants',
    '44': 'autres_passifs_courants',
    '45': 'autres_passifs_courants',
    '46': 'autres_passifs_courants',
    '47': 'autres_actifs_courants',
    '48': 'autres_actifs_courants',
    # Classe 5 — financiers
    '50': 'placements',
    '51': 'liquidites',
    '52': 'concours_bancaires',
    '53': 'liquidites',
    '54': 'liquidites',
    '55': 'liquidites',
    '58': 'liquidites',
}

# Rubriques dont le contenu bascule de côté quand le solde s'inverse : un client
# créditeur est une dette, un fournisseur débiteur une créance, une banque
# créditrice un concours bancaire.
SIGN_FLIP = {
    'clients': 'autres_passifs_courants',
    'fournisseurs': 'autres_actifs_courants',
    'liquidites': 'concours_bancaires',
    'placements': 'concours_bancaires',
    'concours_bancaires': 'liquidites',
    'autres_actifs_courants': 'autres_passifs_courants',
    'autres_passifs_courants': 'autres_actifs_courants',
}


# Rubriques toujours présentées, même à zéro : le lecteur doit voir la ligne.
ALWAYS_SHOWN = {'resultat_exercice'}


# --------------------------------------------------------------------------- #
# Exercice comptable
# --------------------------------------------------------------------------- #
def fiscal_year_bounds(company, as_of):
    """
    Bornes de l'exercice contenant ``as_of``.

    On privilégie l'exercice déclaré dans ``fiscal.FiscalYear`` (il gère les
    exercices décalés et les clôtures) ; à défaut on reconstruit une fenêtre de
    douze mois à partir de la date anniversaire ``Company.fiscal_year_start``.
    """
    from apps.fiscal.models import FiscalYear

    fy = (FiscalYear.objects
          .filter(company=company, start_date__lte=as_of, end_date__gte=as_of)
          .order_by('-start_date').first())
    if fy:
        return fy.start_date, fy.end_date, fy.name

    # ``Company.fiscal_year_start`` peut encore être une chaîne (valeur par
    # défaut du modèle) tant que l'objet n'a pas été relu depuis la base.
    anchor = getattr(company, 'fiscal_year_start', None)
    if isinstance(anchor, str):
        try:
            anchor = date.fromisoformat(anchor)
        except ValueError:
            anchor = None
    month, day = (anchor.month, anchor.day) if anchor else (1, 1)
    try:
        start = date(as_of.year, month, day)
    except ValueError:            # 29 février : on retombe sur l'année civile
        month, day = 1, 1
        start = date(as_of.year, 1, 1)
    if start > as_of:
        start = date(as_of.year - 1, month, day)
    end = date(start.year + 1, month, day) - timedelta(days=1)
    label = str(start.year) if (month, day) == (1, 1) else \
        f"{start.strftime('%d/%m/%Y')} - {end.strftime('%d/%m/%Y')}"
    return start, end, label


# --------------------------------------------------------------------------- #
# Collecte des soldes
# --------------------------------------------------------------------------- #
def _balance_rows(company, as_of):
    """
    Un enregistrement par compte de bilan (classes 1 à 5) à la date ``as_of``.

    Les comptes lettrables (clients / fournisseurs) sont éclatés par partenaire
    puis regroupés en deux paquets — partenaires débiteurs et partenaires
    créditeurs — afin que le reclassement au bilan se fasse au niveau du tiers
    et non au niveau du compte collectif.
    """
    from apps.accounting.models import JournalEntryLine

    # Tout ce qui n'est pas un compte de gestion appartient au bilan : on exclut
    # les classes 6 et 7 plutôt que de filtrer sur les classes 1 à 5, pour qu'un
    # compte mal typé à l'import soit reclassé plutôt qu'oublié.
    base = JournalEntryLine.objects.filter(
        entry__company=company, entry__is_posted=True, entry__date__lte=as_of,
    ).exclude(account__account_class__in=(6, 7))

    rows = []
    simple = base.filter(account__reconcile=False).values(
        'account__code', 'account__name', 'account__account_class', 'account__statement',
    ).annotate(debit=Sum('debit'), credit=Sum('credit'))
    for a in simple:
        rows.append({
            'code': a['account__code'] or '',
            'name': a['account__name'] or '',
            'klass': a['account__account_class'],
            'statement': a['account__statement'],
            'balance': to_millime(a['debit']) - to_millime(a['credit']),
        })

    # Comptes de tiers : agrégation par (compte, partenaire) puis répartition.
    by_account = {}
    reconciled = base.filter(account__reconcile=True).values(
        'account__code', 'account__name', 'account__account_class',
        'account__statement', 'partner_id',
    ).annotate(debit=Sum('debit'), credit=Sum('credit'))
    for a in reconciled:
        code = a['account__code'] or ''
        bucket = by_account.setdefault(code, {
            'name': a['account__name'] or '',
            'klass': a['account__account_class'],
            'statement': a['account__statement'],
            'debtor': ZERO, 'creditor': ZERO,
        })
        balance = to_millime(a['debit']) - to_millime(a['credit'])
        if balance >= ZERO:
            bucket['debtor'] += balance
        else:
            bucket['creditor'] += balance

    for code, bucket in by_account.items():
        for side_key, amount in (('debtor', bucket['debtor']), ('creditor', bucket['creditor'])):
            if amount == ZERO:
                continue
            rows.append({
                'code': code,
                'name': bucket['name'] if side_key == 'debtor' else f"{bucket['name']} (solde inverse)",
                'klass': bucket['klass'],
                'statement': bucket['statement'],
                'balance': amount,
            })
    return rows


def _result_between(company, date_from, date_to):
    """Produits (classe 7) - charges (classe 6) sur la période, bornes incluses."""
    from apps.accounting.models import JournalEntryLine

    qs = JournalEntryLine.objects.filter(
        entry__company=company, entry__is_posted=True,
        entry__date__lte=date_to, account__account_class__in=(6, 7),
    )
    if date_from is not None:
        qs = qs.filter(entry__date__gte=date_from)

    # Résultat = somme des soldes créditeurs des classes 6 et 7 : la classe 7
    # (produits, naturellement créditrice) l'augmente, la classe 6 (charges,
    # naturellement débitrice) le diminue.
    agg = qs.aggregate(debit=Sum('debit'), credit=Sum('credit'))
    return to_millime(to_millime(agg['credit']) - to_millime(agg['debit']))


# --------------------------------------------------------------------------- #
# Classement d'un compte
# --------------------------------------------------------------------------- #
def _result_account_between(company, date_from, date_to):
    """
    Mouvements du compte de résultat (12x) sur la période, en solde créditeur.

    C'est là que l'écriture de clôture dépose le résultat de l'exercice. Le lire
    sur la fenêtre de l'exercice — et non depuis l'origine — évite de confondre
    le résultat de l'année avec les résultats antérieurs non encore affectés.
    """
    from apps.accounting.models import JournalEntryLine

    qs = JournalEntryLine.objects.filter(
        entry__company=company, entry__is_posted=True,
        entry__date__lte=date_to, account__code__startswith='12',
    )
    if date_from is not None:
        qs = qs.filter(entry__date__gte=date_from)

    agg = qs.aggregate(debit=Sum('debit'), credit=Sum('credit'))
    return to_millime(to_millime(agg['credit']) - to_millime(agg['debit']))


def _classify(row):
    """
    Rubrique d'un compte -> ``(rubrique, is_contra, fallback)``.

    ``fallback`` est vrai quand le code n'a pas pu être rattaché par son
    préfixe : la ligne est alors reclassée par classe SCE, par ``statement``
    puis par le sens du solde, et remontée dans les diagnostics.
    """
    code, balance = row['code'], row['balance']

    contra = _longest_prefix(code, CONTRA_PREFIXES)
    if contra:
        return contra, True, False

    rubrique = _longest_prefix(code, PREFIX_RUBRIQUE)
    fallback = rubrique is None
    if fallback:
        klass, statement = row['klass'], row['statement']
        if klass == 1:
            rubrique = 'autres_capitaux'
        elif klass == 2:
            rubrique = 'autres_actifs_nc'
        elif klass == 3:
            rubrique = 'stocks'
        elif klass == 5:
            rubrique = 'liquidites'
        elif statement == 'asset':
            rubrique = 'autres_actifs_courants'
        elif statement in ('liability', 'equity'):
            rubrique = 'autres_passifs_courants' if statement == 'liability' else 'autres_capitaux'
        else:
            rubrique = 'autres_actifs_courants'

    # Reclassement par le sens du solde (tiers et trésorerie uniquement).
    flip = SIGN_FLIP.get(rubrique)
    if flip:
        side = RUBRIQUE_SIDE[rubrique]
        if side == 'actif' and balance < ZERO:
            rubrique = flip
        elif side == 'passif' and balance > ZERO:
            rubrique = flip
    return rubrique, False, fallback


# --------------------------------------------------------------------------- #
# Construction du bilan
# --------------------------------------------------------------------------- #
def _empty_rubriques():
    return {key: {'brut': ZERO, 'amortissements': ZERO, 'accounts': []} for key in RUBRIQUE_SIDE}


def _collect(company, as_of):
    """Rubriques renseignées + diagnostics, à une date donnée."""
    fy_start, fy_end, fy_label = fiscal_year_bounds(company, as_of)
    rubriques = _empty_rubriques()
    unclassified = []

    for row in _balance_rows(company, as_of):
        rubrique, is_contra, fallback = _classify(row)
        target = rubriques[rubrique]
        balance = row['balance']
        # Côté actif on raisonne en solde débiteur, côté passif en solde créditeur.
        amount = balance if RUBRIQUE_SIDE[rubrique] == 'actif' else -balance

        if is_contra:
            target['amortissements'] += -balance
            entry = {'code': row['code'], 'name': row['name'],
                     'brut': ZERO, 'amortissements': to_millime(-balance),
                     'net': to_millime(balance)}
        else:
            target['brut'] += amount
            entry = {'code': row['code'], 'name': row['name'],
                     'brut': to_millime(amount), 'amortissements': ZERO,
                     'net': to_millime(amount)}
        target['accounts'].append(entry)
        if fallback:
            unclassified.append({'code': row['code'], 'name': row['name'],
                                 'rubrique': rubrique, 'amount': to_millime(amount)})

    # Résultat de l'exercice (classes 6 & 7 bornées à l'exercice) et cumul des
    # exercices antérieurs non encore affecté, porté en résultats reportés.
    resultat = _result_between(company, fy_start, as_of)
    anterieur = _result_between(company, None, fy_start - timedelta(days=1))

    # Exercice clôturé : l'écriture de clôture a soldé les classes 6 et 7 vers
    # le compte de résultat, si bien que le calcul ci-dessus renvoie zéro. On
    # récupère alors le résultat là où la clôture l'a mis — et on le retire des
    # résultats reportés, où `_balance_rows` l'a rangé par son code.
    resultat_ferme = _result_account_between(company, fy_start, as_of)
    if resultat_ferme != ZERO:
        resultat += resultat_ferme
        reportes = rubriques['resultats_reportes']
        reportes['brut'] -= resultat_ferme
        # Le détail des comptes doit suivre, sinon la rubrique afficherait un
        # total à zéro sous une ligne 120 encore créditée du résultat.
        for account in reportes['accounts']:
            if account['code'].startswith('12'):
                account['brut'] = to_millime(account['brut'] - resultat_ferme)
                account['net'] = account['brut']
                break
        reportes['accounts'] = [a for a in reportes['accounts'] if a['net'] != ZERO]

    rubriques['resultat_exercice']['brut'] += resultat
    if anterieur != ZERO:
        rubriques['resultats_reportes']['brut'] += anterieur
        rubriques['resultats_reportes']['accounts'].append({
            'code': '', 'name': 'Résultats des exercices antérieurs non affectés',
            'brut': anterieur, 'amortissements': ZERO, 'net': anterieur,
        })

    return {
        'rubriques': rubriques,
        'unclassified': unclassified,
        'resultat': resultat,
        'fiscal_year': {'start': fy_start, 'end': fy_end, 'label': fy_label},
    }


def _render_side(sections, rubriques, previous, with_amort):
    """Sérialise un côté du bilan (actif ou passif) en sections -> rubriques."""
    out = []
    side_brut = side_amort = side_net = side_prev = ZERO

    for section_key, section_label, members in sections:
        rows = []
        sec_brut = sec_amort = sec_net = sec_prev = ZERO
        for rubrique_key, rubrique_label in members:
            data = rubriques[rubrique_key]
            brut = to_millime(data['brut'])
            amort = to_millime(data['amortissements'])
            net = to_millime(brut - amort)
            prev = to_millime(previous.get(rubrique_key, ZERO))
            accounts = sorted(data['accounts'], key=lambda a: a['code'])
            if net == ZERO and prev == ZERO and not accounts and rubrique_key not in ALWAYS_SHOWN:
                continue
            row = {'key': rubrique_key, 'label': rubrique_label,
                   'net': net, 'net_prev': prev, 'accounts': accounts}
            if with_amort:
                row['brut'] = brut
                row['amortissements'] = amort
            rows.append(row)
            sec_brut += brut
            sec_amort += amort
            sec_net += net
            sec_prev += prev

        section = {'key': section_key, 'label': section_label, 'rubriques': rows,
                   'total_net': to_millime(sec_net), 'total_net_prev': to_millime(sec_prev)}
        if with_amort:
            section['total_brut'] = to_millime(sec_brut)
            section['total_amortissements'] = to_millime(sec_amort)
        out.append(section)
        side_brut += sec_brut
        side_amort += sec_amort
        side_net += sec_net
        side_prev += sec_prev

    totals = {'total_net': to_millime(side_net), 'total_net_prev': to_millime(side_prev)}
    if with_amort:
        totals['total_brut'] = to_millime(side_brut)
        totals['total_amortissements'] = to_millime(side_amort)
    return out, totals


def build(company, as_of, with_previous=True):
    """
    Bilan SCE à la date ``as_of``, avec comparatif de l'exercice précédent.

    Retourne les deux côtés structurés en sections/rubriques, chaque rubrique
    portant le détail des comptes qui la composent, plus l'écart de contrôle
    (``ecart``) et la liste des comptes reclassés par défaut
    (``unclassified``).
    """
    current = _collect(company, as_of)
    fy_start = current['fiscal_year']['start']

    previous_nets = {}
    previous_as_of = None
    if with_previous:
        previous_as_of = fy_start - timedelta(days=1)
        prev = _collect(company, previous_as_of)
        for key, data in prev['rubriques'].items():
            previous_nets[key] = to_millime(data['brut'] - data['amortissements'])

    actif_sections, actif_totals = _render_side(
        ACTIF_SECTIONS, current['rubriques'], previous_nets, with_amort=True)
    passif_sections, passif_totals = _render_side(
        PASSIF_SECTIONS, current['rubriques'], previous_nets, with_amort=False)

    ecart = to_millime(actif_totals['total_net'] - passif_totals['total_net'])

    return {
        'company': company.name,
        'as_of': as_of,
        'fiscal_year': current['fiscal_year'],
        'previous_as_of': previous_as_of,
        'actif': {'sections': actif_sections, **actif_totals},
        'passif': {'sections': passif_sections, **passif_totals},
        'resultat_exercice': current['resultat'],
        'total_actif': actif_totals['total_net'],
        'total_passif': passif_totals['total_net'],
        'total_actif_prev': actif_totals['total_net_prev'],
        'total_passif_prev': passif_totals['total_net_prev'],
        'ecart': ecart,
        'is_balanced': ecart == ZERO,
        'unclassified': current['unclassified'],
    }
