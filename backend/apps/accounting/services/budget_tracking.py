# backend/apps/accounting/services/budget_tracking.py
"""
Suivi budgétaire : consommé, engagé, disponible.

La distinction entre **consommé** et **engagé** porte tout l'intérêt du module.
Le consommé est ce que dit la comptabilité — une facture reçue et passée.
L'engagé est ce qui est décidé mais pas encore comptabilisé : un bon de commande
envoyé au fournisseur. Il n'apparaît dans aucun état financier, et c'est
pourtant de l'argent déjà dû.

Une entreprise qui ne suit que le consommé découvre son dépassement un mois
après l'avoir commis. C'est trop tard : la commande est partie.
"""
from decimal import Decimal

from django.db.models import Q, Sum

from apps.accounting.budget import Budget, BudgetLine
from apps.accounting.models import JournalEntryLine
from apps.core.money import to_millime

ZERO = Decimal('0.000')


def _consomme(company, prefixe, date_from, date_to):
    """Montant comptabilisé sur les comptes du poste.

    Le sens dépend de la classe : une charge (6) se consomme au débit, un
    produit (7) se réalise au crédit. Prendre le solde brut donnerait un
    budget de recettes systématiquement négatif.
    """
    agregat = (JournalEntryLine.objects
               .filter(entry__company=company, entry__is_posted=True,
                       entry__date__gte=date_from, entry__date__lte=date_to,
                       account__code__startswith=prefixe)
               .aggregate(d=Sum('debit'), c=Sum('credit')))
    debit = agregat['d'] or ZERO
    credit = agregat['c'] or ZERO
    return to_millime(credit - debit if str(prefixe).startswith('7') else debit - credit)


def _engage(company, prefixe, date_from, date_to):
    """Commandes fournisseur envoyées et pas encore facturées.

    Le poste de rattachement vient du **compte de charge de la catégorie** de
    l'article : c'est là que le plan comptable est paramétré, pas sur l'article
    lui-même. Les lignes sans article, ou dont la catégorie n'a pas de compte,
    ne sont pas devinées — les compter au hasard ferait apparaître un
    engagement sur un poste qui n'en a pas.

    Ne sont retenues que les commandes **envoyées ou reçues et non encore
    facturées** : une commande facturée est déjà comptée dans le consommé, et
    la compter deux fois doublerait le dépassement.
    """
    from apps.purchasing.models import PurchaseOrderItem

    lignes = (PurchaseOrderItem.objects
              .filter(purchase_order__company=company,
                      purchase_order__status__in=('sent', 'received'),
                      purchase_order__order_date__gte=date_from,
                      purchase_order__order_date__lte=date_to,
                      purchase_order__converted_invoice__isnull=True,
                      article__category__expense_account__code__startswith=prefixe))
    return to_millime(lignes.aggregate(t=Sum('line_total'))['t'] or 0)


def track(budget, as_of=None):
    """État d'un budget : par ligne, consommé, engagé, disponible."""
    from django.utils import timezone

    fin = min(as_of or timezone.localdate(), budget.end_date)
    company = budget.company

    lignes = []
    for ligne in budget.lines.all():
        consomme = _consomme(company, ligne.account_prefix, budget.start_date, fin)
        engage = _engage(company, ligne.account_prefix, budget.start_date, fin)
        prevu = to_millime(ligne.amount)
        total = consomme + engage
        disponible = prevu - total
        taux = (total / prevu * 100) if prevu else ZERO

        if disponible < 0:
            etat = 'over'
        elif taux >= ligne.alert_threshold_pct:
            etat = 'warning'
        else:
            etat = 'ok'

        lignes.append({
            'id': ligne.id,
            'account_prefix': ligne.account_prefix,
            'label': ligne.label,
            'planned': str(prevu),
            'consumed': str(consomme),
            'committed': str(engage),
            'total': str(to_millime(total)),
            'available': str(to_millime(disponible)),
            'usage_pct': round(float(taux), 1),
            'threshold_pct': ligne.alert_threshold_pct,
            'status': etat,
            'blocking': ligne.is_blocking,
        })

    prevu_total = sum((Decimal(l['planned']) for l in lignes), ZERO)
    total_total = sum((Decimal(l['total']) for l in lignes), ZERO)

    return {
        'budget_id': budget.id,
        'name': budget.name,
        'fiscal_year': budget.fiscal_year,
        'as_of': fin.isoformat(),
        'lines': sorted(lignes, key=lambda l: -l['usage_pct']),
        'totals': {
            'planned': str(to_millime(prevu_total)),
            'consumed': str(to_millime(sum((Decimal(l['consumed']) for l in lignes), ZERO))),
            'committed': str(to_millime(sum((Decimal(l['committed']) for l in lignes), ZERO))),
            'available': str(to_millime(prevu_total - total_total)),
            'usage_pct': round(float(total_total / prevu_total * 100), 1) if prevu_total else 0.0,
        },
        # Les deux nombres qu'on lit en ouvrant l'écran.
        'over_budget': sum(1 for l in lignes if l['status'] == 'over'),
        'warning': sum(1 for l in lignes if l['status'] == 'warning'),
    }


def check_commitment(company, account_code, amount, on=None):
    """Ce poste supporte-t-il cette dépense ?

    Appelé avant d'engager une commande. Renvoie toujours une réponse, même
    quand aucun budget ne couvre le poste : « pas de budget » est une
    information exploitable, alors qu'une exception obligerait chaque appelant
    à la rattraper.
    """
    from django.utils import timezone

    jour = on or timezone.localdate()
    budgets = Budget.objects.filter(
        company=company, is_active=True,
        start_date__lte=jour, end_date__gte=jour)

    montant = Decimal(str(amount or 0))
    for budget in budgets:
        # Le poste le plus précis qui préfixe le compte : « 625 » l'emporte sur
        # « 6 » si les deux sont budgétés.
        candidates = [l for l in budget.lines.all()
                      if str(account_code).startswith(l.account_prefix)]
        if not candidates:
            continue
        ligne = max(candidates, key=lambda l: len(l.account_prefix))

        etat = track(budget, jour)
        detail = next(l for l in etat['lines'] if l['id'] == ligne.id)
        disponible = Decimal(detail['available'])

        if montant <= disponible:
            return {'budgeted': True, 'allowed': True, 'blocking': False,
                    'line': detail, 'over_by': '0.000'}

        return {
            'budgeted': True,
            # Autorisé sauf si la ligne est explicitement bloquante : voir la
            # docstring du module — un mur produit des contournements.
            'allowed': not ligne.is_blocking,
            'blocking': ligne.is_blocking,
            'line': detail,
            'over_by': str(to_millime(montant - disponible)),
        }

    return {'budgeted': False, 'allowed': True, 'blocking': False,
            'line': None, 'over_by': '0.000'}
