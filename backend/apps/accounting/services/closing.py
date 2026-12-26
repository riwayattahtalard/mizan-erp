# backend/apps/accounting/services/closing.py
"""
Clôture d'exercice.

Clôturer, c'est deux gestes :

1. **Solder les comptes de gestion.** Les classes 6 et 7 ne se reportent pas
   d'une année sur l'autre : on les ramène à zéro en contrepartie du compte de
   résultat (120), qui reçoit le bénéfice ou la perte de l'exercice.
2. **Figer la période.** Un exercice clôturé dont les écritures resteraient
   modifiables ne serait pas clôturé : le verrou comptable est avancé à la date
   de fin d'exercice.

**Pas d'écriture d'à-nouveaux, et c'est voulu.** Les à-nouveaux existent dans
les systèmes qui archivent l'exercice écoulé et repartent d'un journal vierge :
il faut alors réinjecter les soldes de bilan. Ici le grand livre est continu et
tous les exercices cohabitent — les soldes des classes 1 à 5 se reportent
d'eux-mêmes. Générer une écriture de reprise **doublerait** chaque poste du
bilan. Le report est donc implicite, ce qui est la lecture correcte d'un journal
qui n'est jamais purgé.

La réouverture est possible — une clôture prématurée arrive — mais elle défait
la clôture et le verrou ensemble, et laisse une trace dans le journal
d'activité. L'affectation du résultat (120 vers les réserves ou le report à
nouveau) reste une décision de l'assemblée : elle se passe en écriture
manuelle, l'application ne la devine pas.
"""
from datetime import timedelta
from decimal import Decimal

from django.db import transaction
from django.db.models import Sum

from apps.core.money import to_millime
from apps.accounting import chart_of_accounts as coa
from apps.accounting.models import JournalEntry, JournalEntryLine, LedgerAccount
from apps.accounting.services import posting

ZERO = Decimal('0.000')

CLOSING_REFERENCE = 'CLOTURE'


class ClosingError(Exception):
    """Refus métier : l'exercice ne peut pas être clôturé en l'état."""


def _fiscal_year(company, year):
    """Exercice déclaré pour cette année, ou None."""
    from apps.fiscal.models import FiscalYear

    return FiscalYear.objects.filter(company=company, name=str(year)).first()


def bounds_for(company, year):
    """Bornes de l'exercice ``year`` : celles déclarées, sinon l'année civile."""
    from apps.accounting.services.bilan_sce import fiscal_year_bounds
    from datetime import date

    fy = _fiscal_year(company, year)
    if fy:
        return fy.start_date, fy.end_date
    start, end, _ = fiscal_year_bounds(company, date(year, 12, 31))
    return start, end


def _account_balances(company, date_from, date_to, classes):
    """Solde (débit - crédit) par compte sur la période, pour les classes visées."""
    rows = (JournalEntryLine.objects
            .filter(entry__company=company, entry__is_posted=True,
                    entry__date__gte=date_from, entry__date__lte=date_to,
                    account__account_class__in=classes)
            .values('account_id', 'account__code')
            .annotate(debit=Sum('debit'), credit=Sum('credit'))
            .order_by('account__code'))
    balances = []
    for row in rows:
        balance = to_millime(row['debit']) - to_millime(row['credit'])
        if balance != ZERO:
            balances.append((row['account_id'], row['account__code'], balance))
    return balances


def closing_preview(company, year):
    """
    Ce que donnerait la clôture, sans rien écrire.

    Permet de montrer le résultat et le nombre de comptes repris avant de
    déclencher une opération qui fige l'exercice.
    """
    start, end = bounds_for(company, year)
    gestion = _account_balances(company, start, end, classes=(6, 7))

    # Classe 7 créditrice, classe 6 débitrice : le résultat est l'opposé du
    # solde cumulé des comptes de gestion.
    resultat = to_millime(-sum(balance for _, _, balance in gestion))
    return {
        'year': year,
        'start': start,
        'end': end,
        'resultat': resultat,
        'resultat_type': 'Bénéfice' if resultat >= ZERO else 'Perte',
        'accounts_to_close': len(gestion),
        'is_closed': is_closed(company, year),
        'already_locked': bool(company.accounting_lock_date
                               and company.accounting_lock_date >= end),
    }


def is_closed(company, year):
    """Vrai si l'écriture de clôture de cet exercice existe."""
    start, end = bounds_for(company, year)
    return JournalEntry.objects.filter(
        company=company, reference=f'{CLOSING_REFERENCE}-{year}',
        date__gte=start, date__lte=end).exists()


@transaction.atomic
def close_fiscal_year(company, year, user=None, lock=True):
    """
    Clôture l'exercice : écriture de solde des comptes de gestion, puis verrou.

    Retourne ``(écriture de clôture, résultat)``.
    """
    if company.external_ledger:
        raise ClosingError(
            "Le grand livre de cette société vient d'un système externe : "
            "la clôture se fait dans ce système, pas ici.")
    if is_closed(company, year):
        raise ClosingError(f"L'exercice {year} est déjà clôturé.")

    start, end = bounds_for(company, year)

    # Une période verrouillée couvrant l'exercice interdirait d'y écrire.
    lock_date = company.accounting_lock_date
    if lock_date and lock_date >= start:
        raise ClosingError(
            f"La période est verrouillée jusqu'au {lock_date.strftime('%d/%m/%Y')} : "
            f"levez le verrou avant de clôturer l'exercice {year}.")

    if not LedgerAccount.objects.filter(company=company).exists():
        raise ClosingError("Plan comptable non initialisé pour cette société.")

    result_account = _get_account(company, coa.ACC_RESULT, "compte de résultat")

    # --- 1. Solde des comptes de gestion ---------------------------------- #
    gestion = _account_balances(company, start, end, classes=(6, 7))
    if not gestion:
        raise ClosingError(f"Aucun mouvement de charges ou de produits sur {year}.")

    resultat = to_millime(-sum(balance for _, _, balance in gestion))

    closing_entry = posting.create_entry(
        company, 'OD', end,
        reference=f'{CLOSING_REFERENCE}-{year}',
        label=f"Clôture de l'exercice {year} — solde des comptes de gestion",
        is_closing=True,
        created_by=user,
    )
    for account_id, _code, balance in gestion:
        # On contrepasse chaque compte par son solde : un produit créditeur est
        # débité, une charge débitrice est créditée.
        JournalEntryLine.objects.create(
            entry=closing_entry, account_id=account_id,
            label=f"Solde de clôture {year}",
            debit=-balance if balance < ZERO else ZERO,
            credit=balance if balance > ZERO else ZERO,
        )
    JournalEntryLine.objects.create(
        entry=closing_entry, account=result_account,
        label=f"Résultat de l'exercice {year}",
        debit=-resultat if resultat < ZERO else ZERO,
        credit=resultat if resultat > ZERO else ZERO,
    )
    _assert_balanced(closing_entry)

    # --- 2. Verrou ---------------------------------------------------------- #
    if lock:
        company.accounting_lock_date = end
        company.save(update_fields=['accounting_lock_date'])

    return closing_entry, resultat


@transaction.atomic
def reopen_fiscal_year(company, year, user=None):
    """
    Défait la clôture : supprime l'écriture de solde et recule le verrou.

    Une clôture prématurée se corrige ; elle ne se contourne pas en bricolant
    les écritures une par une.
    """
    start, _end = bounds_for(company, year)

    entries = list(JournalEntry.objects.filter(
        company=company, reference=f'{CLOSING_REFERENCE}-{year}'))
    if not entries:
        raise ClosingError(f"L'exercice {year} n'est pas clôturé.")

    # Le verrou doit reculer avant la suppression, sinon il l'interdit.
    if company.accounting_lock_date and company.accounting_lock_date >= start:
        company.accounting_lock_date = start - timedelta(days=1)
        company.save(update_fields=['accounting_lock_date'])

    for entry in entries:
        entry.delete()
    return len(entries)


def _get_account(company, code, label):
    account = LedgerAccount.objects.filter(company=company, code=code).first()
    if not account:
        raise ClosingError(
            f"Compte {code} ({label}) absent du plan comptable. "
            f"Lancez 'seed_tunisian_accounts'.")
    return account


def _assert_balanced(entry):
    if not entry.is_balanced:
        raise ClosingError(
            f"Écriture {entry.entry_number} déséquilibrée : "
            f"débit {entry.total_debit} ≠ crédit {entry.total_credit}.")
