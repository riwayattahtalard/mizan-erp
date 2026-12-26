"""
Cohérence entre le temps payé et le temps imputé.

L'application mesure trois choses différentes, et c'est voulu :

  - **le temps payé** — ``hr.AttendancePunch`` / ``hr.AttendanceDay`` : le
    pointage GPS de l'employé, ce sur quoi repose son bulletin de paie ;
  - **le temps affecté** — ``projects.TimeEntry`` : les heures imputées à un
    chantier, ce sur quoi repose la rentabilité et la facturation au temps ;
  - **la présence client** — ``scheduling.Appointment`` : les scans d'entrée et
    de sortie chez le client, ce sur quoi repose la facturation au passage.

Séparer ces trois notions est la bonne conception : elles ne mesurent pas la
même chose et ne se déduisent pas l'une de l'autre. Mais rien ne les
confrontait, et c'est là que le risque se loge — pas dans le doublon de code,
dans le **doublon de chiffre** : la même heure payée une fois et refacturée
deux fois, sans qu'aucun écran ne le montre.

Ce module ne corrige rien et ne bloque rien. Il rapproche les deux séries et
signale les journées où elles ne peuvent pas être vraies en même temps, pour
qu'un humain tranche. Une imputation supérieure au temps pointé n'est pas
forcément une fraude — un oubli de pointage la produit tout autant — mais elle
mérite d'être vue avant que la facture ne parte.
"""
from datetime import timedelta

from django.db.models import Sum

# En deçà, l'écart relève de l'arrondi et du quart d'heure de bonne foi :
# le signaler noierait les vrais écarts sous le bruit.
TOLERANCE_MINUTES = 30


def ecarts_de_temps(company_id, date_debut, date_fin, employee_id=None):
    """
    Journées où le temps imputé dépasse le temps pointé.

    Retourne une liste de dictionnaires triés du plus gros écart au plus petit.
    Les journées sans pointage du tout sont incluses : imputer huit heures un
    jour où personne n'a pointé est précisément le cas qu'on veut voir.
    """
    from apps.hr.models import AttendanceDay, Employee
    from apps.projects.models import TimeEntry

    # Le pont entre les deux mondes : un TimeEntry porte un utilisateur, un
    # AttendanceDay porte un employé. Sans fiche employé rattachée au compte,
    # la comparaison n'a pas de sens et la journée est ignorée.
    employes = {
        e.user_id: e for e in Employee.objects.filter(
            company_id=company_id, user__isnull=False,
        ).select_related('user')
        if employee_id is None or e.id == employee_id
    }
    if not employes:
        return []

    impute = (TimeEntry.objects
              .filter(company_id=company_id,
                      date__gte=date_debut, date__lte=date_fin,
                      user_id__in=employes.keys())
              .values('user_id', 'date')
              .annotate(minutes=Sum('minutes')))

    pointe = {
        (jour.employee_id, jour.date): jour.worked_minutes or 0
        for jour in AttendanceDay.objects.filter(
            company_id=company_id, date__gte=date_debut, date__lte=date_fin,
        )
    }

    ecarts = []
    for ligne in impute:
        employe = employes[ligne['user_id']]
        minutes_imputees = ligne['minutes'] or 0
        minutes_pointees = pointe.get((employe.id, ligne['date']), 0)
        depassement = minutes_imputees - minutes_pointees

        if depassement <= TOLERANCE_MINUTES:
            continue

        ecarts.append({
            'employee_id': employe.id,
            'employee_name': employe.user.get_full_name() or employe.user.username,
            'date': ligne['date'],
            'imputed_minutes': minutes_imputees,
            'clocked_minutes': minutes_pointees,
            'gap_minutes': depassement,
            'never_clocked_in': minutes_pointees == 0,
        })

    ecarts.sort(key=lambda e: e['gap_minutes'], reverse=True)
    return ecarts


def resume_ecarts(company_id, date_debut, date_fin, employee_id=None):
    """Version condensée, destinée au tableau de bord et aux briefings."""
    ecarts = ecarts_de_temps(company_id, date_debut, date_fin, employee_id)
    return {
        'count': len(ecarts),
        'total_gap_minutes': sum(e['gap_minutes'] for e in ecarts),
        'days_never_clocked': sum(1 for e in ecarts if e['never_clocked_in']),
        'worst': ecarts[0] if ecarts else None,
        'items': ecarts[:50],
    }


def fenetre_par_defaut(aujourdhui):
    """Le mois glissant : l'horizon sur lequel une correction reste possible."""
    return aujourdhui - timedelta(days=30), aujourdhui
