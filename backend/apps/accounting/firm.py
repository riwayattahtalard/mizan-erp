"""
Espace expert-comptable : plusieurs dossiers, un seul écran.

Le cabinet est le prescripteur le mieux placé du marché tunisien : c'est lui
qu'on appelle avant de changer d'outil, et un cabinet qui tient quarante
dossiers dans le même logiciel en amène quarante clients sans effort commercial.
Encore faut-il que travailler sur quarante dossiers y soit plus rapide
qu'ailleurs — d'où cet espace, qui inverse la logique habituelle : au lieu
d'entrer dans une société puis de chercher ce qui manque, on voit d'un coup ce
qui manque dans toutes.

Deux points d'attention.

**Rien n'est company-scoped ici.** C'est la seule surface du produit qui
traverse les sociétés, et donc la seule où une erreur de filtre expose le
dossier d'un autre cabinet. L'appartenance se lit exclusivement dans les rôles
actifs de l'utilisateur.

**Le cabinet demande, il ne fouille pas.** La pièce manquante fait l'objet d'une
demande tracée, à laquelle le client répond. C'est ce qui remplace les allers-
retours par e-mail dont personne ne retrouve le fil en fin d'exercice.
"""
from datetime import date
from decimal import Decimal

from django.db import models

from apps.core.models import TimeStampedModel


class DocumentRequest(TimeStampedModel):
    """Pièce réclamée par le cabinet au client.

    Volontairement rattachée à une société et non à un exercice : une pièce se
    réclame souvent avant qu'on sache à quel exercice elle appartiendra, et
    imposer ce choix à la demande le ferait renseigner au hasard.
    """

    STATUSES = [
        ('pending', 'En attente'),
        ('provided', 'Fournie'),
        ('waived', 'Sans objet'),
    ]

    company = models.ForeignKey(
        'companies.Company', on_delete=models.CASCADE, related_name='document_requests')
    label = models.CharField(max_length=200, verbose_name="Pièce demandée")
    note = models.TextField(blank=True, verbose_name="Précisions")
    period = models.CharField(
        max_length=20, blank=True, verbose_name="Période",
        help_text="Mois ou exercice concerné, tel qu'il se dit — « juillet 2026 »")

    due_date = models.DateField(null=True, blank=True, verbose_name="Attendue pour le")
    status = models.CharField(
        max_length=10, choices=STATUSES, default='pending', db_index=True)

    requested_by = models.ForeignKey(
        'users.User', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='requested_documents')
    # Pièce déposée en réponse. La GED existe déjà : la demande pointe dessus
    # plutôt que de stocker un second fichier.
    document = models.ForeignKey(
        'core.Document', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='fulfilled_requests')
    resolved_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = 'accounting_document_requests'
        verbose_name = 'demande de pièce'
        verbose_name_plural = 'demandes de pièces'
        ordering = ['-created_at', '-id']
        indexes = [models.Index(fields=['company', 'status'])]

    def __str__(self):
        return self.label

    @property
    def is_overdue(self):
        return bool(self.status == 'pending' and self.due_date
                    and self.due_date < date.today())


def dossiers_de(user):
    """Sociétés sur lesquelles cet utilisateur a un rôle actif.

    Unique source de vérité de l'appartenance sur cette surface. Toute autre
    façon de déterminer les dossiers — une liste enregistrée, un identifiant de
    cabinet — finirait par diverger des droits réels.
    """
    from apps.companies.models import Company
    from apps.users.models import UserCompanyRole

    if user.is_superuser:
        return Company.objects.all().order_by('name')

    ids = (UserCompanyRole.objects
           .filter(user=user, is_active=True)
           .values_list('company_id', flat=True))
    return Company.objects.filter(id__in=list(ids)).order_by('name')


def etat_du_dossier(company):
    """Ce qui reste à faire sur un dossier, en un coup d'œil.

    Les indicateurs sont choisis pour répondre à « par quoi je commence ce
    matin » : ce qui bloque une déclaration, ce qui attend une pièce, ce qui
    n'est pas rapproché. Un tableau de bord qui affiche le chiffre d'affaires
    est un tableau pour le dirigeant, pas pour le cabinet.
    """
    from apps.accounting.models import BankStatementLine, JournalEntry
    from apps.billing.models import Invoice
    from apps.purchasing.models import PurchaseInvoice

    pieces_attendues = DocumentRequest.objects.filter(
        company=company, status='pending')

    achats_a_comptabiliser = PurchaseInvoice.objects.filter(
        company=company).exclude(status='draft').filter(
        journal_entries__isnull=True).count() if _a_relation(
            PurchaseInvoice, 'journal_entries') else None

    return {
        'company_id': company.id,
        'company_name': company.name,
        'plan': company.plan,
        # Verrou de période : dit jusqu'où la comptabilité est figée. C'est la
        # première chose qu'un comptable regarde avant de saisir.
        'accounting_lock_date': getattr(company, 'accounting_lock_date', None),
        'pending_documents': pieces_attendues.count(),
        'overdue_documents': sum(1 for d in pieces_attendues if d.is_overdue),
        'unreconciled_lines': BankStatementLine.objects.filter(
            statement__company=company, is_reconciled=False).count()
        if _a_champ(BankStatementLine, 'is_reconciled') else None,
        'draft_entries': JournalEntry.objects.filter(
            company=company, status='draft').count()
        if _a_champ(JournalEntry, 'status') else None,
        'unpaid_invoices': Invoice.objects.filter(
            company=company, document_type='invoice',
            remaining_amount__gt=0).exclude(status__in=('draft', 'cancelled')).count(),
        'unposted_purchases': achats_a_comptabiliser,
    }


def _a_champ(modele, nom):
    return any(f.name == nom for f in modele._meta.get_fields())


def _a_relation(modele, nom):
    return any(f.name == nom for f in modele._meta.get_fields())


# --------------------------------------------------------------------------- #
# Calendrier consolidé
# --------------------------------------------------------------------------- #
def calendrier(societes, horizon_days=45, lookback_days=30, as_of=None):
    """Échéances légales de plusieurs dossiers, empilées et triées par date.

    C'est le cœur du métier du cabinet : ne rien manquer sur quarante dossiers.
    Chaque société connaît déjà son calendrier (``apps.fiscal.deadlines``) ; ce
    qui manquait, c'est la vue qui les additionne et qui remonte le plus urgent
    en premier, quel que soit le dossier.
    """
    from apps.fiscal.deadlines import upcoming_obligations

    lignes = []
    for societe in societes:
        try:
            rapport = upcoming_obligations(
                societe, as_of=as_of, lookback_days=lookback_days,
                horizon_days=horizon_days,
                # Les montants coûtent une série de calculs par dossier. Sur
                # quarante dossiers, l'écran mettrait plusieurs secondes à
                # s'afficher pour une information qu'on lit dans le détail.
                with_amounts=False)
        except Exception:   # noqa: BLE001 — un dossier mal configuré ne doit
            # pas priver le cabinet des trente-neuf autres.
            continue

        for echeance in rapport.get('obligations', []):
            lignes.append({
                'company_id': societe.id,
                'company_name': societe.name,
                'code': echeance.get('code'),
                'label': echeance.get('short_label') or echeance.get('label'),
                'period': echeance.get('period_label') or echeance.get('period_key'),
                'due_date': echeance.get('due_date'),
                'days_left': echeance.get('days_left'),
                'status': echeance.get('status'),
                'filed': bool(echeance.get('filed_at')),
                'overdue': echeance.get('status') == 'overdue',
            })

    # Non déposées d'abord, puis par date : c'est l'ordre dans lequel on
    # travaille, pas l'ordre chronologique pur.
    # Les dates sont sérialisées en ISO : le tri lexicographique y est
    # équivalent au tri chronologique, et évite de les reconvertir.
    lignes.sort(key=lambda l: (l['filed'], l['due_date'] or '9999-12-31'))
    return lignes


# --------------------------------------------------------------------------- #
# Points de contrôle avant clôture
# --------------------------------------------------------------------------- #
def controles_cloture(company, date_from=None, date_to=None):
    """Ce qui empêche de clore, dossier par dossier.

    Un comptable ne cherche pas un tableau de bord : il cherche la liste de ce
    qui bloque. Chaque contrôle renvoie un compte et un libellé qui dit **quoi
    faire**, pas seulement ce qui ne va pas — un diagnostic sans geste
    correspondant se referme aussi vite qu'il s'ouvre.
    """
    from django.db.models import Q, Sum

    from apps.accounting.models import BankStatementLine, JournalEntry
    from apps.accounting.services.bilan_sce import build as bilan_build
    from apps.accounting.services.bilan_sce import fiscal_year_bounds
    from apps.billing.models import Invoice
    from apps.purchasing.models import PurchaseInvoice

    if date_from is None or date_to is None:
        from django.utils import timezone

        debut, fin, _ = fiscal_year_bounds(company, timezone.localdate())
        date_from = date_from or debut
        date_to = date_to or fin

    controles = []

    def ajouter(cle, libelle, compte, geste, gravite='warning'):
        if compte:
            controles.append({
                'key': cle, 'label': libelle, 'count': compte,
                'action': geste, 'severity': gravite,
            })

    # 1. Écritures non comptabilisées : elles n'existent dans aucun état.
    brouillons = JournalEntry.objects.filter(
        company=company, is_posted=False,
        date__gte=date_from, date__lte=date_to).count()
    ajouter('draft_entries', "Écritures en brouillon",
            brouillons, "Les comptabiliser ou les supprimer", 'error')

    # 2. Factures de vente émises sans écriture : le chiffre d'affaires est
    #    incomplet, et c'est le défaut le plus coûteux à découvrir tard.
    ventes_non_comptabilisees = (Invoice.objects
                                 .filter(company=company, document_type='invoice',
                                         invoice_date__gte=date_from,
                                         invoice_date__lte=date_to)
                                 .exclude(status__in=('draft', 'cancelled'))
                                 .filter(journal_entries__isnull=True)
                                 .count())
    ajouter('unposted_sales', "Factures de vente non comptabilisées",
            ventes_non_comptabilisees, "Lancer la comptabilisation", 'error')

    # 3. Idem à l'achat : la TVA déductible manque.
    achats_non_comptabilises = (PurchaseInvoice.objects
                                .filter(company=company,
                                        invoice_date__gte=date_from,
                                        invoice_date__lte=date_to)
                                .exclude(status='draft')
                                .filter(journal_entries__isnull=True)
                                .count())
    ajouter('unposted_purchases', "Factures d'achat non comptabilisées",
            achats_non_comptabilises, "Lancer la comptabilisation", 'error')

    # 4. Rapprochement bancaire inachevé.
    # Le rapprochement se lit dans ``status`` : une ligne non lettrée porte
    # « unmatched ». Il n'y a pas de booléen sur ce modèle — le chercher
    # produisait une erreur qui rendait tout l'écran inutilisable.
    lignes_bancaires = BankStatementLine.objects.filter(
        statement__company=company, status='unmatched',
        date__gte=date_from, date__lte=date_to).count()
    ajouter('unreconciled_bank', "Lignes bancaires non rapprochées",
            lignes_bancaires, "Terminer le rapprochement")

    # 5. Pièces réclamées au client et jamais fournies.
    pieces = DocumentRequest.objects.filter(company=company, status='pending').count()
    ajouter('pending_documents', "Pièces demandées non fournies",
            pieces, "Relancer le client")

    # 6. Bilan déséquilibré : bloquant absolu, la liasse serait rejetée.
    bilan = bilan_build(company, date_to)
    if not bilan.get('is_balanced', True):
        controles.append({
            'key': 'unbalanced_balance_sheet',
            'label': f"Bilan déséquilibré de {bilan.get('ecart')}",
            'count': 1,
            'action': "Chercher l'écriture fautive dans le grand livre",
            'severity': 'error',
        })

    # 7. Comptes de tiers au solde anormal : un client créditeur ou un
    #    fournisseur débiteur signale presque toujours un lettrage manquant.
    anormaux = 0
    for prefixe, sens in (('411', 'credit'), ('401', 'debit')):
        agrege = (JournalEntry.objects
                  .filter(company=company, is_posted=True, date__lte=date_to,
                          lines__account__code__startswith=prefixe)
                  .aggregate(d=Sum('lines__debit'), c=Sum('lines__credit')))
        debit = agrege['d'] or Decimal('0')
        credit = agrege['c'] or Decimal('0')
        if sens == 'credit' and credit > debit:
            anormaux += 1
        if sens == 'debit' and debit > credit:
            anormaux += 1
    ajouter('abnormal_partner_balance', "Comptes de tiers au solde inversé",
            anormaux, "Vérifier le lettrage des clients et fournisseurs")

    erreurs = sum(1 for c in controles if c['severity'] == 'error')
    return {
        'company_id': company.id,
        'company_name': company.name,
        'date_from': date_from.isoformat(),
        'date_to': date_to.isoformat(),
        'checks': controles,
        'blocking': erreurs,
        'total': len(controles),
        # Vrai quand rien ne s'oppose à la clôture. C'est la seule information
        # que le cabinet cherche en ouvrant l'écran.
        'ready_to_close': erreurs == 0,
    }
