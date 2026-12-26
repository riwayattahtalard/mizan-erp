# backend/apps/scheduling/planning_copy.py
"""
Copie du planning d'un mois vers les mois suivants (mois prochain, fin
d'année…), pour ne pas ressaisir des passages qui se répètent chaque mois.
Les copies sont des passages « Planifié » ordinaires : on les modifie ensuite
comme les autres (glisser-déposer, fenêtre d'édition).

Deux façons de placer un passage dans le mois cible :
  - ``weekday`` (par défaut) : même jour de semaine au même rang — le 2ᵉ mardi
    reste le 2ᵉ mardi. Garde les tournées des équipes. Un 5ᵉ lundi va au
    dernier lundi du mois cible quand celui-ci n'en a que quatre.
  - ``date`` : même quantième (le 15 reste le 15) ; le 31 devient le dernier
    jour d'un mois plus court.

Ce qui est copié : équipe, client, site, chantier, horaires et notes (sans les
mentions automatiques de pointage ou d'annulation). Ce qui ne l'est pas :
pointages, statut (tout repart « Planifié »), produits utilisés, facture,
évaluations. Les passages annulés du mois source sont ignorés.

Idempotent : un passage identique (équipe, client, site, date, heure) déjà
présent dans le mois cible n'est pas recréé — relancer une copie ne double
rien. Aucune notification push : une copie de plusieurs mois en enverrait des
centaines ; l'équipe voit son planning à jour dans l'application.
"""
import calendar
from datetime import date

from django.db import transaction

from .client_planning import month_label, month_last_day, next_month

MODES = ('weekday', 'date')

# Mentions ajoutées automatiquement aux notes : elles décrivent le passage
# d'origine, pas celui qu'on planifie.
_SYSTEM_NOTE_PREFIXES = ('Validé manuellement par ', 'Auto-annulé :')


def months_between(first, last):
    """Premiers jours des mois de ``first`` à ``last`` inclus."""
    out, cur = [], first
    while cur <= last:
        out.append(cur)
        cur = next_month(cur)
    return out


def target_date(source, target_first, mode='weekday'):
    """Date du passage ``source`` transposé dans le mois ``target_first``."""
    last_day = calendar.monthrange(target_first.year, target_first.month)[1]
    if mode == 'date':
        return target_first.replace(day=min(source.day, last_day))
    rank = (source.day - 1) // 7                     # 0 = 1ʳᵉ occurrence du jour
    offset = (source.weekday() - target_first.weekday()) % 7
    day = 1 + offset + 7 * rank
    while day > last_day:                            # 5ᵉ occurrence absente
        day -= 7
    return target_first.replace(day=day)


def _clean_notes(notes):
    lines = [l for l in (notes or '').splitlines() if not l.startswith(_SYSTEM_NOTE_PREFIXES)]
    return '\n'.join(lines).strip()


def copy_planning(company_id, source_first, target_months, mode='weekday', agent_id=None,
                  user=None, dry_run=False):
    """Copie le planning de ``source_first`` dans chacun des ``target_months``.

    Retourne {'source_count', 'months': [{month, label, created, skipped}],
    'created', 'skipped'}. Avec ``dry_run``, rien n'est écrit (aperçu).
    """
    from .models import Appointment

    source_qs = (Appointment.objects
                 .filter(company_id=company_id, date__gte=source_first,
                         date__lte=month_last_day(source_first))
                 .exclude(status='cancelled')
                 .order_by('date', 'start_time'))
    if agent_id:
        source_qs = source_qs.filter(agent_id=agent_id)
    sources = list(source_qs)

    result = {'source_count': len(sources), 'months': [], 'created': 0, 'skipped': 0}
    with transaction.atomic():
        for first in target_months:
            # Passages déjà présents dans le mois cible : clé de doublon.
            existing = set(
                Appointment.objects
                .filter(company_id=company_id, date__gte=first, date__lte=month_last_day(first))
                .exclude(status='cancelled')
                .values_list('agent_id', 'client_id', 'site_id', 'date', 'start_time'))
            new = []
            for a in sources:
                d = target_date(a.date, first, mode)
                key = (a.agent_id, a.client_id, a.site_id, d, a.start_time)
                if key in existing:
                    continue
                existing.add(key)
                new.append(Appointment(
                    company_id=company_id, agent_id=a.agent_id, client_id=a.client_id,
                    site_id=a.site_id, project_id=a.project_id,
                    date=d, start_time=a.start_time, end_time=a.end_time,
                    status='planned', notes=_clean_notes(a.notes), created_by=user,
                ))
            if new and not dry_run:
                Appointment.objects.bulk_create(new, batch_size=500)
            skipped = len(sources) - len(new)
            result['months'].append({
                'month': f'{first:%Y-%m}', 'label': month_label(first),
                'created': len(new), 'skipped': skipped,
            })
            result['created'] += len(new)
            result['skipped'] += skipped
    return result


def default_until(source_first):
    """« Toute l'année » : décembre de l'année en cours, ou de l'année
    suivante quand on copie déjà depuis décembre."""
    year = source_first.year + (source_first.month == 12)
    return date(year, 12, 1)
