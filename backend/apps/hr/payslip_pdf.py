# backend/apps/hr/payslip_pdf.py
"""Bulletin de paie au format PDF.

Le document reprend les mentions attendues d'un bulletin tunisien : identité de
l'employeur et du salarié, numéro CNSS, période, temps de travail, détail des
gains et des retenues, net à payer, et **coût employeur** — ce dernier n'est pas
obligatoire mais évite au dirigeant de le recalculer à la main.

Les montants sont repris tels que figés sur le bulletin, jamais recalculés à
l'impression : un document remis au salarié doit dire demain exactement ce
qu'il disait le jour de sa remise.
"""
from decimal import Decimal
from html import escape

try:
    from weasyprint import HTML
except Exception:  # pragma: no cover — absent des images allégées (Celery)
    HTML = None

from apps.core.money import amount_to_french_words, format_tnd

# Sortis de la f-string : une apostrophe échappée y devient illisible.
ETAT_VERROU = 'Bulletin verrouillé — période clôturée.'
ETAT_PROVISOIRE = "Bulletin provisoire — la période n'est pas clôturée."

MOIS = ['janvier', 'février', 'mars', 'avril', 'mai', 'juin',
        'juillet', 'août', 'septembre', 'octobre', 'novembre', 'décembre']

STYLE = """
@page { size: A4; margin: 14mm 12mm; }
body { font-family: 'Helvetica', 'Arial', sans-serif; font-size: 9.5pt; color: #1a1a1a; }
h1 { font-size: 14pt; margin: 0 0 2mm; }
.muted { color: #666; }
.small { font-size: 8pt; }
table { width: 100%; border-collapse: collapse; }
.head td { vertical-align: top; padding: 0; }
.box { border: 1px solid #d4d4d4; border-radius: 3px; padding: 3mm; }
.period { text-align: center; background: #f4f4f5; border: 1px solid #d4d4d4;
          border-radius: 3px; padding: 2.5mm; margin: 4mm 0; font-size: 11pt; font-weight: bold; }
.lines { margin-top: 3mm; }
.lines th { background: #f4f4f5; border-bottom: 1px solid #d4d4d4; padding: 1.8mm 2mm;
            text-align: left; font-size: 8pt; text-transform: uppercase; color: #555; }
.lines td { padding: 1.6mm 2mm; border-bottom: 1px solid #eee; }
.num { text-align: right; font-variant-numeric: tabular-nums; white-space: nowrap; }
.section td { background: #fafafa; font-weight: bold; font-size: 8.5pt;
              text-transform: uppercase; color: #444; }
.total td { border-top: 1.5px solid #333; font-weight: bold; }
.net { margin-top: 4mm; border: 2px solid #333; border-radius: 3px; padding: 3mm; }
.net .amount { font-size: 15pt; font-weight: bold; }
.footer { margin-top: 6mm; font-size: 7.5pt; color: #777; }
.sign { margin-top: 10mm; }
.sign td { height: 18mm; vertical-align: top; font-size: 8pt; color: #555; }
"""


def _dt(value):
    return format_tnd(value or Decimal('0'))


def _rows(lines, kind):
    """Lignes d'une catégorie, avec base, taux et quantité quand ils existent."""
    html = []
    for l in lines:
        if l.kind != kind:
            continue
        base = _dt(l.base) if l.base is not None else ''
        taux = f'{l.rate:.2f} %'.replace('.', ',') if l.rate is not None else ''
        qte = f'{l.quantity:g}' if l.quantity is not None else ''
        html.append(
            f'<tr><td>{escape(l.label)}</td>'
            f'<td class="num muted small">{base}</td>'
            f'<td class="num muted small">{qte}</td>'
            f'<td class="num muted small">{taux}</td>'
            f'<td class="num">{_dt(l.amount)}</td></tr>')
    return ''.join(html)


def build_payslip_html(payslip):
    """Construit le HTML du bulletin. Isolé pour être testable sans weasyprint."""
    employee = payslip.employee
    company = payslip.company
    period = payslip.period
    lines = list(payslip.lines.all())

    gains = _rows(lines, 'earning')
    retenues = _rows(lines, 'deduction')
    patronales = _rows(lines, 'employer')

    adresse = ' — '.join(filter(None, [company.street, company.city]))
    net_lettres = amount_to_french_words(payslip.net_salary)
    from apps.billing.services import company_logo_data_uri
    logo = company_logo_data_uri(company)
    logo_html = f'<img src="{logo}" alt="Logo" style="max-height:44px;max-width:150px;"><br>' if logo else ''

    return f"""<!DOCTYPE html>
<html lang="fr"><head><meta charset="utf-8"><style>{STYLE}</style></head><body>

<table class="head"><tr>
  <td style="width:50%">
    {logo_html}<h1>{escape(company.name)}</h1>
    <div class="small muted">
      {escape(adresse)}<br>
      Matricule fiscal : {escape(company.tax_id or '—')}
    </div>
  </td>
  <td style="width:50%">
    <div class="box small">
      <strong>{escape(employee.full_name)}</strong><br>
      Matricule : {escape(employee.matricule)}<br>
      {f'CIN : {escape(employee.cin)}<br>' if employee.cin else ''}
      N° CNSS : {escape(employee.cnss_number or '—')}<br>
      {escape(employee.job_title or '')}
      {f'<br>Embauché le {employee.hire_date:%d/%m/%Y}' if employee.hire_date else ''}
    </div>
  </td>
</tr></table>

<div class="period">
  BULLETIN DE PAIE — {MOIS[period.month - 1].upper()} {period.year}
</div>

<table class="lines small">
  <tr>
    <td>Jours payés : <strong>{payslip.paid_days:g}</strong></td>
    <td>Jours travaillés : <strong>{payslip.worked_days:g}</strong></td>
    <td>Absences : <strong>{payslip.absence_days:g}</strong></td>
    <td>Heures supplémentaires : <strong>{payslip.overtime_hours:g}</strong></td>
  </tr>
</table>

<table class="lines">
  <thead><tr>
    <th style="width:44%">Désignation</th>
    <th class="num" style="width:16%">Base</th>
    <th class="num" style="width:10%">Nombre</th>
    <th class="num" style="width:12%">Taux</th>
    <th class="num" style="width:18%">Montant</th>
  </tr></thead>
  <tbody>
    <tr class="section"><td colspan="5">Gains</td></tr>
    {gains or '<tr><td colspan="5" class="muted">—</td></tr>'}
    <tr class="total"><td colspan="4">Salaire brut</td>
        <td class="num">{_dt(payslip.gross_salary)}</td></tr>

    <tr class="section"><td colspan="5">Retenues</td></tr>
    {retenues or '<tr><td colspan="5" class="muted">—</td></tr>'}
    <tr class="total"><td colspan="4">Total des retenues</td>
        <td class="num">{_dt(payslip.employee_contributions + payslip.income_tax
                            + payslip.advances + payslip.other_deductions)}</td></tr>
  </tbody>
</table>

<div class="net">
  <table><tr>
    <td>NET À PAYER</td>
    <td class="num amount">{_dt(payslip.net_salary)}</td>
  </tr></table>
  <div class="small muted" style="margin-top:1.5mm">
    Arrêté le présent bulletin à la somme de : {escape(net_lettres)}
  </div>
</div>

<table class="lines" style="margin-top:5mm">
  <thead><tr>
    <th style="width:44%">Charges patronales</th>
    <th class="num" style="width:16%">Base</th>
    <th class="num" style="width:10%"></th>
    <th class="num" style="width:12%">Taux</th>
    <th class="num" style="width:18%">Montant</th>
  </tr></thead>
  <tbody>
    {patronales or '<tr><td colspan="5" class="muted">—</td></tr>'}
    <tr class="total"><td colspan="4">Coût total employeur</td>
        <td class="num">{_dt(payslip.total_cost)}</td></tr>
  </tbody>
</table>

<table class="sign"><tr>
  <td style="width:50%">Signature de l'employeur</td>
  <td style="width:50%">Signature du salarié</td>
</tr></table>

<div class="footer">
  Document à conserver sans limitation de durée.
  {ETAT_VERROU if payslip.is_locked else ETAT_PROVISOIRE}
</div>

</body></html>"""


def render_payslip_pdf(payslip):
    """Rend le bulletin en PDF. Lève ``RuntimeError`` si weasyprint est absent."""
    if HTML is None:
        raise RuntimeError(
            "Génération PDF indisponible : weasyprint n'est pas installé sur cette instance.")
    return HTML(string=build_payslip_html(payslip)).write_pdf()


def payslip_filename(payslip):
    """Nom de fichier lisible : bulletin_E001_2026-06.pdf."""
    return (f'bulletin_{payslip.employee.matricule}_'
            f'{payslip.period.year}-{payslip.period.month:02d}.pdf')
