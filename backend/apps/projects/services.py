# backend/apps/projects/services.py
"""
Rentabilité d'un projet : ce qu'il rapporte, ce qu'il coûte, ce qu'il reste.

Le calcul est volontairement **explicite plutôt que malin** : chaque montant
renvoyé est accompagné de ses composantes, pour qu'un chef de chantier puisse
dire d'où vient un écart sans ouvrir la base. Une marge qu'on ne sait pas
expliquer ne sert à personne.

Trois lectures cohabitent selon ``billing_mode`` :

* **forfait** — le prix est fixé d'avance. Le risque est le dépassement de
  coût ; l'avancement se lit en consommation du budget.
* **régie** — chaque heure facturable se transforme en revenu. Le risque est le
  temps non facturé ; le reste à facturer est un montant réel, pas une prévision.
* **abonnement** — le revenu est périodique et indépendant du temps passé. On
  compare le facturé de la période au coût de la période.
* **interne** — aucun revenu attendu. Seul le coût compte.
"""
from decimal import Decimal

from django.db.models import Count, F, Sum

from apps.core.money import to_millime

ZERO = Decimal('0.000')

# Devis retenus dans le prévisionnel : un brouillon n'engage rien, un devis
# refusé ou expiré non plus.
QUOTE_ACTIVE_STATUSES = ('sent', 'confirmed', 'converted')

# Factures qui comptent : ni brouillon (pas encore émise), ni annulée.
INVOICE_COUNTED_STATUSES = ('open', 'paid', 'partially_paid', 'overdue')


def _pct(part, whole):
    """Pourcentage arrondi, ``None`` quand la question n'a pas de sens."""
    if not whole:
        return None
    return round(float(part) / float(whole) * 100, 1)


def labour_summary(project):
    """Heures et coût de main-d'œuvre, ventilés par facturable / non facturable."""
    # Les alias ne doivent jamais reprendre un nom de champ : ``minutes=Sum('minutes')``
    # ferait résoudre le ``F('minutes')`` suivant vers l'agrégat, pas vers la colonne.
    # Et on somme les minutes×taux avant de diviser, pour ne pas arrondir 60 fois.
    rows = project.time_entries.values('is_billable').annotate(
        total_minutes=Sum('minutes'),
        cost_minutes=Sum(F('minutes') * F('cost_rate')),
    )
    billable_minutes = non_billable_minutes = 0
    cost = ZERO
    for row in rows:
        minutes = row['total_minutes'] or 0
        cost += to_millime(Decimal(str(row['cost_minutes'] or 0)) / 60)
        if row['is_billable']:
            billable_minutes += minutes
        else:
            non_billable_minutes += minutes

    total_minutes = billable_minutes + non_billable_minutes
    return {
        'hours_total': round(total_minutes / 60, 2),
        'hours_billable': round(billable_minutes / 60, 2),
        'hours_non_billable': round(non_billable_minutes / 60, 2),
        'cost': to_millime(cost),
    }


def materials_cost(project):
    """Coût des articles posés lors des passages rattachés au projet.

    Valorisé au coût d'achat de l'article, pas à son prix de vente : on mesure
    ce que le chantier a consommé, pas ce qu'il aurait pu rapporter.
    """
    from apps.scheduling.models import AppointmentProduct

    total = AppointmentProduct.objects.filter(
        appointment__project_id=project.id,
    ).aggregate(
        value=Sum(F('quantity') * F('article__cost')),
    )['value']
    return to_millime(total or 0)


def expenses_summary(project):
    """Notes de frais rattachées au projet.

    Seules les dépenses **validées** entrent dans le coût : une note en attente
    est une demande, pas encore une charge. Celles qui attendent sont renvoyées
    à part (``pending``) pour signaler que la marge affichée est provisoire.
    """
    from .models import Expense

    counted = ZERO
    pending = ZERO
    rebillable = ZERO
    pending_count = 0

    rows = project.expenses.select_related('category', 'company').all()
    for expense in rows:
        if expense.status in Expense.COUNTED_STATUSES:
            counted += expense.cost_amount
            if expense.is_billable and not expense.rebilled_invoice_id:
                rebillable += to_millime(expense.amount_ht)
        elif expense.status == 'submitted':
            pending += expense.cost_amount
            pending_count += 1

    return {
        'cost': to_millime(counted),
        'pending': to_millime(pending),
        'pending_count': pending_count,
        'rebillable': to_millime(rebillable),
    }


def revenue_summary(project):
    """Chiffre d'affaires rattaché : facturé net d'avoirs, et devisé."""
    invoices = project.invoices.filter(
        status__in=INVOICE_COUNTED_STATUSES, is_archived=False,
    ).values('document_type').annotate(total=Sum('subtotal_ht'))

    invoiced = credited = ZERO
    for row in invoices:
        amount = to_millime(row['total'] or 0)
        if row['document_type'] == 'credit_note':
            credited += amount
        else:
            invoiced += amount

    quoted = project.quotes.filter(status__in=QUOTE_ACTIVE_STATUSES).aggregate(
        total=Sum('subtotal_ht'),
    )['total']

    return {
        'invoiced': to_millime(invoiced - credited),
        'invoiced_gross': to_millime(invoiced),
        'credited': to_millime(credited),
        'quoted': to_millime(quoted or 0),
    }


def pending_billing(project, revenue, expenses):
    """Reste à facturer, selon le mode de facturation.

    C'est le chiffre qui déclenche une action : en régie il correspond à du
    temps déjà passé et à des frais avancés jamais envoyés au client, ce qui
    est la fuite la plus fréquente dans les métiers de service.
    """
    if project.billing_mode == 'internal':
        return {'amount': ZERO, 'basis': 'internal', 'hours': 0, 'expenses': ZERO}

    if project.billing_mode == 'time_materials':
        rows = project.time_entries.filter(is_billable=True, invoice__isnull=True).aggregate(
            total_minutes=Sum('minutes'),
            amount_minutes=Sum(F('minutes') * F('billing_rate')),
        )
        time_amount = to_millime(Decimal(str(rows['amount_minutes'] or 0)) / 60)
        return {
            'amount': to_millime(time_amount + expenses['rebillable']),
            'basis': 'unbilled_time',
            'hours': round((rows['total_minutes'] or 0) / 60, 2),
            'expenses': expenses['rebillable'],
        }

    # Forfait et abonnement : ce qui a été vendu et pas encore facturé.
    engaged = project.budget_amount or revenue['quoted']
    remaining = to_millime(engaged) - revenue['invoiced']
    return {
        'amount': remaining if remaining > 0 else ZERO,
        'basis': 'contract_balance',
        'hours': 0,
        # Au forfait, les frais refacturables ne s'ajoutent pas au prix : ils
        # sont censés être compris dedans. On les signale sans les compter.
        'expenses': expenses['rebillable'],
    }


def build_alerts(project, financials):
    """Signaux à remonter à l'utilisateur, du plus grave au plus anodin."""
    alerts = []
    threshold = project.alert_threshold_pct or 0

    budget = project.budget_amount or ZERO
    if budget:
        consumed = _pct(financials['cost']['total'], budget) or 0
        if consumed >= 100:
            alerts.append({
                'level': 'danger', 'code': 'budget_exceeded',
                'message': f"Budget dépassé : {consumed:.0f} % consommés.",
            })
        elif threshold and consumed >= threshold:
            alerts.append({
                'level': 'warning', 'code': 'budget_at_risk',
                'message': f"{consumed:.0f} % du budget consommés.",
            })

    if project.budget_hours:
        spent = _pct(financials['labour']['hours_total'], project.budget_hours) or 0
        if spent >= 100:
            alerts.append({
                'level': 'danger', 'code': 'hours_exceeded',
                'message': f"Heures dépassées : {spent:.0f} % du prévisionnel.",
            })
        elif threshold and spent >= threshold:
            alerts.append({
                'level': 'warning', 'code': 'hours_at_risk',
                'message': f"{spent:.0f} % des heures prévues consommées.",
            })

    if financials['margin_pct'] is not None and financials['margin_pct'] < 0:
        alerts.append({
            'level': 'danger', 'code': 'negative_margin',
            'message': "Marge négative : le projet coûte plus qu'il ne rapporte.",
        })

    pending = financials['pending_billing']
    if pending['basis'] == 'unbilled_time' and pending['amount'] > 0:
        alerts.append({
            'level': 'info', 'code': 'unbilled_time',
            'message': (f"{pending['hours']} h facturables jamais envoyées au client "
                        f"({pending['amount']} DT)."),
        })

    expenses = financials['expenses']
    if expenses['pending_count']:
        alerts.append({
            'level': 'info', 'code': 'expenses_pending',
            'message': (f"{expenses['pending_count']} note(s) de frais en attente de "
                        f"validation ({expenses['pending']} DT) : la marge est provisoire."),
        })
    if project.billing_mode == 'fixed' and expenses['rebillable'] > 0:
        alerts.append({
            'level': 'info', 'code': 'expenses_rebillable',
            'message': (f"{expenses['rebillable']} DT de frais marqués refacturables, "
                        "non facturés : au forfait ils sortent de la marge."),
        })

    if not financials['has_rates'] and financials['labour']['hours_total']:
        alerts.append({
            'level': 'info', 'code': 'missing_rates',
            'message': ("Aucun taux horaire configuré : le coût de main-d'œuvre est "
                        "compté à zéro et la marge est surévaluée."),
        })

    if project.is_overdue:
        alerts.append({
            'level': 'warning', 'code': 'overdue',
            'message': "Échéance dépassée et projet toujours ouvert.",
        })
    return alerts


def project_financials(project):
    """Photographie financière complète d'un projet.

    Structure stable, consommée telle quelle par l'API et le frontend.
    """
    from .rates import has_any_rate

    labour = labour_summary(project)
    materials = materials_cost(project)
    expenses = expenses_summary(project)
    revenue = revenue_summary(project)
    cost_total = to_millime(labour['cost'] + materials + expenses['cost'])

    pending = pending_billing(project, revenue, expenses)
    # Le revenu reconnu inclut ce qui est acquis mais pas encore facturé :
    # sinon un chantier livré et non facturé afficherait une marge désastreuse
    # le temps que la facture parte.
    recognised = to_millime(revenue['invoiced'] + pending['amount'])
    margin = to_millime(recognised - cost_total)

    financials = {
        'billing_mode': project.billing_mode,
        'budget': {
            'amount': to_millime(project.budget_amount or 0),
            'hours': float(project.budget_hours or 0),
            'alert_threshold_pct': project.alert_threshold_pct,
        },
        'revenue': revenue,
        'cost': {
            'labour': labour['cost'],
            'materials': materials,
            'expenses': expenses['cost'],
            'total': cost_total,
        },
        'labour': labour,
        'expenses': expenses,
        'pending_billing': pending,
        'recognised_revenue': recognised,
        'margin': margin,
        'margin_pct': _pct(margin, recognised) if recognised else None,
        'budget_consumed_pct': _pct(cost_total, project.budget_amount),
        'hours_consumed_pct': _pct(labour['hours_total'], project.budget_hours),
        'effective_hourly_cost': (
            to_millime(cost_total / Decimal(str(labour['hours_total'])))
            if labour['hours_total'] else ZERO
        ),
        'has_rates': has_any_rate(project.company_id),
    }
    financials['alerts'] = build_alerts(project, financials)
    return financials


def portfolio_summary(company_id, projects=None):
    """Vue d'ensemble du portefeuille, pour le tableau de bord.

    Volontairement calculée projet par projet plutôt qu'en une requête
    agrégée : le nombre de projets ouverts d'une PME se compte en dizaines, et
    la lisibilité vaut mieux ici qu'une optimisation prématurée.
    """
    from .models import Project

    if projects is None:
        projects = Project.objects.filter(
            company_id=company_id, status__in=('active', 'on_hold'),
        ).select_related('client')

    rows, totals = [], {
        'revenue': ZERO, 'cost': ZERO, 'margin': ZERO,
        'hours': 0.0, 'unbilled': ZERO,
    }
    for project in projects:
        financials = project_financials(project)
        totals['revenue'] += financials['recognised_revenue']
        totals['cost'] += financials['cost']['total']
        totals['margin'] += financials['margin']
        totals['hours'] += financials['labour']['hours_total']
        if financials['pending_billing']['basis'] == 'unbilled_time':
            totals['unbilled'] += financials['pending_billing']['amount']
        rows.append({
            'id': project.id,
            'code': project.code,
            'name': project.name,
            'client': project.client.name if project.client else None,
            'status': project.status,
            'billing_mode': project.billing_mode,
            'margin': financials['margin'],
            'margin_pct': financials['margin_pct'],
            'hours': financials['labour']['hours_total'],
            'alerts': [a for a in financials['alerts'] if a['level'] == 'danger'],
        })

    rows.sort(key=lambda r: (r['margin_pct'] is None, r['margin_pct']))
    return {
        'projects': rows,
        'totals': {
            'revenue': to_millime(totals['revenue']),
            'cost': to_millime(totals['cost']),
            'margin': to_millime(totals['margin']),
            'margin_pct': _pct(totals['margin'], totals['revenue']),
            'hours': round(totals['hours'], 2),
            'unbilled_time': to_millime(totals['unbilled']),
        },
    }


# --------------------------------------------------------------------------- #
# Rentabilité par client
# --------------------------------------------------------------------------- #
# La rentabilité par projet répond à « ce chantier a-t-il été rentable ». Elle
# ne répond pas à « ce client me rapporte-t-il quelque chose », qui est la
# question d'une activité récurrente : un cabinet comptable, une société de
# maintenance sous contrat, une agence au forfait mensuel. Là, l'unité n'est pas
# le projet mais la relation, et elle dure.
#
# La différence n'est pas cosmétique : un client peut n'avoir aucun projet et
# consommer beaucoup de temps, ou avoir dix projets dont un seul perd de
# l'argent. Additionner les projets ne le dit pas.

def client_profitability(company_id, date_from=None, date_to=None,
                         contact_ids=None, include_untracked=True):
    """Honoraires facturés contre coût du temps passé, client par client.

    Le temps remonte au client par le projet auquel il est rattaché. Le temps
    saisi sur un projet sans client — ou hors projet — est regroupé à part
    plutôt que réparti : une clé de répartition inventée donnerait un chiffre
    faux à chaque ligne, alors qu'une ligne « non affecté » se corrige.
    """
    from django.db.models import Q

    from apps.billing.models import Invoice
    from apps.contacts.models import Contact
    from apps.projects.models import Project, TimeEntry

    par_client = {}

    def entree(contact_id, nom):
        if contact_id not in par_client:
            par_client[contact_id] = {
                'contact_id': contact_id,
                'contact_name': nom,
                'invoiced': ZERO,
                'labour_cost': ZERO,
                'billable_value': ZERO,
                'hours_total': 0.0,
                'hours_billable': 0.0,
                'projects': 0,
            }
        return par_client[contact_id]

    # --- Honoraires facturés ---
    factures = (Invoice.objects
                .filter(company_id=company_id, document_type__in=('invoice', 'credit_note'),
                        is_archived=False, status__in=INVOICE_COUNTED_STATUSES)
                .select_related('contact'))
    if date_from:
        factures = factures.filter(invoice_date__gte=date_from)
    if date_to:
        factures = factures.filter(invoice_date__lte=date_to)
    if contact_ids:
        factures = factures.filter(contact_id__in=contact_ids)

    for facture in factures.values('contact_id', 'contact__name',
                                   'document_type', 'subtotal_ht'):
        if not facture['contact_id']:
            continue
        ligne = entree(facture['contact_id'], facture['contact__name'] or '—')
        montant = to_millime(facture['subtotal_ht'] or 0)
        # Un avoir vient en déduction : le compter positivement gonflerait le
        # chiffre d'affaires du client le jour où on le rembourse.
        ligne['invoiced'] += -montant if facture['document_type'] == 'credit_note' else montant

    # --- Temps passé ---
    temps = (TimeEntry.objects
             .filter(company_id=company_id)
             .select_related('project'))
    if date_from:
        temps = temps.filter(date__gte=date_from)
    if date_to:
        temps = temps.filter(date__lte=date_to)

    non_affecte = {
        'contact_id': None, 'contact_name': 'Temps non affecté à un client',
        'invoiced': ZERO, 'labour_cost': ZERO, 'billable_value': ZERO,
        'hours_total': 0.0, 'hours_billable': 0.0, 'projects': 0,
    }

    agregat = (temps
               .values('project__client_id', 'project__client__name', 'is_billable')
               .annotate(minutes_total=Sum('minutes'),
                         cost_minutes=Sum(F('minutes') * F('cost_rate')),
                         price_minutes=Sum(F('minutes') * F('billing_rate'))))

    for row in agregat:
        contact_id = row['project__client_id']
        if contact_id and contact_ids and contact_id not in contact_ids:
            continue
        ligne = (entree(contact_id, row['project__client__name'] or '—')
                 if contact_id else non_affecte)

        minutes = row['minutes_total'] or 0
        # On somme minutes × taux avant de diviser, pour ne pas arrondir à
        # chaque ligne — la même précaution que dans ``labour_summary``.
        ligne['labour_cost'] += to_millime(Decimal(str(row['cost_minutes'] or 0)) / 60)
        ligne['hours_total'] += minutes / 60
        if row['is_billable']:
            ligne['hours_billable'] += minutes / 60
            ligne['billable_value'] += to_millime(
                Decimal(str(row['price_minutes'] or 0)) / 60)

    # --- Nombre de projets, pour situer la relation ---
    projets = Project.objects.filter(company_id=company_id, client__isnull=False)
    if contact_ids:
        projets = projets.filter(client_id__in=contact_ids)
    for row in projets.values('client_id').annotate(n=Count('id')):
        if row['client_id'] in par_client:
            par_client[row['client_id']]['projects'] = row['n']

    lignes = []
    for ligne in par_client.values():
        marge = ligne['invoiced'] - ligne['labour_cost']
        heures = ligne['hours_total']
        lignes.append({
            **ligne,
            'invoiced': to_millime(ligne['invoiced']),
            'labour_cost': to_millime(ligne['labour_cost']),
            'billable_value': to_millime(ligne['billable_value']),
            'hours_total': round(heures, 2),
            'hours_billable': round(ligne['hours_billable'], 2),
            'margin': to_millime(marge),
            'margin_pct': _pct(marge, ligne['invoiced']),
            # Taux horaire réellement obtenu : ce que le client a payé divisé
            # par le temps qu'il a coûté. C'est le seul chiffre qui permette de
            # comparer deux dossiers de tailles différentes, et celui qu'un
            # associé regarde avant de renégocier un forfait.
            'effective_hourly_rate': (to_millime(ligne['invoiced'] / Decimal(str(heures)))
                                      if heures else None),
        })

    lignes.sort(key=lambda l: l['margin'])

    if include_untracked and non_affecte['hours_total']:
        lignes.append({
            **non_affecte,
            'invoiced': to_millime(ZERO),
            'labour_cost': to_millime(non_affecte['labour_cost']),
            'billable_value': to_millime(non_affecte['billable_value']),
            'hours_total': round(non_affecte['hours_total'], 2),
            'hours_billable': round(non_affecte['hours_billable'], 2),
            'margin': to_millime(-non_affecte['labour_cost']),
            'margin_pct': None,
            'effective_hourly_rate': None,
        })

    total_facture = sum((l['invoiced'] for l in lignes), ZERO)
    total_cout = sum((l['labour_cost'] for l in lignes), ZERO)
    total_heures = sum(l['hours_total'] for l in lignes)

    return {
        'date_from': date_from.isoformat() if date_from else None,
        'date_to': date_to.isoformat() if date_to else None,
        'rows': lignes,
        'totals': {
            'invoiced': to_millime(total_facture),
            'labour_cost': to_millime(total_cout),
            'margin': to_millime(total_facture - total_cout),
            'margin_pct': _pct(total_facture - total_cout, total_facture),
            'hours_total': round(total_heures, 2),
            'effective_hourly_rate': (to_millime(total_facture / Decimal(str(total_heures)))
                                      if total_heures else None),
        },
        # Nombre de clients dont la marge est négative : c'est la seule chose
        # qu'on lit vraiment en ouvrant l'écran.
        'losing_clients': sum(1 for l in lignes
                              if l['contact_id'] and l['margin'] < 0),
    }
