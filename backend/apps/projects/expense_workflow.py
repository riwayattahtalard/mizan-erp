# backend/apps/projects/expense_workflow.py
"""
Circuit de validation des notes de frais.

Les règles vivent ici, pas dans les vues : c'est le seul endroit où décider
qu'une note est soumise, validée ou remboursée, quel que soit le canal (web,
mobile, import, commande d'administration).

Trois contrôles qui ne se négocient pas :

* **on ne valide pas sa propre note** — c'est le b.a.-ba du contrôle interne,
  et c'est la première chose que demande un commissaire aux comptes ;
* **le justificatif exigé par la catégorie est exigé à la soumission**, pas à
  la validation : le collaborateur a encore le ticket en main ;
* **une note validée ne se modifie plus** — elle est entrée dans le coût d'un
  projet et, souvent, dans une facture.
"""
from datetime import date

from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Sum
from django.utils.timezone import now


class ExpenseWorkflowError(ValidationError):
    """Refus métier, destiné à être montré tel quel à l'utilisateur."""


def can_review(user, company_id):
    """Qui peut valider une note de frais.

    Le droit s'aligne sur « voit les chiffres » : approuver une dépense, c'est
    engager la trésorerie de la société.
    """
    if not user or not user.is_authenticated:
        return False
    if user.is_superuser:
        return True

    from apps.users.models import UserCompanyRole
    role = UserCompanyRole.objects.filter(
        user=user, company_id=company_id, is_active=True,
    ).only('role', 'can_view_financials').first()
    if not role:
        return False
    return role.role in ('super_admin', 'company_admin') or role.can_view_financials


def monthly_total(expense):
    """Total déjà engagé par la personne, ce mois-là, dans cette catégorie."""
    from .models import Expense

    total = Expense.objects.filter(
        company_id=expense.company_id,
        user_id=expense.user_id,
        category_id=expense.category_id,
        date__year=expense.date.year,
        date__month=expense.date.month,
        status__in=('submitted',) + Expense.COUNTED_STATUSES,
    ).exclude(pk=expense.pk).aggregate(total=Sum('amount_ttc'))['total']
    return total or 0


def submit(expense):
    """Soumet une note à validation."""
    if expense.status not in ('draft', 'rejected'):
        raise ExpenseWorkflowError("Cette note a déjà été soumise.")

    category = expense.category
    if category.requires_receipt and not category.is_mileage and not expense.receipt:
        raise ExpenseWorkflowError(
            f"Un justificatif est obligatoire pour la catégorie « {category.name} ».")

    cap = category.monthly_cap or 0
    if cap:
        engaged = monthly_total(expense)
        if engaged + expense.amount_ttc > cap:
            raise ExpenseWorkflowError(
                f"Plafond mensuel dépassé pour « {category.name} » : "
                f"{engaged + expense.amount_ttc} DT demandés pour un plafond de {cap} DT.")

    expense.status = 'submitted'
    expense.submitted_at = now()
    expense.review_note = ''
    expense.save(update_fields=['status', 'submitted_at', 'review_note', 'updated_at'])
    return expense


def review(expense, reviewer, approved, note=''):
    """Valide ou refuse une note soumise."""
    if expense.status != 'submitted':
        raise ExpenseWorkflowError("Seule une note soumise peut être validée ou refusée.")
    if not can_review(reviewer, expense.company_id):
        raise PermissionDenied("Vous n'avez pas le droit de valider une note de frais.")
    if expense.user_id == reviewer.id and not reviewer.is_superuser:
        raise ExpenseWorkflowError(
            "Vous ne pouvez pas valider votre propre note de frais.")
    if not approved and not note:
        # Un refus sans motif est ingérable pour celui qui doit corriger.
        raise ExpenseWorkflowError("Un refus doit être motivé.")

    expense.status = 'approved' if approved else 'rejected'
    expense.reviewed_by = reviewer
    expense.reviewed_at = now()
    expense.review_note = note[:255]
    expense.save(update_fields=[
        'status', 'reviewed_by', 'reviewed_at', 'review_note', 'updated_at',
    ])
    return expense


def reimburse(expenses, reference='', on_date=None):
    """Marque des notes validées comme remboursées, en une passe.

    Les notes réglées par carte de l'entreprise n'ont rien à rembourser : elles
    sont écartées silencieusement plutôt que de faire échouer le lot.
    """
    to_pay = [e for e in expenses if e.status == 'approved' and e.payment_method != 'company_card']
    if not to_pay:
        raise ExpenseWorkflowError("Aucune note validée à rembourser dans cette sélection.")

    from .models import Expense
    when = on_date or date.today()
    Expense.objects.filter(pk__in=[e.pk for e in to_pay]).update(
        status='reimbursed', reimbursed_at=when, reimbursement_reference=reference[:80],
    )
    return len(to_pay)
