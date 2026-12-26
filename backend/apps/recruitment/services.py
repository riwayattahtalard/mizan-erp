"""
Embauche : de la candidature au salarié, sans ressaisie.

C'est le seul endroit du module qui écrit dans les RH, et il le fait une fois.
Une candidature recopiée à la main dans une fiche employé, c'est une faute de
frappe sur un nom, un e-mail perdu, et surtout la perte du lien : deux ans plus
tard, personne ne sait plus par quel canal ce salarié est arrivé.
"""
from datetime import date, timedelta

from django.db import transaction
from django.utils import timezone


class RecruitmentError(Exception):
    """Opération de recrutement irrecevable."""


def _matricule_suivant(company):
    """Matricule libre, dans la série existante.

    On lit le plus grand numéro connu plutôt que de compter les fiches :
    compter reproduit un matricule déjà utilisé dès qu'un salarié a été
    supprimé, et le matricule est unique par société.
    """
    import re

    from apps.hr.models import Employee

    dernier = 0
    for valeur in Employee.objects.filter(
            company=company).values_list('matricule', flat=True):
        trouve = re.search(r'(\d+)', str(valeur or ''))
        if trouve:
            dernier = max(dernier, int(trouve.group(1)))
    return f'E{dernier + 1:03d}'


@transaction.atomic
def hire(application, hire_date=None, user=None, matricule=None,
         base_salary=None, template=None):
    """Transforme une candidature retenue en fiche employé.

    Le parcours d'intégration démarre au même instant : c'est le moment où
    l'information est disponible et où les délais sont encore tenables. Le
    déclencher plus tard revient à le déclencher trop tard.
    """
    from apps.hr.models import Employee

    if application.employee_id:
        raise RecruitmentError('Cette candidature a déjà donné lieu à une embauche.')
    if application.stage == 'rejected':
        raise RecruitmentError('Cette candidature a été écartée.')

    entree = hire_date or date.today()
    poste = application.posting

    employe = Employee.objects.create(
        company=application.company,
        matricule=matricule or _matricule_suivant(application.company),
        first_name=application.first_name,
        last_name=application.last_name,
        email=application.email or '',
        phone=application.phone or '',
        hire_date=entree,
        job_title=(poste.title if poste else ''),
        contract_type=_type_de_contrat(poste),
        base_salary=base_salary or 0,
    )

    application.employee = employe
    application.stage = 'hired'
    application.decided_at = timezone.now()
    application.save(update_fields=['employee', 'stage', 'decided_at', 'updated_at'])

    taches = start_onboarding(employe, template=template, hire_date=entree)

    # Le poste se ferme tout seul quand tous ses postes sont pourvus : le
    # laisser ouvert ferait continuer à recevoir des candidatures pour un poste
    # qui n'existe plus.
    if poste and poste.is_open and poste.hired_count >= poste.positions:
        poste.status = 'closed'
        poste.save(update_fields=['status', 'closed_at', 'updated_at'])

    return employe, taches


def _type_de_contrat(poste):
    """Type de contrat de la fiche employé, déduit du poste.

    La fiche employé n'accepte que des valeurs connues ; un intitulé libre
    saisi sur l'annonce ne doit pas produire une fiche invalide.
    """
    from apps.hr.models import Employee

    connus = {code for code, _ in Employee.CONTRACT_TYPES}
    brut = (poste.contract_type if poste else '') or ''
    return brut.strip().lower() if brut.strip().lower() in connus else 'cdi'


def start_onboarding(employee, template=None, hire_date=None):
    """Crée les tâches d'intégration d'un salarié depuis un parcours type."""
    from apps.recruitment.models import OnboardingTask, OnboardingTemplate

    entree = hire_date or employee.hire_date or date.today()

    if template is None:
        template = (OnboardingTemplate.objects
                    .filter(company=employee.company,
                            job_title__iexact=(employee.job_title or ''))
                    .first()
                    or OnboardingTemplate.objects
                    .filter(company=employee.company, is_default=True).first())
    if template is None:
        return []

    taches = [
        OnboardingTask(
            company=employee.company, employee=employee,
            label=etape.label, owner_role=etape.owner_role,
            due_date=entree + timedelta(days=etape.day_offset))
        for etape in template.steps.all()
    ]
    return OnboardingTask.objects.bulk_create(taches)


def pipeline_stats(company_id, posting_id=None):
    """Où en sont les candidatures, et depuis combien de temps.

    Le délai moyen ne porte que sur les dossiers **tranchés** : y inclure les
    candidatures encore ouvertes ferait croître le délai chaque jour sans que
    rien ne se passe, et le chiffre cesserait d'être lisible.
    """
    from apps.recruitment.models import JobApplication

    qs = JobApplication.objects.filter(company_id=company_id)
    if posting_id:
        qs = qs.filter(posting_id=posting_id)

    par_etape = {}
    for candidature in qs:
        par_etape[candidature.stage] = par_etape.get(candidature.stage, 0) + 1

    tranchees = [c for c in qs if c.decided_at]
    delais = [c.days_open for c in tranchees if c.days_open is not None]

    return {
        'total': qs.count(),
        'by_stage': par_etape,
        'open': sum(1 for c in qs if c.is_open),
        'hired': par_etape.get('hired', 0),
        'pool': par_etape.get('pool', 0),
        'avg_days_to_decide': round(sum(delais) / len(delais), 1) if delais else None,
    }
