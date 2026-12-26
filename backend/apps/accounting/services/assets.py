# backend/apps/accounting/services/assets.py
"""
Immobilisations : plan d'amortissement, dotation annuelle, cession.

**Méthode : linéaire, avec prorata temporis.** L'amortissement court à partir
de la *date de mise en service*, pas de la date d'achat — un matériel livré en
novembre et installé en janvier ne s'amortit qu'à partir de janvier. La
première et la dernière annuité sont donc réduites au prorata des jours.

Le prorata est calculé **en jours réels sur l'année réelle** (365 ou 366). Il
existe aussi l'usage du mois de 30 jours sur une année de 360 : l'écart porte
sur quelques dinars de la première annuité et se rattrape sur la dernière, mais
faites confirmer la convention par votre comptable.

Le **dégressif n'est pas couvert**. Un comptable qui veut l'appliquer passe la
dotation en écriture manuelle.

Écritures produites::

    Dotation (une par exercice, tous biens confondus)
        Débit  68x  Dotations aux amortissements
        Crédit 28x  Amortissements des immobilisations

    Cession
        Débit  28x  Amortissements cumulés (soldés)
        Débit  675  Valeur comptable des immobilisations cédées (la VNC)
        Crédit 22x  Valeur brute (soldée)
        Débit  532  Banque (prix encaissé)
        Crédit 775  Produits de cession
"""
from datetime import date
from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from apps.core.money import to_millime
from apps.accounting import chart_of_accounts as coa
from apps.accounting.models import (
    DepreciationLine, FixedAsset, JournalEntry, JournalEntryLine, LedgerAccount,
)
from apps.accounting.services import posting

ZERO = Decimal('0.000')


class AssetError(Exception):
    """Refus métier sur une immobilisation."""


def _days_in_year(year):
    return (date(year + 1, 1, 1) - date(year, 1, 1)).days


def build_schedule(asset):
    """
    (Re)calcule le plan d'amortissement du bien.

    Les annuités déjà comptabilisées ne sont jamais recalculées : on ne réécrit
    pas une dotation qui est partie au grand livre. Si le plan change (durée
    corrigée), seules les annuités à venir bougent.
    """
    if asset.duration_years <= 0:
        raise AssetError("La durée d'utilisation doit être d'au moins un an.")
    base = to_millime(asset.depreciable_base)
    if base <= ZERO:
        raise AssetError("La valeur à amortir doit être positive.")

    posted = {line.year: line for line in asset.depreciation_lines.filter(
        journal_entry__isnull=False)}
    already = sum((line.amount for line in posted.values()), ZERO)

    start = asset.in_service_date
    end_year = start.year + asset.duration_years          # la dernière annuité déborde
    annual = to_millime(base / Decimal(asset.duration_years))

    rows = []
    accumulated = ZERO
    for year in range(start.year, end_year + 1):
        period_start = max(start, date(year, 1, 1))
        period_end = date(year, 12, 31)
        if period_start > period_end:
            continue

        if year in posted:
            amount = to_millime(posted[year].amount)
        else:
            # Prorata temporis : nombre de jours d'utilisation dans l'année.
            days = (period_end - period_start).days + 1
            amount = to_millime(annual * Decimal(days) / Decimal(_days_in_year(year)))

        # La dernière annuité absorbe l'arrondi : le cumul doit tomber juste.
        if accumulated + amount > base:
            amount = to_millime(base - accumulated)
        if amount <= ZERO and accumulated >= base:
            break

        accumulated = to_millime(accumulated + amount)
        rows.append({
            'year': year,
            'period_start': period_start,
            'period_end': period_end,
            'amount': amount,
            'accumulated': accumulated,
            'net_book_value': to_millime(asset.acquisition_cost - accumulated),
        })
        if accumulated >= base:
            break

    with transaction.atomic():
        asset.depreciation_lines.filter(journal_entry__isnull=True).delete()
        for row in rows:
            if row['year'] in posted:
                line = posted[row['year']]
                line.accumulated = row['accumulated']
                line.net_book_value = row['net_book_value']
                line.save(update_fields=['accumulated', 'net_book_value', 'updated_at'])
                continue
            DepreciationLine.objects.create(asset=asset, **row)

        if asset.status == 'draft':
            asset.status = 'running'
            asset.save(update_fields=['status', 'updated_at'])

    return list(asset.depreciation_lines.all()), already


def default_accounts(company):
    """Comptes proposés par défaut pour une nouvelle immobilisation."""
    def get(code):
        return LedgerAccount.objects.filter(company=company, code=code).first()

    return {
        'asset_account': get(coa.ACC_ASSET_TANGIBLE),
        'depreciation_account': get(coa.ACC_ASSET_DEPRECIATION),
        'expense_account': get(coa.ACC_DEPRECIATION_EXPENSE),
    }


@transaction.atomic
def post_depreciation(company, year, user=None):
    """
    Comptabilise la dotation de l'exercice, tous biens confondus.

    Une seule écriture par exercice : le grand livre reste lisible, et le
    détail par bien reste dans le registre. Les annuités déjà comptabilisées
    sont ignorées — relancer l'opération ne double pas la dotation.
    """
    if company.external_ledger:
        raise AssetError(
            "Le grand livre de cette société vient d'un système externe : "
            "la dotation s'y comptabilise, pas ici.")

    pending = list(DepreciationLine.objects
                   .filter(asset__company=company, year=year, journal_entry__isnull=True)
                   .exclude(asset__status='disposed')
                   .select_related('asset', 'asset__depreciation_account',
                                   'asset__expense_account'))
    if not pending:
        raise AssetError(f"Aucune dotation à comptabiliser sur {year}.")

    entry_date = date(year, 12, 31)
    lock = company.accounting_lock_date
    if lock and entry_date <= lock:
        raise AssetError(
            f"Période verrouillée jusqu'au {lock.strftime('%d/%m/%Y')} : "
            f"la dotation {year} ne peut pas être comptabilisée.")

    entry = posting.create_entry(
        company, 'OD', entry_date,
        reference=f'DOTATION-{year}',
        label=f"Dotation aux amortissements {year} — {len(pending)} immobilisation(s)",
        created_by=user,
    )

    # Regroupement par couple (compte de dotation, compte d'amortissement) :
    # une ligne comptable par nature, pas une par bien.
    by_accounts = {}
    total = ZERO
    for line in pending:
        key = (line.asset.expense_account_id, line.asset.depreciation_account_id)
        by_accounts[key] = by_accounts.get(key, ZERO) + to_millime(line.amount)
        total += to_millime(line.amount)

    for (expense_id, depreciation_id), amount in by_accounts.items():
        JournalEntryLine.objects.create(
            entry=entry, account_id=expense_id, label=f"Dotation {year}",
            debit=amount, credit=ZERO)
        JournalEntryLine.objects.create(
            entry=entry, account_id=depreciation_id, label=f"Amortissement {year}",
            debit=ZERO, credit=amount)

    now = timezone.now()
    for line in pending:
        line.journal_entry = entry
        line.posted_at = now
        line.save(update_fields=['journal_entry', 'posted_at', 'updated_at'])

    _refresh_status(company, year)
    return entry, to_millime(total)


def _refresh_status(company, year):
    """Passe en « totalement amortie » les biens dont le plan est arrivé au bout."""
    for asset in FixedAsset.objects.filter(company=company, status='running'):
        remaining = asset.depreciation_lines.filter(journal_entry__isnull=True).exists()
        if not remaining and asset.depreciation_lines.exists():
            asset.status = 'fully_depreciated'
            asset.save(update_fields=['status', 'updated_at'])


@transaction.atomic
def dispose_asset(asset, disposal_date, amount=ZERO, user=None, treasury_code=None):
    """
    Sort le bien du patrimoine : solde la valeur brute et les amortissements,
    constate la valeur nette comptable en charge et le prix en produit.

    La plus ou moins-value n'est pas une ligne d'écriture : c'est la différence
    entre le 775 (prix) et le 675 (VNC), que l'état de résultat fait apparaître.
    """
    if asset.status == 'disposed':
        raise AssetError("Ce bien est déjà sorti du patrimoine.")

    company = asset.company
    lock = company.accounting_lock_date
    if lock and disposal_date <= lock:
        raise AssetError(
            f"Période verrouillée jusqu'au {lock.strftime('%d/%m/%Y')} : "
            f"la cession ne peut pas être comptabilisée à cette date.")

    amount = to_millime(amount or ZERO)
    gross = to_millime(asset.acquisition_cost)
    # Seuls les amortissements réellement comptabilisés sortent du bilan.
    accumulated = to_millime(sum(
        (line.amount for line in asset.depreciation_lines.filter(journal_entry__isnull=False)),
        ZERO))
    net_value = to_millime(gross - accumulated)

    entry = None
    if not company.external_ledger:
        disposal_expense = _account(company, coa.ACC_DISPOSAL_EXPENSE)
        disposal_income = _account(company, coa.ACC_DISPOSAL_INCOME)
        treasury = _account(company, treasury_code or coa.ACC_BANK)

        entry = posting.create_entry(
            company, 'OD', disposal_date,
            reference=f'CESSION-{asset.reference or asset.pk}',
            label=f"Cession de {asset.name}",
            created_by=user,
        )
        lines = []
        if accumulated > ZERO:
            lines.append((asset.depreciation_account, accumulated, ZERO))
        if net_value > ZERO:
            lines.append((disposal_expense, net_value, ZERO))
        lines.append((asset.asset_account, ZERO, gross))
        if amount > ZERO:
            lines.append((treasury, amount, ZERO))
            lines.append((disposal_income, ZERO, amount))

        for account, debit, credit in lines:
            JournalEntryLine.objects.create(
                entry=entry, account=account, label=entry.label, debit=debit, credit=credit)

        if not entry.is_balanced:
            raise AssetError(
                f"Écriture de cession déséquilibrée : "
                f"débit {entry.total_debit} ≠ crédit {entry.total_credit}.")

    asset.status = 'disposed'
    asset.disposal_date = disposal_date
    asset.disposal_amount = amount
    asset.disposal_entry = entry
    asset.save(update_fields=['status', 'disposal_date', 'disposal_amount',
                              'disposal_entry', 'updated_at'])

    # Les annuités futures non comptabilisées n'ont plus lieu d'être.
    asset.depreciation_lines.filter(journal_entry__isnull=True).delete()
    return entry, to_millime(amount - net_value)


def _account(company, code):
    account = LedgerAccount.objects.filter(company=company, code=code).first()
    if not account:
        raise AssetError(
            f"Compte {code} absent du plan comptable. Lancez 'seed_tunisian_accounts'.")
    return account


def asset_register(company, as_of=None):
    """
    État du registre : valeur brute, amortissements, VNC, par bien.

    C'est le document que réclame le comptable pour justifier le poste
    « immobilisations » du bilan.
    """
    as_of = as_of or timezone.now().date()
    rows = []
    totals = {'gross': ZERO, 'accumulated': ZERO, 'net': ZERO}

    assets = (FixedAsset.objects.filter(company=company)
              .exclude(status='draft')
              .select_related('asset_account')
              .prefetch_related('depreciation_lines'))
    for asset in assets:
        if asset.status == 'disposed' and asset.disposal_date and asset.disposal_date <= as_of:
            continue
        accumulated = to_millime(sum(
            (line.amount for line in asset.depreciation_lines.all()
             if line.period_end <= as_of), ZERO))
        gross = to_millime(asset.acquisition_cost)
        net = to_millime(gross - accumulated)
        rows.append({
            'id': asset.id,
            'reference': asset.reference,
            'name': asset.name,
            'account': asset.asset_account.code,
            'in_service_date': asset.in_service_date,
            'duration_years': asset.duration_years,
            'gross': gross,
            'accumulated': accumulated,
            'net': net,
            'status': asset.status,
        })
        totals['gross'] += gross
        totals['accumulated'] += accumulated
        totals['net'] += net

    return {
        'company': company.name,
        'as_of': as_of,
        'rows': rows,
        'totals': {k: to_millime(v) for k, v in totals.items()},
    }
