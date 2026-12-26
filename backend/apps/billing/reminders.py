# backend/apps/billing/reminders.py
"""
Relances automatiques d'impayés — configurables PAR SOCIÉTÉ.

Réglages dans ``Company.reminder_settings`` (JSON) :
  - enabled       : False par défaut (aucun envoi tant que non activé)
  - days          : niveaux de relance en jours après échéance, ex. [7, 15, 30]
  - mode          : 'all' (tous les clients) | 'selected' (sélection)
  - contact_ids   : clients ciblés quand mode='selected'
  - min_due_date  : date plancher — les factures échues AVANT cette date ne sont
                    jamais relancées (protège des milliers d'anciennes factures
                    importées). Par défaut : date d'activation côté UI.

Anti-doublon : une facture ne reçoit qu'UNE relance par niveau (InvoiceReminder).
L'envoi utilise la configuration email de la société (apps.core.emailing).
"""
import logging
import re
from datetime import date
from urllib.parse import quote

from django.utils.dateparse import parse_date

logger = logging.getLogger(__name__)


def _normalize_tn_phone(raw):
    """Numéro au format international sans '+', prêt pour wa.me. None si vide.

    Un numéro tunisien local à 8 chiffres est préfixé par 216. Un numéro déjà
    international (216..., 00..., autre indicatif) est conservé.
    """
    if not raw:
        return None
    digits = re.sub(r'\D', '', raw)
    if not digits:
        return None
    if digits.startswith('00'):
        digits = digits[2:]
    if not digits.startswith('216') and len(digits) == 8:
        digits = '216' + digits
    return digits if len(digits) >= 8 else None


def whatsapp_reminder_link(company, invoice):
    """Lien wa.me pré-rempli pour relancer un client par WhatsApp.

    Aucun envoi automatique, aucune API : l'utilisateur clique et envoie depuis
    son propre WhatsApp (100 % gratuit). Retourne {'url', 'phone', 'has_phone'}.
    """
    contact = invoice.contact
    phone = _normalize_tn_phone(getattr(contact, 'phone', '') or getattr(contact, 'mobile', ''))
    company_name = company.legal_name or company.name

    parts = [f"Bonjour {contact.name},", ""]
    line = (f"Rappel : la facture {invoice.invoice_number} du "
            f"{invoice.invoice_date.strftime('%d/%m/%Y')} d'un montant de "
            f"{invoice.remaining_amount} TND reste à régler")
    if invoice.due_date:
        overdue = (date.today() - invoice.due_date).days
        line += f" (échéance {invoice.due_date.strftime('%d/%m/%Y')}"
        line += f", dépassée de {overdue} j)." if overdue > 0 else ")."
    else:
        line += "."
    parts += [line, "", "Merci de votre règlement.", company_name]
    if company.phone:
        parts.append(company.phone)
    text = quote("\n".join(parts))

    if phone:
        url = f"https://wa.me/{phone}?text={text}"
    else:
        # Sans numéro exploitable : WhatsApp ouvre le sélecteur de contact.
        url = f"https://api.whatsapp.com/send?text={text}"
    return {'url': url, 'phone': phone or '', 'has_phone': bool(phone)}

REMINDER_DEFAULTS = {
    'enabled': False,
    'days': [7, 15, 30],
    'mode': 'all',            # all | selected
    'contact_ids': [],
    'min_due_date': None,     # 'YYYY-MM-DD'
}


def get_reminder_settings(company):
    stored = getattr(company, 'reminder_settings', None)
    stored = stored if isinstance(stored, dict) else {}
    s = dict(REMINDER_DEFAULTS)
    s.update({k: v for k, v in stored.items() if k in REMINDER_DEFAULTS})
    try:
        s['days'] = sorted({int(d) for d in (s['days'] or []) if int(d) > 0})
    except (TypeError, ValueError):
        s['days'] = list(REMINDER_DEFAULTS['days'])
    s['mode'] = s['mode'] if s['mode'] in ('all', 'selected') else 'all'
    s['contact_ids'] = [int(c) for c in (s['contact_ids'] or []) if str(c).isdigit()]
    s['enabled'] = bool(s['enabled'])
    return s


def pending_reminders(company, today=None):
    """Relances à envoyer aujourd'hui : (invoice, niveau, email) par facture.

    Une facture est éligible si : impayée (open/partially_paid/overdue avec
    reste dû), échue depuis >= un niveau non encore relancé, échéance >= date
    plancher, client ciblé et joignable par email. On n'envoie que le niveau
    le plus élevé atteint (pas de rattrapage multiple).
    """
    from apps.billing.models import Invoice, InvoiceReminder

    s = get_reminder_settings(company)
    if not s['enabled'] or not s['days']:
        return []

    today = today or date.today()
    min_due = parse_date(s['min_due_date']) if s['min_due_date'] else None
    if min_due is None:
        # Sans plancher explicite, ne rien relancer d'antérieur à aujourd'hui :
        # évite d'arroser des années d'historique importé.
        min_due = today

    qs = (Invoice.objects
          .filter(company=company, document_type='invoice',
                  status__in=('open', 'partially_paid', 'overdue'),
                  remaining_amount__gt=0,
                  due_date__lt=today, due_date__gte=min_due)
          .exclude(contact__email='')
          .select_related('contact'))
    if s['mode'] == 'selected':
        if not s['contact_ids']:
            return []
        qs = qs.filter(contact_id__in=s['contact_ids'])

    already = {}
    for inv_id, level in InvoiceReminder.objects.filter(
            company=company, invoice__in=qs).values_list('invoice_id', 'level_days'):
        already.setdefault(inv_id, set()).add(level)

    out = []
    for inv in qs:
        overdue_days = (today - inv.due_date).days
        reached = [d for d in s['days'] if overdue_days >= d]
        if not reached:
            continue
        level = max(reached)
        if level in already.get(inv.id, set()):
            continue
        out.append({
            'invoice': inv,
            'level': level,
            'overdue_days': overdue_days,
            'email': inv.contact.email,
        })
    return out


def _reminder_email(company, contact_name, invoice, overdue_days):
    company_name = company.legal_name or company.name
    subject = f"Rappel — facture {invoice.invoice_number} échue ({company_name})"
    body = (
        f"Bonjour,\n\n"
        f"Sauf erreur de notre part, la facture {invoice.invoice_number} "
        f"du {invoice.invoice_date.strftime('%d/%m/%Y')} demeure impayée.\n\n"
        f"  • Montant total : {invoice.total_amount} DT\n"
        f"  • Reste dû      : {invoice.remaining_amount} DT\n"
        f"  • Échéance      : {invoice.due_date.strftime('%d/%m/%Y')} "
        f"(dépassée de {overdue_days} jours)\n\n"
        f"Nous vous remercions de bien vouloir procéder au règlement, ou de "
        f"nous contacter si celui-ci a déjà été effectué.\n\n"
        f"Cordialement,\n{company_name}"
        + (f"\n{company.phone}" if company.phone else '')
    )
    return subject, body


def send_company_reminders(company, today=None):
    """Envoie les relances dues pour la société. Retourne (envoyées, échouées)."""
    from apps.core.emailing import send_company_email
    from apps.billing.models import InvoiceReminder
    from apps.billing.services import InvoiceService

    sent, failed = 0, 0
    for item in pending_reminders(company, today=today):
        inv = item['invoice']
        subject, body = _reminder_email(company, inv.contact.name, inv, item['overdue_days'])
        attachments = None
        pdf = InvoiceService.generate_pdf(inv)
        if pdf and pdf[0]:
            attachments = [(pdf[1], pdf[0], 'application/pdf')]
        try:
            send_company_email(company, item['email'], subject, body, attachments=attachments)
            ok = True
            sent += 1
        except Exception as exc:
            # ``EmailNotConfigured`` dérive d'Exception : la citer en plus ne
            # changeait rien. Le message d'erreur, lui, était rangé dans une
            # variable que personne ne lisait : une relance qui n'part pas ne
            # laissait aucune trace, et le client passait pour non relancé.
            ok = False
            failed += 1
            logger.warning(
                "Relance non envoyée à %s (facture %s) : %s",
                item['email'], getattr(item['invoice'], 'invoice_number', '?'),
                str(exc)[:500],
            )
        # On trace même les échecs de config email ? Non : un échec doit pouvoir
        # être retenté au prochain passage — on n'enregistre que les succès.
        if ok:
            InvoiceReminder.objects.get_or_create(
                invoice=inv, level_days=item['level'],
                defaults={'company': company, 'sent_to': item['email'],
                          'success': True, 'error': ''})
    return sent, failed
