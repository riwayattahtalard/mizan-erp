# backend/apps/accounting/services/resultat_sce.py
"""
État de résultat au format du Système Comptable des Entreprises (NC 01).

La norme tunisienne présente le résultat **par nature**, en cascade, avec trois
soldes intermédiaires qui se lisent de haut en bas :

    Produits d'exploitation
      Revenus, autres produits, production immobilisée
    Charges d'exploitation
      Achats consommés, charges de personnel, dotations, autres charges
    = RÉSULTAT D'EXPLOITATION

      Charges financières nettes, produits des placements,
      autres gains et pertes ordinaires
    = RÉSULTAT DES ACTIVITÉS ORDINAIRES AVANT IMPÔT

      Impôt sur les bénéfices
    = RÉSULTAT DES ACTIVITÉS ORDINAIRES APRÈS IMPÔT

      Éléments extraordinaires
    = RÉSULTAT NET DE L'EXERCICE

Trois règles, les mêmes que pour le bilan :

1. **Les écritures de clôture sont exclues.** Elles soldent les comptes de
   gestion vers le compte de résultat : les inclure ferait afficher un exercice
   clôturé à zéro alors qu'il a bien eu une activité.
2. **Aucun montant ne disparaît.** Un compte de classe 6 ou 7 dont le code
   n'est rattaché à aucune rubrique tombe dans « autres charges » ou « autres
   produits » selon sa classe, et remonte dans ``unclassified``.
3. **Comparatif N-1** sur la même structure, borné à l'exercice précédent.
"""
from datetime import timedelta
from decimal import Decimal

from django.db.models import Sum

from apps.core.money import to_millime
from apps.accounting.chart_of_accounts import longest_prefix as _longest_prefix
from apps.accounting.services.bilan_sce import fiscal_year_bounds

ZERO = Decimal('0.000')

# --------------------------------------------------------------------------- #
# Structure normalisée (NC 01)
# --------------------------------------------------------------------------- #
# Chaque section : (clé, libellé, sens d'affichage, [rubriques]).
# ``sign`` vaut +1 pour ce qui augmente le résultat, -1 pour ce qui le diminue.
SECTIONS = [
    ('produits_exploitation', "Produits d'exploitation", 1, [
        ('revenus', 'Revenus'),
        ('autres_produits_exploitation', "Autres produits d'exploitation"),
        ('production_immobilisee', 'Production immobilisée'),
    ]),
    ('charges_exploitation', "Charges d'exploitation", -1, [
        ('achats_consommes', 'Achats consommés'),
        ('charges_personnel', 'Charges de personnel'),
        ('dotations', 'Dotations aux amortissements et aux provisions'),
        ('autres_charges_exploitation', "Autres charges d'exploitation"),
    ]),
    ('ordinaire', 'Éléments financiers et ordinaires', 1, [
        ('charges_financieres', 'Charges financières nettes'),
        ('produits_placements', 'Produits des placements'),
        ('autres_gains_ordinaires', 'Autres gains ordinaires'),
        ('autres_pertes_ordinaires', 'Autres pertes ordinaires'),
    ]),
    ('impot', 'Impôt', -1, [
        ('impot_benefices', 'Impôt sur les bénéfices'),
    ]),
    ('extraordinaire', 'Éléments extraordinaires', 1, [
        ('gains_extraordinaires', 'Gains extraordinaires'),
        ('pertes_extraordinaires', 'Pertes extraordinaires'),
    ]),
]

# Rubriques qui viennent en diminution du résultat : elles s'affichent en
# positif, mais se soustraient dans la cascade.
NEGATIVE_RUBRIQUES = {
    'achats_consommes', 'charges_personnel', 'dotations', 'autres_charges_exploitation',
    'charges_financieres', 'autres_pertes_ordinaires', 'impot_benefices',
    'pertes_extraordinaires',
}

# Rattachement par préfixe de compte (le plus long gagne).
PREFIX_RUBRIQUE = {
    # --- Produits (classe 7) ---
    '70': 'revenus',
    '71': 'production_immobilisee',
    '72': 'production_immobilisee',
    '73': 'autres_produits_exploitation',
    '74': 'autres_produits_exploitation',
    '75': 'autres_produits_exploitation',
    '76': 'produits_placements',
    '77': 'autres_gains_ordinaires',
    '78': 'autres_produits_exploitation',   # reprises sur amortissements/provisions
    '79': 'gains_extraordinaires',
    # --- Charges (classe 6) ---
    '60': 'achats_consommes',
    '61': 'autres_charges_exploitation',
    '62': 'autres_charges_exploitation',
    '63': 'autres_charges_exploitation',    # impôts et taxes
    '64': 'charges_personnel',
    '65': 'autres_charges_exploitation',
    '66': 'charges_financieres',
    '67': 'autres_pertes_ordinaires',       # dont 675, VNC des cessions
    '68': 'dotations',
    '69': 'impot_benefices',
}

RUBRIQUE_LABEL = {key: label for _, _, _, members in SECTIONS for key, label in members}


def _account_rows(company, date_from, date_to):
    """Solde créditeur net de chaque compte de gestion sur la période."""
    from apps.accounting.models import JournalEntryLine

    rows = (JournalEntryLine.objects
            .filter(entry__company=company, entry__is_posted=True,
                    entry__date__gte=date_from, entry__date__lte=date_to,
                    account__account_class__in=(6, 7))
            .exclude(entry__is_closing=True)
            .values('account__code', 'account__name', 'account__account_class')
            .annotate(debit=Sum('debit'), credit=Sum('credit')))

    out = []
    for row in rows:
        # Un produit augmente le résultat (crédit - débit), une charge le
        # diminue : on garde ici la contribution signée au résultat.
        contribution = to_millime(row['credit']) - to_millime(row['debit'])
        if contribution == ZERO:
            continue
        out.append({
            'code': row['account__code'] or '',
            'name': row['account__name'] or '',
            'klass': row['account__account_class'],
            'contribution': contribution,
        })
    return out


def _collect(company, date_from, date_to):
    """Rubriques renseignées sur la période, plus les comptes non rattachés."""
    rubriques = {key: {'amount': ZERO, 'accounts': []} for key in RUBRIQUE_LABEL}
    unclassified = []

    for row in _account_rows(company, date_from, date_to):
        rubrique = _longest_prefix(row['code'], PREFIX_RUBRIQUE)
        fallback = rubrique is None
        if fallback:
            rubrique = ('autres_produits_exploitation' if row['klass'] == 7
                        else 'autres_charges_exploitation')

        # Les rubriques de charges s'affichent en positif : on prend la valeur
        # absolue de leur contribution négative.
        amount = (-row['contribution'] if rubrique in NEGATIVE_RUBRIQUES
                  else row['contribution'])

        target = rubriques[rubrique]
        target['amount'] += amount
        target['accounts'].append({
            'code': row['code'], 'name': row['name'], 'amount': to_millime(amount),
        })
        if fallback:
            unclassified.append({'code': row['code'], 'name': row['name'],
                                 'rubrique': rubrique, 'amount': to_millime(amount)})

    return rubriques, unclassified


def _totals(rubriques):
    """Contribution signée de chaque rubrique au résultat."""
    return {
        key: (-data['amount'] if key in NEGATIVE_RUBRIQUES else data['amount'])
        for key, data in rubriques.items()
    }


def build(company, date_from=None, date_to=None, with_previous=True):
    """
    État de résultat NC 01 sur la période, avec comparatif de l'exercice précédent.

    Sans dates, on prend l'exercice en cours : c'est la lecture attendue d'un
    état financier, pas une période arbitraire.
    """
    from django.utils import timezone

    reference = date_to or timezone.now().date()
    fy_start, fy_end, fy_label = fiscal_year_bounds(company, reference)
    start = date_from or fy_start
    end = date_to or min(fy_end, timezone.now().date())
    if end < start:
        end = start

    rubriques, unclassified = _collect(company, start, end)
    current = _totals(rubriques)

    previous = {}
    previous_period = None
    if with_previous:
        prev_end = fy_start - timedelta(days=1)
        prev_start, _prev_end_declared, _ = fiscal_year_bounds(company, prev_end)
        previous_period = {'start': prev_start, 'end': prev_end}
        prev_rubriques, _ = _collect(company, prev_start, prev_end)
        previous = _totals(prev_rubriques)

    sections = []
    for section_key, section_label, _sign, members in SECTIONS:
        rows = []
        section_total = section_prev = ZERO
        for rubrique_key, rubrique_label in members:
            data = rubriques[rubrique_key]
            amount = to_millime(data['amount'])
            # Le comparatif s'affiche dans le même sens que le montant courant.
            prev_signed = previous.get(rubrique_key, ZERO)
            prev_amount = to_millime(
                -prev_signed if rubrique_key in NEGATIVE_RUBRIQUES else prev_signed)
            if amount == ZERO and prev_amount == ZERO and not data['accounts']:
                continue
            rows.append({
                'key': rubrique_key, 'label': rubrique_label,
                'amount': amount, 'amount_prev': prev_amount,
                'is_deduction': rubrique_key in NEGATIVE_RUBRIQUES,
                'accounts': sorted(data['accounts'], key=lambda a: a['code']),
            })
            section_total += amount
            section_prev += prev_amount

        if not rows:
            continue
        sections.append({
            'key': section_key, 'label': section_label, 'rubriques': rows,
            'total': to_millime(section_total), 'total_prev': to_millime(section_prev),
        })

    def cascade(source, keys):
        return to_millime(sum(source.get(key, ZERO) for key in keys))

    exploitation_keys = ['revenus', 'autres_produits_exploitation', 'production_immobilisee',
                         'achats_consommes', 'charges_personnel', 'dotations',
                         'autres_charges_exploitation']
    ordinaire_keys = exploitation_keys + ['charges_financieres', 'produits_placements',
                                          'autres_gains_ordinaires', 'autres_pertes_ordinaires']
    apres_impot_keys = ordinaire_keys + ['impot_benefices']
    net_keys = apres_impot_keys + ['gains_extraordinaires', 'pertes_extraordinaires']

    subtotals = []
    for key, label, keys in (
        ('resultat_exploitation', "Résultat d'exploitation", exploitation_keys),
        ('resultat_ordinaire_avant_impot', 'Résultat des activités ordinaires avant impôt', ordinaire_keys),
        ('resultat_ordinaire_apres_impot', 'Résultat des activités ordinaires après impôt', apres_impot_keys),
        ('resultat_net', "Résultat net de l'exercice", net_keys),
    ):
        subtotals.append({
            'key': key, 'label': label,
            'amount': cascade(current, keys),
            'amount_prev': cascade(previous, keys) if with_previous else ZERO,
        })

    net = subtotals[-1]['amount']
    return {
        'company': company.name,
        'period': {'start': start, 'end': end},
        'previous_period': previous_period,
        'fiscal_year': {'start': fy_start, 'end': fy_end, 'label': fy_label},
        'sections': sections,
        'subtotals': subtotals,
        'resultat_net': net,
        'resultat_type': 'Bénéfice' if net >= ZERO else 'Perte',
        'unclassified': unclassified,
    }
