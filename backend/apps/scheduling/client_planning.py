# backend/apps/scheduling/client_planning.py
"""
Envoi du planning mensuel aux clients par email.

Chaque client reçoit la liste de SES passages du mois (dates et horaires à
jour, passages annulés exclus), dans le corps du mail et en PDF joint.

Réglages dans ``Company.planning_mail_settings`` (JSON) :
  - enabled : envoi automatique, False par défaut (aucun envoi tant que non activé)
  - day     : jour du mois de l'envoi automatique (29 par défaut). Le planning
              envoyé est celui du mois SUIVANT. Un mois plus court que ``day``
              envoie le dernier jour (29 → 28 février).
  - subject / body : modèles modifiables, avec les variables de PLACEHOLDERS.

Anti-doublon de l'envoi automatique : un client qui a déjà reçu (avec succès,
manuellement ou automatiquement) le planning d'un mois ne le reçoit plus
automatiquement — voir ``PlanningMailLog``. La tâche tourne chaque jour : à
partir du jour choisi et jusqu'à la fin du mois, elle rattrape les clients
manqués (worker arrêté, email ajouté après coup, passage planifié plus tard).
"""
import calendar
import logging
from datetime import date

from django.db.models import Max
from django.utils import timezone

logger = logging.getLogger(__name__)

MONTHS_FR = ['janvier', 'février', 'mars', 'avril', 'mai', 'juin', 'juillet',
             'août', 'septembre', 'octobre', 'novembre', 'décembre']
WEEKDAYS_FR = ['Lundi', 'Mardi', 'Mercredi', 'Jeudi', 'Vendredi', 'Samedi', 'Dimanche']

# Variables utilisables dans l'objet et le texte (affichées dans l'interface).
PLACEHOLDERS = {
    '{client}': 'Nom du client',
    '{mois}': 'Mois du planning (ex. Janvier 2027)',
    '{date_maj}': 'Date de dernière mise à jour du planning du client',
    '{planning}': 'Liste des passages (date, horaire, site)',
    '{nb_passages}': 'Nombre de passages du mois',
    '{societe}': 'Nom de votre société',
}

DEFAULT_SUBJECT = "Votre planning d'intervention — {mois}"
DEFAULT_BODY = (
    "Bonjour {client},\n\n"
    "Veuillez trouver ci-dessous votre planning d'intervention pour {mois} "
    "(mis à jour le {date_maj}) :\n\n"
    "{planning}\n\n"
    "Le planning est également joint en PDF. N'hésitez pas à nous contacter "
    "pour toute modification.\n\n"
    "Cordialement,\n{societe}"
)

PLANNING_MAIL_DEFAULTS = {
    'enabled': False,
    'day': 29,
    'subject': DEFAULT_SUBJECT,
    'body': DEFAULT_BODY,
}


def get_planning_mail_settings(company):
    """Réglages complets (défauts + valeurs stockées), nettoyés."""
    stored = getattr(company, 'planning_mail_settings', None)
    stored = stored if isinstance(stored, dict) else {}
    s = dict(PLANNING_MAIL_DEFAULTS)
    s.update({k: v for k, v in stored.items() if k in PLANNING_MAIL_DEFAULTS})
    return clean_planning_mail_settings(s)


def clean_planning_mail_settings(data):
    """Valide une saisie ; les champs vides ou invalides reprennent leur défaut."""
    try:
        day = int(data.get('day'))
    except (TypeError, ValueError):
        day = PLANNING_MAIL_DEFAULTS['day']
    subject = str(data.get('subject') or '').strip()[:255]
    body = str(data.get('body') or '').strip()
    return {
        'enabled': bool(data.get('enabled')),
        'day': min(31, max(1, day)),
        'subject': subject or DEFAULT_SUBJECT,
        'body': body or DEFAULT_BODY,
    }


# ---------------------------------------------------------------------------
# Mois
# ---------------------------------------------------------------------------

def parse_month(value, default=None):
    """'YYYY-MM' → premier jour du mois. ``default`` si invalide."""
    try:
        year, month = (int(x) for x in str(value or '').split('-')[:2])
        return date(year, month, 1)
    except (ValueError, TypeError):
        return default


def month_last_day(first):
    return first.replace(day=calendar.monthrange(first.year, first.month)[1])


def next_month(d):
    return date(d.year + (d.month == 12), d.month % 12 + 1, 1)


def month_label(first):
    return f"{MONTHS_FR[first.month - 1].capitalize()} {first.year}"


def auto_send_day(day, today):
    """Jour effectif de l'envoi automatique dans le mois de ``today``."""
    return min(day, calendar.monthrange(today.year, today.month)[1])


# ---------------------------------------------------------------------------
# Données
# ---------------------------------------------------------------------------

def client_email(contact):
    return (contact.email or contact.contact_person_email or '').strip()


def client_month_plannings(company_id, first, client_ids=None):
    """Passages du mois groupés par client.

    Retourne une liste de dicts {client, appointments, updated_at}, triée par
    nom de client. Seuls les clients ayant au moins un passage non annulé y
    figurent. ``updated_at`` est la dernière modification d'un passage du
    client sur le mois — annulations comprises : retirer un passage change
    aussi le planning.
    """
    from apps.contacts.models import Contact
    from .models import Appointment

    last = month_last_day(first)
    qs = Appointment.objects.filter(company_id=company_id, date__gte=first, date__lte=last)
    if client_ids is not None:
        qs = qs.filter(client_id__in=list(client_ids))

    updated = dict(qs.values('client_id').annotate(m=Max('updated_at')).values_list('client_id', 'm'))
    by_client = {}
    for a in (qs.exclude(status='cancelled')
              .select_related('site', 'agent')
              .order_by('date', 'start_time')):
        by_client.setdefault(a.client_id, []).append(a)

    contacts = Contact.objects.filter(company_id=company_id, id__in=list(by_client))
    out = [{'client': c, 'appointments': by_client[c.id], 'updated_at': updated.get(c.id)}
           for c in contacts]
    return sorted(out, key=lambda x: (x['client'].name or '').lower())


def _time_range(a):
    start = a.start_time.strftime('%H:%M') if a.start_time else ''
    if a.end_time:
        return f"{start} – {a.end_time.strftime('%H:%M')}"
    return start


def _rows(appointments):
    return [{
        'date': a.date,
        'weekday': WEEKDAYS_FR[a.date.weekday()],
        'time': _time_range(a),
        'site': a.site.designation if a.site else 'Siège',
    } for a in appointments]


def _fmt_updated(updated_at):
    if not updated_at:
        return timezone.localdate().strftime('%d/%m/%Y')
    return timezone.localtime(updated_at).strftime('%d/%m/%Y')


def planning_text(appointments):
    """Liste des passages en texte brut, une ligne par passage."""
    return '\n'.join(
        f"  • {r['weekday']} {r['date']:%d/%m/%Y} — {r['time']} — {r['site']}"
        for r in _rows(appointments)
    )


def render_template(template, context):
    """Remplace les variables connues. Une accolade isolée ne casse rien
    (contrairement à ``str.format``, fatal sur un texte saisi par l'utilisateur)."""
    out = template or ''
    for key, value in context.items():
        out = out.replace('{' + key + '}', str(value))
    return out


def client_planning_pdf(company, item, first):
    """PDF du planning d'un client (bytes), ou None si WeasyPrint est absent."""
    from django.template.loader import render_to_string

    from apps.billing.services import company_logo_data_uri
    try:
        from weasyprint import HTML
    except Exception:
        return None
    html = render_to_string('scheduling/client_month_planning.html', {
        'company': company,
        'company_logo': company_logo_data_uri(company),
        'client': item['client'],
        'month_label': month_label(first),
        'updated': _fmt_updated(item['updated_at']),
        'rows': _rows(item['appointments']),
        'generated_at': timezone.now(),
    })
    return HTML(string=html).write_pdf()


# ---------------------------------------------------------------------------
# Envoi
# ---------------------------------------------------------------------------

def send_client_plannings(company, first, client_ids=None, subject=None, body=None,
                          trigger='manual', user=None, exclude_already_sent=False):
    """Envoie à chaque client son planning du mois ``first``.

    Retourne {'sent', 'failed', 'no_email', 'skipped', 'errors'}. Les clients
    sans adresse email sont comptés dans ``no_email`` ; ceux déjà servis
    (``exclude_already_sent``) dans ``skipped``.
    """
    from apps.core.emailing import send_company_email
    from .models import PlanningMailLog

    settings_ = get_planning_mail_settings(company)
    subject_tpl = (subject or '').strip() or settings_['subject']
    body_tpl = (body or '').strip() or settings_['body']
    company_name = company.legal_name or company.name

    already = set()
    if exclude_already_sent:
        already = set(PlanningMailLog.objects.filter(
            company=company, month=first, success=True,
        ).values_list('client_id', flat=True))

    result = {'sent': 0, 'failed': 0, 'no_email': 0, 'skipped': 0, 'errors': []}
    for item in client_month_plannings(company.id, first, client_ids):
        contact = item['client']
        if contact.id in already:
            result['skipped'] += 1
            continue
        email = client_email(contact)
        if not email:
            result['no_email'] += 1
            continue

        appts = item['appointments']
        ctx = {
            'client': contact.name,
            'mois': month_label(first),
            'date_maj': _fmt_updated(item['updated_at']),
            'planning': planning_text(appts),
            'nb_passages': len(appts),
            'societe': company_name,
        }
        mail_subject = render_template(subject_tpl, ctx).replace('\n', ' ')[:255]
        mail_body = render_template(body_tpl, ctx)

        attachments = None
        try:
            pdf = client_planning_pdf(company, item, first)
            if pdf:
                safe = ''.join(ch if ch.isalnum() else '_' for ch in contact.name)[:60]
                attachments = [(f"planning_{safe}_{first:%Y-%m}.pdf", pdf, 'application/pdf')]
        except Exception as exc:  # le mail part quand même, sans PDF
            logger.warning("PDF planning non généré pour %s : %s", contact.id, exc)

        try:
            send_company_email(company, email, mail_subject, mail_body, attachments=attachments)
            ok, error = True, ''
            result['sent'] += 1
        except Exception as exc:
            ok, error = False, str(exc)[:500]
            result['failed'] += 1
            result['errors'].append({'client': contact.name, 'email': email, 'error': error})
            logger.warning("Planning non envoyé à %s (%s) : %s", email, contact.id, error)

        PlanningMailLog.objects.create(
            company=company, client=contact, month=first, sent_to=email,
            trigger=trigger, success=ok, error=error, sent_by=user,
        )
    return result


def send_due_plannings(company, today=None):
    """Envoi automatique pour une société : None si rien n'est dû aujourd'hui."""
    s = get_planning_mail_settings(company)
    if not s['enabled']:
        return None
    today = today or timezone.localdate()
    if today.day < auto_send_day(s['day'], today):
        return None
    return send_client_plannings(
        company, next_month(today), trigger='auto', exclude_already_sent=True,
    )
