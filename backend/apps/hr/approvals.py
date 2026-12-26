"""Congés soumis à validation.

Les demandes de congé ont déjà leur propre décision (``approve`` / ``reject``
sur la fiche). Le circuit ne la remplace pas : il la précède. Tant qu'une
demande est dans un circuit, la décision directe est refusée — sinon un
responsable pourrait approuver sans que le second visa ait été donné.

L'appel à ``leave_service`` reste indispensable : c'est lui qui débite le solde
et écrit les journées de présence. Passer le statut à « approuvé » sans lui
laisserait l'employé en absence injustifiée sur son bulletin.
"""
from apps.approvals import registry


def _last_approver(approval):
    decision = approval.decisions.filter(decision='approved').order_by('-id').first()
    return decision.approver if decision else None


def _last_comment(approval):
    decision = approval.decisions.order_by('-id').first()
    return decision.comment if decision else ''


def _approve(leave, approval):
    from apps.hr import leave as leave_service

    leave_service.approve(
        leave, user=_last_approver(approval), note=_last_comment(approval)[:250])


def _reject(leave, approval):
    from apps.hr import leave as leave_service

    decision = approval.decisions.filter(decision='rejected').order_by('-id').first()
    leave_service.reject(
        leave, user=decision.approver if decision else None,
        note=_last_comment(approval)[:250])


registry.register(
    key='hr.leave_request',
    label='Demande de congé',
    model_label='hr.LeaveRequest',
    # Pas de montant : un congé ne se juge pas au dinar, et les politiques à
    # seuil ne doivent donc jamais l'attraper.
    describe=lambda o: (
        f'{o.employee.first_name} {o.employee.last_name} — '
        f'{o.leave_type.name} du {o.start_date:%d/%m/%Y} au {o.end_date:%d/%m/%Y} '
        f'({o.days_count} j)'
    ),
    on_approved=_approve,
    on_rejected=_reject,
    action_url=lambda o: f'/hr/leaves/{o.pk}',
)
