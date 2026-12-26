# backend/apps/accounting/services/posting.py
"""
Auto-posting service: turn business documents (invoices, payments) into balanced
double-entry journal entries following Tunisian SCE conventions.

Le grand livre est tenu **en dinars**. Un document libellé en devise est
converti à son cours (``exchange_rate``) avant d'être porté au journal ; sans
cours renseigné, il n'est pas comptabilisé et remonte au diagnostic.

Sales invoice (Journal des ventes, VT)::

    Débit  411  Clients              = TTC
    Crédit 706  Prestations de svc   = HT des lignes de service
    Crédit 707  Ventes de m/ses      = HT des lignes de marchandise
    Crédit 4367 TVA collectée        = TVA
    Crédit 4368 FODEC                = FODEC
    Crédit 4369 Droit de timbre      = timbre

Customer payment (Journal de banque/caisse, BQ/CA)::

    Débit  532/54  Banque/Caisse     = montant réglé
    Crédit 411     Clients           = montant réglé

Purchase invoice (Journal des achats, AC)::

    Débit  607/61  Achats / Services extérieurs = HT
    Débit  4366    TVA déductible               = TVA
    Débit  63      Impôts et taxes              = timbre subi
    Crédit 401     Fournisseurs                 = TTC

Supplier payment (Journal de banque/caisse, BQ/CA)::

    Débit  401     Fournisseurs      = montant imputé
    Crédit 532/54  Banque/Caisse     = net versé
    Crédit 4362    RS à reverser     = retenue opérée

Payroll, one entry per month (Opérations diverses, OD)::

    Débit  64      Charges de personnel   = brut + charges patronales
    Crédit 425     Rémunérations dues     = brut - cotisations salariales - IRPP
    Crédit 432     CNSS                   = cotisations salariales + patronales
    Crédit 4362    IRPP retenu            = impôt sur le revenu retenu

Expense claim (OD si avancée par le salarié, BQ/CA sinon)::

    Débit  62      Autres services extérieurs = HT
    Débit  4366    TVA déductible             = TVA
    Crédit 4257    Notes de frais à rembourser (ou 532/54 si payée par la société)
"""
from datetime import date as _date
import logging
from contextlib import contextmanager
from decimal import Decimal
from django.db import IntegrityError, transaction

from apps.core.money import to_millime
from apps.accounting.models import LedgerAccount, JournalEntry, JournalEntryLine
from apps.accounting import chart_of_accounts as coa

ZERO = Decimal('0.000')
logger = logging.getLogger(__name__)

# Interrupteur global : les imports en masse (Odoo) écrivent déjà leurs propres
# écritures et n'ont pas à repasser par la comptabilisation automatique.
AUTO_POST_ENABLED = True


@contextmanager
def auto_post_disabled():
    """
    Suspend la comptabilisation automatique le temps d'un import en masse.

    Sans ça, importer le grand livre réel d'Odoo ferait générer à l'application
    ses propres écritures sur les mêmes factures : deux comptabilités
    concurrentes sur les mêmes pièces, et un import qui rampe.
    """
    global AUTO_POST_ENABLED
    previous = AUTO_POST_ENABLED
    AUTO_POST_ENABLED = False
    try:
        yield
    finally:
        AUTO_POST_ENABLED = previous


class PostingError(Exception):
    pass


class ForeignCurrencyError(PostingError):
    """Document en devise sans cours : impossible de le porter au grand livre."""


def exchange_rate(document):
    """
    Cours à appliquer pour porter un document au grand livre.

    **Le grand livre est tenu en dinars.** Un document libellé en devise doit
    donc être converti à son cours du jour. Auparavant rien ne convertissait :
    une facture de 1 000 € entrait au journal pour 1 000 dinars, et les états
    additionnaient des euros à des dinars sans que rien ne le signale.

    Une devise étrangère sans cours renseigné fait échouer la comptabilisation
    plutôt que d'écrire un montant faux : le document est enregistré, et le
    diagnostic ``/accounting/journal-status/`` le fait remonter.
    """
    rate = Decimal(str(getattr(document, 'exchange_rate', 1) or 1))
    currency = getattr(document, 'currency', None)
    if currency is None:
        return rate                       # pas de devise portée = dinar

    fonctionnelle = getattr(getattr(document.company, 'default_currency', None), 'code', None)
    if currency.code == (fonctionnelle or 'TND'):
        return Decimal('1')

    if rate <= 0 or rate == Decimal('1'):
        raise ForeignCurrencyError(
            f"Document en {currency.code} sans cours de change : renseignez le "
            f"cours du jour pour qu'il puisse être comptabilisé en dinars.")
    return rate


def _tnd(amount, rate):
    """Montant du document converti en dinars, arrondi au millime."""
    return to_millime(Decimal(str(amount or 0)) * rate)


class PeriodLockedError(PostingError):
    """La date du document tombe dans une période comptable verrouillée."""


def _assert_period_open(company, date, what):
    lock = getattr(company, 'accounting_lock_date', None)
    if lock and date and date <= lock:
        raise PeriodLockedError(
            f"Période verrouillée jusqu'au {lock.strftime('%d/%m/%Y')} : "
            f"{what} daté du {date.strftime('%d/%m/%Y')} ne peut pas être comptabilisé."
        )


def _drop_existing(queryset):
    """
    Supprime les écritures générées d'un document.

    On passe par ``delete()`` sur chaque objet pour que le verrou de période
    s'applique : un ``queryset.delete()`` court-circuiterait le modèle.
    """
    for entry in queryset:
        entry.delete()


def _account(company, code):
    try:
        return LedgerAccount.objects.get(company=company, code=code)
    except LedgerAccount.DoesNotExist:
        raise PostingError(
            f"Compte {code} introuvable pour {company.name}. "
            f"Exécutez 'seed_tunisian_accounts' d'abord."
        )


def next_manual_entry_number(company, date):
    """Numéro de pièce d'une écriture saisie à la main (journal OD)."""
    return _next_entry_number(company, 'OD', date)


# Le numéro se calcule depuis les numéros déjà pris : deux écritures créées en
# même temps peuvent viser le même. C'est la contrainte d'unicité qui tranche,
# et on recommence avec le numéro suivant. Trois tentatives suffisent largement
# — au-delà, ce n'est plus une course mais une anomalie qu'il vaut mieux voir.
NUMBERING_ATTEMPTS = 3


def create_entry(company, journal, date, **fields):
    """
    Crée une écriture en lui attribuant son numéro de pièce, sans collision.

    Le numéro était calculé puis utilisé tel quel : sous charge, deux écritures
    concurrentes tombaient sur le même et la seconde échouait sur la contrainte
    d'unicité — en faisant échouer, selon les cas, l'enregistrement du document.
    Chaque tentative est isolée dans son point de reprise pour que l'échec
    n'invalide pas la transaction en cours.
    """
    derniere = None
    for _ in range(NUMBERING_ATTEMPTS):
        numero = _next_entry_number(company, journal, date)
        try:
            with transaction.atomic():
                return JournalEntry.objects.create(
                    company=company, journal=journal, date=date,
                    entry_number=numero, **fields)
        except IntegrityError as exc:
            derniere = exc
    raise PostingError(
        f"Impossible d'attribuer un numéro de pièce dans le journal {journal} "
        f"après {NUMBERING_ATTEMPTS} tentatives : {derniere}")


def _next_entry_number(company, journal, date):
    """
    Numéro de pièce séquentiel par société/journal/année, ex. VT-2026-0001.

    On repart du **plus grand numéro déjà attribué**, jamais du nombre
    d'écritures : compter donne le même numéro à deux écritures dès qu'une
    pièce est supprimée, et le même numéro à toute une série quand elles sont
    créées en lot.
    """
    # Django ne convertit les valeurs de champ qu'à l'écriture : une instance
    # créée avec ``invoice_date='2026-06-01'`` porte encore une chaîne en
    # mémoire. Ce helper est appelé depuis des signaux, donc sur des instances
    # fraîchement créées : il doit accepter les deux.
    if isinstance(date, str):
        date = _date.fromisoformat(date)
    prefix = f"{journal}-{date.year}-"
    existing = (JournalEntry.objects
                .filter(company=company, entry_number__startswith=prefix)
                .values_list('entry_number', flat=True))
    highest = 0
    for number in existing:
        try:
            highest = max(highest, int(number[len(prefix):]))
        except (ValueError, TypeError):
            continue
    return f"{prefix}{highest + 1:04d}"


@transaction.atomic
def post_invoice(invoice, created_by=None, repost=False):
    """
    Create (or re-create) the sales journal entry for an invoice.

    Draft and cancelled invoices are skipped. Returns the JournalEntry or None.
    """
    if not invoice.exists_in_accounting:
        # Retour au brouillon ou annulation : l'écriture n'a plus lieu d'être.
        # Une facture soldée par un avoir garde la sienne — c'est l'avoir qui la
        # contrepasse, et la supprimer laisserait la contrepassation seule.
        _drop_existing(JournalEntry.objects.filter(source_invoice=invoice))
        return None

    existing = JournalEntry.objects.filter(source_invoice=invoice).first()
    if existing and not repost:
        return existing
    if existing:
        existing.delete()

    company = invoice.company
    _assert_period_open(company, invoice.invoice_date, f"la facture {invoice.invoice_number}")

    if to_millime(invoice.total_amount) <= ZERO:
        return None      # facture encore sans ligne : rien à comptabiliser

    rate = exchange_rate(invoice)
    ht = _tnd(invoice.subtotal_ht, rate)
    tva = _tnd(invoice.total_tax, rate)
    fodec = _tnd(invoice.fodec_amount, rate)
    timbre = _tnd(invoice.stamp_duty, rate)
    ttc = _tnd(invoice.total_amount, rate)

    is_credit_note = getattr(invoice, 'document_type', 'invoice') == 'credit_note'
    doc_label = 'Avoir' if is_credit_note else 'Facture'

    entry = create_entry(
        company, 'VT', invoice.invoice_date,
        reference=invoice.invoice_number,
        label=f"{doc_label} {invoice.invoice_number} - {invoice.contact.get_display_name()}",
        source_invoice=invoice,
        created_by=created_by,
    )

    lines = [(coa.ACC_CLIENTS, ttc, ZERO)]     # Débit clients (TTC)
    for code, amount in _sales_accounts(invoice, ht, rate):
        lines.append((code, ZERO, amount))     # Crédit ventes (HT), par nature
    if tva > ZERO:
        lines.append((coa.ACC_VAT_COLLECTED, ZERO, tva))
    if fodec > ZERO:
        lines.append((coa.ACC_FODEC_COLLECTED, ZERO, fodec))
    if timbre > ZERO:
        lines.append((coa.ACC_STAMP_DUTY, ZERO, timbre))

    # Un avoir contrepasse la facture : mêmes comptes, sens inversé.
    if is_credit_note:
        lines = [(code, credit, debit) for code, debit, credit in lines]

    _write_lines(entry, company, lines, label=entry.label, partner=invoice.contact)
    _assert_balanced(entry)
    # Échéance sur la ligne client : la balance âgée classe par elle.
    entry.lines.filter(account__code=coa.ACC_CLIENTS).update(due_date=invoice.due_date)
    _letter(invoice.reversed_invoice if is_credit_note else invoice)
    return entry


def _letter(invoice):
    from apps.accounting.services.lettering import letter_invoice
    if invoice is not None:
        letter_invoice(invoice)


def _sales_accounts(invoice, total_ht, rate=Decimal('1')):
    """
    Ventile le HT d'une facture sur ses comptes de produits.

    Le compte est celui de la **catégorie de l'article** quand il est paramétré
    — cette configuration existait de longue date dans le catalogue mais aucune
    écriture ne la lisait, si bien que la renseigner ne changeait rien. À
    défaut, la nature de l'article tranche : un service va en 706, une
    marchandise en 707. Une ligne sans article est traitée comme une
    prestation, symétriquement au cycle achats où une ligne sans article part
    en services extérieurs.

    Auparavant tout le chiffre d'affaires était crédité en 707 « Ventes de
    marchandises », y compris chez une entreprise qui ne vend que des services.

    Renvoie ``[(code, montant)]`` dont la somme vaut exactement ``total_ht`` :
    l'écart d'arrondi de la ventilation est absorbé par la plus grosse part,
    sinon l'écriture ne s'équilibrerait plus au millime près.
    """
    by_account = {}
    for item in invoice.line_items.select_related('article__category__income_account'):
        code = _sales_account_code(item)
        by_account[code] = by_account.get(code, ZERO) + _tnd(item.line_total, rate)

    rows = [(code, to_millime(amount))
            for code, amount in sorted(by_account.items()) if amount != ZERO]
    if not rows:
        # Facture dont le HT ne vient pas des lignes (import, reprise d'à-nouveau).
        return [(coa.ACC_SALES_SERVICES, total_ht)]

    ecart = to_millime(total_ht - sum(amount for _, amount in rows))
    if ecart != ZERO:
        biggest = max(range(len(rows)), key=lambda i: abs(rows[i][1]))
        code, amount = rows[biggest]
        rows[biggest] = (code, to_millime(amount + ecart))
    return rows


def _sales_account_code(item):
    """Compte de produit d'une ligne de facture."""
    article = getattr(item, 'article', None)
    if article is not None:
        category = getattr(article, 'category', None)
        account = getattr(category, 'income_account', None) if category else None
        if account is not None:
            return account.code
        if article.article_type != 'service':
            return coa.ACC_SALES_GOODS
    return coa.ACC_SALES_SERVICES


@transaction.atomic
def post_payment(payment, created_by=None, repost=False):
    """Create the treasury journal entry for a completed customer payment."""
    if payment.status != 'completed':
        _drop_existing(JournalEntry.objects.filter(source_payment=payment))
        _letter(payment.invoice if payment.invoice_id else None)
        return None

    existing = JournalEntry.objects.filter(source_payment=payment).first()
    if existing and not repost:
        return existing
    if existing:
        existing.delete()

    company = payment.company
    _assert_period_open(company, payment.payment_date, "le règlement client")
    amount = to_millime(payment.amount)
    withholding = to_millime(getattr(payment, 'withholding_amount', 0) or 0)
    journal = 'CA' if payment.payment_method == 'cash' else 'BQ'
    treasury_code = coa.ACC_CASH if payment.payment_method == 'cash' else coa.ACC_BANK

    entry = create_entry(
        company, journal, payment.payment_date,
        reference=payment.payment_number or payment.reference,
        label=f"Règlement facture {payment.invoice.invoice_number} - {payment.contact.get_display_name()}",
        source_payment=payment,
        created_by=created_by,
    )

    # La retenue à la source subie est une avance d'impôt (4364) : le client
    # ne verse que le net, mais sa dette (411) est soldée du montant total.
    # Un règlement 100 % RS (bouton « Solder par RS ») n'a pas de ligne trésorerie.
    lines = []
    if amount - withholding > ZERO:
        lines.append((treasury_code, amount - withholding, ZERO))  # Débit trésorerie (net)
    if withholding > ZERO:
        lines.append((coa.ACC_WHT_SUFFERED, withholding, ZERO))
    lines.append((coa.ACC_CLIENTS, ZERO, amount))      # Crédit clients (total)
    _write_lines(entry, company, lines, label=entry.label, partner=payment.contact)
    _assert_balanced(entry)
    _letter(payment.invoice if payment.invoice_id else None)
    return entry


@transaction.atomic
def post_purchase_invoice(invoice, created_by=None, repost=False):
    """
    Écriture du journal des achats pour une facture fournisseur.

    Le compte de charge est choisi par défaut d'après la nature de la ligne :
    ``607`` quand elle porte un article (marchandise), ``61`` sinon
    (prestation). C'est une convention de départ, pas une vérité comptable —
    le comptable affine par une écriture d'ajustement (OD) si nécessaire.
    """
    if invoice.status == 'cancelled':
        _drop_existing(JournalEntry.objects.filter(source_purchase_invoice=invoice))
        return None

    existing = JournalEntry.objects.filter(source_purchase_invoice=invoice).first()
    if existing and not repost:
        return existing
    if existing:
        existing.delete()

    company = invoice.company
    _assert_period_open(company, invoice.invoice_date,
                        f"la facture d'achat {invoice.invoice_number}")

    ttc = to_millime(invoice.total_amount)
    if ttc <= ZERO:
        return None

    entry = create_entry(
        company, 'AC', invoice.invoice_date,
        reference=invoice.invoice_number,
        label=f"Facture d'achat {invoice.invoice_number} - {invoice.supplier.get_display_name()}",
        source_purchase_invoice=invoice,
        created_by=created_by,
    )

    # Regroupement des lignes par compte de charge : une écriture lisible plutôt
    # qu'une ligne comptable par ligne de facture.
    by_account = {}
    for item in invoice.line_items.all():
        code = coa.ACC_PURCHASES_GOODS if item.article_id else coa.ACC_PURCHASES_SERVICES
        by_account[code] = by_account.get(code, ZERO) + to_millime(item.line_total)

    lines = [(code, amount, ZERO) for code, amount in sorted(by_account.items()) if amount != ZERO]
    tva = to_millime(invoice.total_tax)
    if tva > ZERO:
        lines.append((coa.ACC_VAT_DEDUCTIBLE, tva, ZERO))
    # Le timbre subi est une charge, pas une taxe récupérable : il ne va jamais
    # en TVA déductible. Sans lui, l'écriture ne portait pas le TTC réellement
    # dû au fournisseur.
    timbre = to_millime(getattr(invoice, 'stamp_duty', 0) or 0)
    if timbre > ZERO:
        lines.append((coa.ACC_TAXES_EXPENSE, timbre, ZERO))
    lines.append((coa.ACC_SUPPLIERS, ZERO, ttc))

    _write_lines(entry, company, lines, label=entry.label, partner=invoice.supplier)
    _assert_balanced(entry)
    return entry


@transaction.atomic
def post_supplier_payment(payment, created_by=None, repost=False):
    """
    Écriture de trésorerie pour un règlement fournisseur.

    La retenue à la source opérée sur le fournisseur n'est pas versée : elle
    reste due au Trésor (4362) et fait l'objet d'un certificat.
    """
    existing = JournalEntry.objects.filter(source_supplier_payment=payment).first()
    if existing and not repost:
        return existing
    if existing:
        existing.delete()

    company = payment.company
    _assert_period_open(company, payment.payment_date, "le règlement fournisseur")

    amount = to_millime(payment.amount)
    if amount <= ZERO:
        return None
    withholding = to_millime(getattr(payment, 'withholding_amount', 0) or 0)
    journal = 'CA' if payment.payment_method == 'cash' else 'BQ'
    treasury_code = coa.ACC_CASH if payment.payment_method == 'cash' else coa.ACC_BANK

    entry = create_entry(
        company, journal, payment.payment_date,
        reference=payment.reference or '',
        label=(f"Règlement fournisseur "
               f"{payment.purchase_invoice.invoice_number if payment.purchase_invoice_id else '(sans facture)'} - "
               f"{payment.supplier.get_display_name()}"),
        source_supplier_payment=payment,
        created_by=created_by,
    )

    lines = [(coa.ACC_SUPPLIERS, amount, ZERO)]        # Débit fournisseur (dette soldée)
    if amount - withholding > ZERO:
        lines.append((treasury_code, ZERO, amount - withholding))
    if withholding > ZERO:
        lines.append((coa.ACC_WHT_PAYABLE, ZERO, withholding))

    _write_lines(entry, company, lines, label=entry.label, partner=payment.supplier)
    _assert_balanced(entry)
    return entry


@transaction.atomic
def post_payroll_period(period, created_by=None, repost=False):
    """
    Écriture de paie du mois, agrégée sur tous les bulletins de la période.

    On ne comptabilise que les périodes **clôturées** : tant que la paie est
    ouverte, les montants bougent encore. Le compte 425 est crédité du brut
    diminué des cotisations salariales et de l'IRPP — les avances déjà versées
    l'ont débité au moment de leur paiement et s'y soldent donc naturellement.
    """
    if period.status != 'closed':
        _drop_existing(JournalEntry.objects.filter(source_payroll_period=period))
        return None

    existing = JournalEntry.objects.filter(source_payroll_period=period).first()
    if existing and not repost:
        return existing
    if existing:
        existing.delete()

    payslips = list(period.payslips.all())
    if not payslips:
        return None

    def total(field):
        return to_millime(sum((getattr(p, field) or ZERO) for p in payslips))

    gross = total('gross_salary')
    employee_contrib = total('employee_contributions')
    employer_contrib = total('employer_contributions')
    income_tax = total('income_tax')
    if gross <= ZERO:
        return None

    company = period.company
    entry_date = period.payment_date or period.end_date
    _assert_period_open(company, entry_date, f"la paie {period.month:02d}/{period.year}")

    entry = create_entry(
        company, 'OD', entry_date,
        reference=f"PAIE-{period.year}-{period.month:02d}",
        label=f"Paie {period.month:02d}/{period.year} — {len(payslips)} bulletin(s)",
        source_payroll_period=period,
        created_by=created_by,
    )

    lines = [
        (coa.ACC_PAYROLL_EXPENSE, to_millime(gross + employer_contrib), ZERO),
        (coa.ACC_STAFF_PAYABLE, ZERO, to_millime(gross - employee_contrib - income_tax)),
    ]
    if employee_contrib + employer_contrib > ZERO:
        lines.append((coa.ACC_SOCIAL_SECURITY, ZERO, to_millime(employee_contrib + employer_contrib)))
    if income_tax > ZERO:
        lines.append((coa.ACC_WHT_PAYABLE, ZERO, income_tax))

    _write_lines(entry, company, lines, label=entry.label)
    _assert_balanced(entry)
    return entry


@transaction.atomic
def post_expense(expense, created_by=None, repost=False):
    """
    Écriture d'une note de frais validée.

    Une note en attente de validation est une demande, pas une charge : seules
    les notes validées ou remboursées sont comptabilisées. La contrepartie
    dépend de qui a payé — le salarié (dette envers lui) ou la société.
    """
    if expense.status not in expense.COUNTED_STATUSES:
        _drop_existing(JournalEntry.objects.filter(source_expense=expense))
        return None

    existing = JournalEntry.objects.filter(source_expense=expense).first()
    if existing and not repost:
        return existing
    if existing:
        existing.delete()

    ht = to_millime(expense.amount_ht)
    tva = to_millime(expense.tax_amount)
    ttc = to_millime(expense.amount_ttc)
    if ttc <= ZERO:
        return None

    company = expense.company
    _assert_period_open(company, expense.date, "la note de frais")

    if expense.payment_method == 'cash':
        journal, counterpart = 'CA', coa.ACC_CASH
    elif expense.payment_method == 'company_card':
        journal, counterpart = 'BQ', coa.ACC_BANK
    else:                                   # avance personnelle : dette envers le salarié
        journal, counterpart = 'OD', coa.ACC_STAFF_EXPENSE_CLAIMS

    entry = create_entry(
        company, journal, expense.date,
        reference=expense.merchant or '',
        label=(f"Note de frais {expense.category.name} — "
               f"{expense.user.get_full_name() or expense.user.username}"),
        source_expense=expense,
        created_by=created_by,
    )

    lines = [(coa.ACC_EXPENSE_CLAIMS, ht, ZERO)]
    if tva > ZERO:
        lines.append((coa.ACC_VAT_DEDUCTIBLE, tva, ZERO))
    lines.append((counterpart, ZERO, ttc))

    _write_lines(entry, company, lines, label=entry.label)
    _assert_balanced(entry)
    return entry


def _write_lines(entry, company, lines, label='', partner=None):
    """
    Écrit les lignes ``(code, débit, crédit)`` de l'écriture.

    ``partner`` est porté par les lignes de comptes collectifs (clients,
    fournisseurs, personnel) : sans lui, le livre des tiers et la balance âgée
    — qui filtrent sur ``partner__isnull=False`` — ne verraient rien.
    """
    for code, debit, credit in lines:
        account = _account(company, code)
        JournalEntryLine.objects.create(
            entry=entry,
            account=account,
            label=label,
            debit=debit,
            credit=credit,
            partner=partner if account.reconcile else None,
        )


def _assert_balanced(entry):
    if not entry.is_balanced:
        raise PostingError(
            f"Écriture déséquilibrée {entry.entry_number}: "
            f"débit {entry.total_debit} ≠ crédit {entry.total_credit}"
        )
