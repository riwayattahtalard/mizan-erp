# backend/apps/accounting/services/annual_tax.py
"""
Déclarations annuelles : acomptes provisionnels et déclaration de l'employeur.

Ces deux échéances figuraient déjà au calendrier fiscal, mais sans montant —
elles dépendent de l'exercice précédent, que l'application ne savait pas encore
exploiter. Elles sont maintenant chiffrées.

**Acomptes provisionnels.** Trois acomptes de 30 % de l'impôt de l'exercice
précédent, exigibles les 25 juin, 25 septembre et 25 décembre. L'impôt servant
de base est ici *estimé* à partir du résultat comptable et du taux d'imposition
de la société : le résultat **fiscal** suppose des réintégrations et des
déductions que seul celui qui établit la liasse peut arrêter. Le chiffre donné
est donc une prévision de trésorerie, pas une déclaration.

**Déclaration de l'employeur** (30 avril). Récapitulatif annuel des retenues à
la source opérées : sur les fournisseurs, depuis les règlements ; sur les
salaires, depuis les bulletins de paie.
"""
from datetime import date
from decimal import Decimal

from apps.core.money import to_millime

ZERO = Decimal('0.000')

# Échéances des acomptes : (mois, jour, part de l'impôt de référence).
INSTALMENTS = ((6, 25), (9, 25), (12, 25))
INSTALMENT_RATE = Decimal('0.30')


def provisional_instalments(company, year):
    """
    Acomptes provisionnels dus au titre de ``year``, estimés sur l'exercice N-1.

    ``year`` est l'année de paiement : les acomptes de 2027 se calculent sur
    l'impôt de l'exercice 2026.
    """
    from apps.accounting.services import closing, reports

    base_year = year - 1
    start, end = closing.bounds_for(company, base_year)
    statement = reports.income_statement(company, start, end)
    accounting_result = to_millime(statement['resultat_net'])

    rate = _corporate_tax_rate(company)
    estimated_tax = to_millime(accounting_result * rate) if accounting_result > ZERO else ZERO
    instalment = to_millime(estimated_tax * INSTALMENT_RATE)

    return {
        'year': year,
        'base_year': base_year,
        'base_period': {'start': start, 'end': end},
        'accounting_result': accounting_result,
        'tax_rate': rate,
        'estimated_tax': estimated_tax,
        'instalment_rate': INSTALMENT_RATE,
        'instalments': [
            {'rank': index + 1,
             'due_date': date(year, month, day),
             'amount': instalment}
            for index, (month, day) in enumerate(INSTALMENTS)
        ],
        'total': to_millime(instalment * len(INSTALMENTS)),
        'is_estimate': True,
        'caveat': (
            "Montant estimé à partir du résultat comptable : le résultat fiscal "
            "suppose des réintégrations et des déductions que seul votre "
            "expert-comptable peut arrêter. À utiliser pour prévoir la "
            "trésorerie, pas pour déclarer."
        ),
    }


def _corporate_tax_rate(company):
    """Taux d'impôt de la société ; 15 % à défaut (taux de droit commun)."""
    rate = getattr(company, 'corporate_tax_rate', None)
    if rate in (None, ''):
        return Decimal('0.15')
    return Decimal(str(rate)) / Decimal('100')


def employer_declaration(company, year):
    """
    Déclaration de l'employeur : récapitulatif annuel des retenues opérées.

    Deux volets, parce que les annexes de la déclaration les séparent : les
    retenues sur honoraires et achats (fournisseurs) et celles sur salaires.
    """
    from apps.purchasing.models import SupplierPayment

    start, end = date(year, 1, 1), date(year, 12, 31)

    suppliers = {}
    payments = (SupplierPayment.objects
                .filter(company=company, payment_date__gte=start, payment_date__lte=end,
                        withholding_amount__gt=0)
                .select_related('supplier'))
    for payment in payments:
        contact = payment.supplier
        row = suppliers.setdefault(contact.id, {
            'name': contact.get_display_name(),
            'tax_id': getattr(contact, 'tax_id', '') or '',
            'gross': ZERO, 'withheld': ZERO, 'count': 0,
        })
        row['gross'] += to_millime(payment.amount)
        row['withheld'] += to_millime(payment.withholding_amount)
        row['count'] += 1

    supplier_rows = sorted(
        ({**row, 'gross': to_millime(row['gross']), 'withheld': to_millime(row['withheld'])}
         for row in suppliers.values()),
        key=lambda r: r['name'])

    salary_rows, salary_gross, salary_withheld = _salary_withholdings(company, year)

    return {
        'company': company.name,
        'year': year,
        'suppliers': supplier_rows,
        'suppliers_total': {
            'gross': to_millime(sum((r['gross'] for r in supplier_rows), ZERO)),
            'withheld': to_millime(sum((r['withheld'] for r in supplier_rows), ZERO)),
        },
        'salaries': salary_rows,
        'salaries_total': {'gross': salary_gross, 'withheld': salary_withheld},
        'grand_total_withheld': to_millime(
            sum((r['withheld'] for r in supplier_rows), ZERO) + salary_withheld),
        'note': (
            "Ce récapitulatif alimente la déclaration de l'employeur du 30 avril. "
            "Le dépôt XML des certificats de retenue se fait par ailleurs depuis "
            "l'export TEJ."
        ),
    }


def _salary_withholdings(company, year):
    """Retenues sur salaires de l'année, par salarié, depuis les bulletins."""
    try:
        from apps.hr.models import Payslip
    except ImportError:                       # pragma: no cover - module absent
        return [], ZERO, ZERO

    payslips = (Payslip.objects
                .filter(company=company, period__year=year)
                .select_related('employee'))

    employees = {}
    for payslip in payslips:
        employee = payslip.employee
        row = employees.setdefault(employee.id, {
            'name': f"{employee.first_name} {employee.last_name}".strip(),
            'cnss': getattr(employee, 'cnss_number', '') or '',
            'gross': ZERO, 'withheld': ZERO, 'payslips': 0,
        })
        row['gross'] += to_millime(payslip.gross_salary)
        row['withheld'] += to_millime(payslip.income_tax)
        row['payslips'] += 1

    rows = sorted(
        ({**row, 'gross': to_millime(row['gross']), 'withheld': to_millime(row['withheld'])}
         for row in employees.values()),
        key=lambda r: r['name'])
    return (rows,
            to_millime(sum((r['gross'] for r in rows), ZERO)),
            to_millime(sum((r['withheld'] for r in rows), ZERO)))
