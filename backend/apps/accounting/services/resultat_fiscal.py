# backend/apps/accounting/services/resultat_fiscal.py
"""
Détermination du résultat fiscal — quatrième pièce de la liasse.

Le résultat comptable et le résultat fiscal ne sont pas le même chiffre. Entre
les deux, il y a les **réintégrations** (charges comptabilisées que le fisc
n'admet pas : amendes, dons hors plafond, charges somptuaires, provisions non
déductibles) et les **déductions** (produits non imposables, reports
déficitaires).

Ce module ne prétend pas calculer ce passage. Il ne le peut pas : la
déductibilité d'une charge relève d'une appréciation, pas d'un numéro de
compte. Un logiciel qui annoncerait un résultat fiscal « calculé » produirait
un chiffre faux avec l'autorité d'un chiffre juste — le pire des deux mondes,
puisque personne ne le vérifierait.

Ce qu'il fait, en revanche :

* il calcule le **résultat comptable**, qui lui est certain ;
* il **propose** les comptes usuellement réintégrés, avec leur montant, pour
  que le comptable les confirme ou les écarte — sans jamais les appliquer seul ;
* il tient le tableau des retraitements **saisis** (``TaxAdjustment``), qui
  sont, eux, la décision du professionnel ;
* il en tire le résultat fiscal et l'impôt, au taux de la société.

La frontière est nette : ce qui est calculable est calculé, ce qui relève du
jugement est demandé.
"""
from decimal import Decimal

from apps.accounting.models import JournalEntryLine, TaxAdjustment

ZERO = Decimal('0.000')

# Comptes dont la charge est, dans la pratique tunisienne, le plus souvent
# réintégrée. La liste sert à **proposer**, jamais à décider : chaque montant
# est présenté au comptable, qui tranche.
REINTEGRATIONS_USUELLES = {
    '658': "Charges diverses ordinaires — vérifier la déductibilité",
    '6581': "Amendes et pénalités",
    '6582': "Dons et subventions accordés",
    '635': "Autres impôts et taxes — vérifier la déductibilité",
    '6371': "Charges somptuaires (réceptions, cadeaux)",
    '681': "Dotations aux provisions — déductibilité plafonnée",
}


def _solde_classe(company, date_from, date_to, prefixe):
    """Solde débiteur net des comptes commençant par ``prefixe``."""
    total = ZERO
    lignes = (JournalEntryLine.objects
              .filter(entry__company=company, entry__is_posted=True,
                      entry__date__gte=date_from, entry__date__lte=date_to,
                      account__code__startswith=prefixe)
              .select_related('account'))
    for ligne in lignes:
        total += (ligne.debit or ZERO) - (ligne.credit or ZERO)
    return total


def build(company, date_from=None, date_to=None, tax_rate=None):
    """Tableau de passage du résultat comptable au résultat fiscal."""
    from django.utils import timezone

    from apps.accounting.services.bilan_sce import fiscal_year_bounds

    if date_from is None or date_to is None:
        debut, fin, libelle = fiscal_year_bounds(company, timezone.localdate())
        date_from = date_from or debut
        date_to = date_to or fin
    else:
        _, _, libelle = fiscal_year_bounds(company, date_to)

    charges = _solde_classe(company, date_from, date_to, '6')
    produits = -_solde_classe(company, date_from, date_to, '7')
    resultat_comptable = produits - charges

    # Propositions : montants des comptes usuellement réintégrés. Présentées,
    # jamais appliquées — c'est la ligne que ce module ne franchit pas.
    propositions = []
    for code, libelle_compte in sorted(REINTEGRATIONS_USUELLES.items()):
        montant = _solde_classe(company, date_from, date_to, code)
        if montant:
            propositions.append({
                'account_code': code,
                'label': libelle_compte,
                'amount': str(_q(montant)),
            })

    saisis = TaxAdjustment.objects.filter(company=company, fiscal_year=libelle)
    reintegrations = [
        {'id': a.id, 'label': a.label, 'amount': str(_q(a.amount)), 'note': a.note}
        for a in saisis if a.kind == 'reintegration'
    ]
    deductions = [
        {'id': a.id, 'label': a.label, 'amount': str(_q(a.amount)), 'note': a.note}
        for a in saisis if a.kind == 'deduction'
    ]

    total_reint = sum((Decimal(a.amount) for a in saisis
                       if a.kind == 'reintegration'), ZERO)
    total_deduc = sum((Decimal(a.amount) for a in saisis
                       if a.kind == 'deduction'), ZERO)
    resultat_fiscal = resultat_comptable + total_reint - total_deduc

    taux = Decimal(str(tax_rate if tax_rate is not None
                       else getattr(company, 'tax_rate', None) or 15))
    impot = resultat_fiscal * taux / Decimal('100') if resultat_fiscal > 0 else ZERO

    return {
        'company': company.name,
        'fiscal_year': libelle,
        'date_from': date_from.isoformat(),
        'date_to': date_to.isoformat(),
        'total_produits': str(_q(produits)),
        'total_charges': str(_q(charges)),
        'accounting_result': str(_q(resultat_comptable)),
        'suggested_reintegrations': propositions,
        'reintegrations': reintegrations,
        'deductions': deductions,
        'total_reintegrations': str(_q(total_reint)),
        'total_deductions': str(_q(total_deduc)),
        'tax_result': str(_q(resultat_fiscal)),
        'tax_rate': str(taux),
        'tax_due': str(_q(impot)),
        # Dit explicitement que le passage n'est pas automatique : sans
        # retraitement saisi, le résultat fiscal affiché est le résultat
        # comptable, ce qui n'est presque jamais la réalité.
        'adjustments_entered': saisis.count(),
    }


def _q(valeur):
    return Decimal(valeur or 0).quantize(Decimal('0.001'))
