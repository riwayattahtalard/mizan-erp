# backend/apps/ai/anomalies.py
"""Ce qui cloche dans les données, détecté en Python et formulé par le modèle.

C'est le pendant du briefing : celui-ci résume ce qui est *prévu* (impayés,
passages, stock), celui-là débusque ce que personne n'a demandé à voir — un
chantier livré jamais facturé, un client qui a dépassé son encours autorisé,
un devis mort d'oubli.

**Aucune règle n'est statistique et aucune n'est confiée au modèle.** Ce sont
des requêtes SQL avec des seuils explicites, écrites ici, testables, et dont
chacune se justifie par une phrase. Un modèle de 4 milliards de paramètres à
qui l'on demanderait de « repérer les anomalies » inventerait des corrélations ;
il sert uniquement à dire en français ce que ces requêtes ont trouvé.

⚠️ **Les seuils ci-dessous sont des décisions de gestion, pas des constantes
techniques.** Ils ont été choisis pour être défendables, pas parce qu'ils sont
justes chez tout le monde : à valider avec l'exploitation avant de vendre la
fonctionnalité.
"""
import logging
from datetime import date, timedelta
from decimal import Decimal

from apps.core.money import format_tnd

logger = logging.getLogger(__name__)

# Un passage terminé depuis plus de N jours et toujours pas facturé : au-delà,
# ce n'est plus « la facture part en fin de mois », c'est un oubli.
JOURS_PASSAGE_NON_FACTURE = 30

# Une facture échue depuis plus de N jours sans la moindre relance envoyée.
JOURS_IMPAYE_SANS_RELANCE = 30

# Nombre de lignes de détail conservées par anomalie.
MAX_DETAIL = 5

URGENT = 'urgent'
ATTENTION = 'attention'


def _anomalie(code, libelle, gravite, detail, ou_trouver, montant=None, nombre=None):
    return {
        'code': code,
        'libelle': libelle,
        'gravite': gravite,
        'nombre': nombre if nombre is not None else len(detail),
        'montant': format_tnd(montant) if montant is not None else None,
        'detail': detail[:MAX_DETAIL],
        'ou_trouver': ou_trouver,
    }


# --------------------------------------------------------------------------- #
# Règles
# --------------------------------------------------------------------------- #
def encours_au_dela_du_plafond(company):
    """Clients dont l'impayé dépasse le plafond de crédit inscrit sur leur fiche.

    Ne concerne que les clients pour lesquels quelqu'un a pris la peine de
    saisir un ``credit_limit`` : sans plafond déclaré, il n'y a pas de règle à
    enfreindre, et supposer un plafond serait inventer la politique commerciale
    de la société.
    """
    from django.db.models import Sum

    from apps.billing.models import Invoice
    from apps.contacts.models import Contact

    plafonds = {
        c.id: (c.name, Decimal(str(c.credit_limit)))
        for c in Contact.objects.filter(company=company, credit_limit__gt=0)
                                .only('id', 'name', 'credit_limit')
    }
    if not plafonds:
        return None

    encours = Invoice.objects.filter(
        company=company, is_archived=False, remaining_amount__gt=0,
        contact_id__in=plafonds,
    ).exclude(status__in=['draft', 'cancelled']).values('contact_id').annotate(
        du=Sum('remaining_amount'))

    detail = []
    for row in encours:
        nom, plafond = plafonds[row['contact_id']]
        if row['du'] > plafond:
            detail.append({
                'client': nom,
                'encours': format_tnd(row['du']),
                'plafond': format_tnd(plafond),
                'depassement': format_tnd(row['du'] - plafond),
            })
    if not detail:
        return None

    detail.sort(key=lambda d: d['client'])
    return _anomalie(
        'encours_au_dela_du_plafond',
        "Client(s) au-delà de leur plafond de crédit",
        URGENT, detail,
        "Facturation → Factures, filtre « Impayées » ; le plafond est sur la fiche client",
    )


def passages_faits_non_factures(company):
    """Interventions terminées, jamais facturées, et vieilles de plus d'un mois.

    Les passages rattachés à un chantier sont écartés : ceux-là se facturent
    via le projet, pas à l'unité — les compter ici produirait une alerte
    permanente et fausse.
    """
    from apps.scheduling.models import Appointment

    limite = date.today() - timedelta(days=JOURS_PASSAGE_NON_FACTURE)
    qs = Appointment.objects.filter(
        company=company, status='done', invoice__isnull=True,
        project__isnull=True, date__lt=limite,
    ).select_related('client').order_by('date')

    total = qs.count()
    if not total:
        return None

    return _anomalie(
        'passages_faits_non_factures',
        f"Passage(s) terminé(s) depuis plus de {JOURS_PASSAGE_NON_FACTURE} jours et jamais facturé(s)",
        URGENT,
        [{'date': a.date.isoformat(),
          'client': a.client.name if a.client else '—',
          'jours': (date.today() - a.date).days} for a in qs[:MAX_DETAIL]],
        "Passages → filtrer sur « Terminé » sans facture",
        nombre=total,
    )


def devis_expires_sans_suite(company):
    """Devis dont la validité est passée et qui n'ont été ni signés ni refusés."""
    from apps.billing.models import SalesOrder

    qs = SalesOrder.objects.filter(
        company=company, validity_date__lt=date.today(),
        status__in=['draft', 'sent'], converted_invoice__isnull=True,
    ).select_related('contact').order_by('validity_date')

    total = qs.count()
    if not total:
        return None

    montant = sum((o.total_amount or Decimal('0') for o in qs), Decimal('0'))
    return _anomalie(
        'devis_expires_sans_suite',
        "Devis expiré(s) sans réponse du client",
        ATTENTION,
        [{'devis': o.order_number,
          'client': o.contact.name if o.contact else '—',
          'expire_le': o.validity_date.isoformat(),
          'montant': format_tnd(o.total_amount)} for o in qs[:MAX_DETAIL]],
        "Facturation → Devis, filtre « Expirés »",
        montant=montant, nombre=total,
    )


def impayes_jamais_relances(company):
    """Factures très en retard pour lesquelles aucune relance n'est partie.

    C'est l'anomalie la plus rentable de la liste : de l'argent dû, exigible,
    que personne n'a réclamé.
    """
    from apps.billing.models import Invoice

    limite = date.today() - timedelta(days=JOURS_IMPAYE_SANS_RELANCE)
    qs = Invoice.objects.filter(
        company=company, document_type='invoice', is_archived=False,
        remaining_amount__gt=0, due_date__lt=limite, reminders__isnull=True,
    ).exclude(status__in=['draft', 'cancelled']).select_related(
        'contact').order_by('due_date')

    total = qs.count()
    if not total:
        return None

    montant = sum((i.remaining_amount or Decimal('0') for i in qs), Decimal('0'))
    return _anomalie(
        'impayes_jamais_relances',
        f"Facture(s) échue(s) depuis plus de {JOURS_IMPAYE_SANS_RELANCE} jours, jamais relancée(s)",
        URGENT,
        [{'facture': i.invoice_number,
          'client': i.contact.name if i.contact else '—',
          'echeance': i.due_date.isoformat() if i.due_date else None,
          'jours_de_retard': (date.today() - i.due_date).days if i.due_date else 0,
          'montant_du': format_tnd(i.remaining_amount)} for i in qs[:MAX_DETAIL]],
        "Facturation → Factures, filtre « Impayées »",
        montant=montant, nombre=total,
    )


def dettes_fournisseurs_echues(company):
    """Factures d'achat dont l'échéance est passée et qui restent dues."""
    from apps.purchasing.models import PurchaseInvoice

    qs = PurchaseInvoice.objects.filter(
        company=company, remaining_amount__gt=0, due_date__lt=date.today(),
    ).exclude(status='cancelled').select_related('supplier').order_by('due_date')

    total = qs.count()
    if not total:
        return None

    montant = sum((f.remaining_amount or Decimal('0') for f in qs), Decimal('0'))
    return _anomalie(
        'dettes_fournisseurs_echues',
        "Facture(s) fournisseur échue(s) et non réglée(s)",
        ATTENTION,
        [{'fournisseur': f.supplier.name if f.supplier else '—',
          'facture': f.invoice_number,
          'echeance': f.due_date.isoformat(),
          'jours_de_retard': (date.today() - f.due_date).days,
          'montant_du': format_tnd(f.remaining_amount)} for f in qs[:MAX_DETAIL]],
        "Achats → Factures fournisseurs",
        montant=montant, nombre=total,
    )


# Chaque règle avec la fonctionnalité qui la finance. Une société qui n'a pas
# les achats n'a pas d'anomalie d'achat — ni dans le résultat, ni dans le
# briefing.
REGLES = [
    ('billing.core', encours_au_dela_du_plafond),
    ('field.billing', passages_faits_non_factures),
    ('billing.core', devis_expires_sans_suite),
    ('billing.reminders', impayes_jamais_relances),
    ('purchasing.core', dettes_fournisseurs_echues),
]

GRAVITE_ORDRE = {URGENT: 0, ATTENTION: 1}


def detecter(company):
    """Toutes les anomalies de la société, les plus graves d'abord.

    Une règle qui échoue n'emporte pas les autres : mieux vaut quatre contrôles
    sur cinq qu'un écran en erreur.
    """
    from apps.companies.features import company_has_feature

    trouvees = []
    for feature, regle in REGLES:
        if not company_has_feature(company.id, feature):
            continue
        try:
            resultat = regle(company)
        except Exception:
            logger.exception("Règle d'anomalie %s en échec (société %s)",
                             regle.__name__, company.id)
            continue
        if resultat:
            trouvees.append(resultat)

    trouvees.sort(key=lambda a: (GRAVITE_ORDRE[a['gravite']], -a['nombre']))
    return {
        'nb_anomalies': len(trouvees),
        'nb_urgentes': sum(1 for a in trouvees if a['gravite'] == URGENT),
        'anomalies': trouvees,
        'controles_effectues': sum(
            1 for feature, _ in REGLES if company_has_feature(company.id, feature)),
        'ou_trouver': "Chaque anomalie indique elle-même où la traiter.",
    }
