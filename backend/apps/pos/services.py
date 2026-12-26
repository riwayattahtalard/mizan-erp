"""
Règles métier de la caisse.

Tout ce qui touche à l'argent passe par ici : les vues n'écrivent jamais un
règlement ni une clôture directement.
"""
from decimal import Decimal

from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from apps.core.money import to_millime
from apps.pos.models import (
    CashMovement, Order, OrderLine, OrderPayment, Register, RegisterSession, Table,
)

ZERO = Decimal('0.000')


class PosError(Exception):
    """Refus métier de la caisse, remonté tel quel au caissier."""


# ---------------------------------------------------------------------------
# Sessions
# ---------------------------------------------------------------------------

@transaction.atomic
def open_session(register, user, opening_float=ZERO):
    """
    Ouvre une session sur une caisse.

    Une seule session ouverte par caisse : deux sessions simultanées feraient
    deux comptages concurrents sur le même tiroir, et l'écart du soir ne
    serait imputable à personne.
    """
    ouverte = RegisterSession.objects.select_for_update().filter(
        register=register, status='open',
    ).first()
    if ouverte:
        raise PosError(f"La caisse {register.name} a déjà une session ouverte.")

    dernier = RegisterSession.objects.select_for_update().filter(
        register=register,
    ).order_by('-number').first()
    return RegisterSession.objects.create(
        company=register.company,
        register=register,
        number=(dernier.number + 1) if dernier else 1,
        opened_by=user,
        opening_float=to_millime(opening_float),
    )


def session_totals(session):
    """
    Récapitulatif d'une session : le Z.

    Les tickets facturés sont comptés dans les ventes — ils ont bien été
    encaissés à la caisse — mais isolés sous ``invoiced`` pour que la
    comptabilisation les retire de son écriture : leur facture les a déjà
    portés au journal des ventes.
    """
    tickets = session.orders.filter(status='paid')
    reglements = OrderPayment.objects.filter(order__in=tickets)

    par_mode = {}
    for mode, _ in OrderPayment.METHODS:
        montant = reglements.filter(method=mode).aggregate(t=Sum('amount'))['t'] or ZERO
        par_mode[mode] = to_millime(montant)

    factures = tickets.filter(invoice__isnull=False)
    mouvements = session.cash_movements.all()
    especes_mouvements = to_millime(sum((m.signed_amount for m in mouvements), ZERO))

    ventes_ttc = to_millime(tickets.aggregate(t=Sum('total_ttc'))['t'] or ZERO)
    ventes_ht = to_millime(tickets.aggregate(t=Sum('total_ht'))['t'] or ZERO)
    taxes = to_millime(tickets.aggregate(t=Sum('total_tax'))['t'] or ZERO)

    especes_attendues = (
        to_millime(session.opening_float) + par_mode.get('cash', ZERO) + especes_mouvements
    )

    return {
        'session_id': session.id,
        'register': session.register.name,
        'number': session.number,
        'status': session.status,
        'opened_at': session.opened_at,
        'closed_at': session.closed_at,
        'opening_float': to_millime(session.opening_float),
        'orders_count': tickets.count(),
        'refunds_count': tickets.filter(is_refund=True).count(),
        'sales_ttc': ventes_ttc,
        'sales_ht': ventes_ht,
        'tax': taxes,
        'discount': to_millime(tickets.aggregate(t=Sum('total_discount'))['t'] or ZERO),
        'by_method': par_mode,
        'cash_movements': especes_mouvements,
        'expected_cash': especes_attendues,
        'counted_cash': session.counted_cash,
        'cash_difference': session.cash_difference,
        'invoiced_ttc': to_millime(factures.aggregate(t=Sum('total_ttc'))['t'] or ZERO),
        'invoiced_count': factures.count(),
        'taxes_by_rate': _taxes_par_taux(tickets),
    }


def _taxes_par_taux(tickets):
    """Ventilation TVA du Z : une ligne par taux, comme sur un ticket légal."""
    lignes = OrderLine.objects.filter(order__in=tickets).values('tax_rate').annotate(
        base=Sum('line_ht'), tax=Sum('tax_amount'),
    ).order_by('tax_rate')
    return [
        {
            'rate': str(l['tax_rate']),
            'base': to_millime(l['base'] or ZERO),
            'tax': to_millime(l['tax'] or ZERO),
        }
        for l in lignes
    ]


@transaction.atomic
def close_session(session, user, counted_cash, note=''):
    """
    Clôture : on compte le tiroir, on fige l'écart, on comptabilise la recette.

    Les tickets encore ouverts bloquent la clôture. Les clore d'office
    reviendrait à décider à la place du caissier si la table 7 a payé.
    """
    if session.status == 'closed':
        raise PosError("Cette session est déjà clôturée.")

    ouverts = session.orders.filter(status='open').count()
    if ouverts:
        raise PosError(
            f"{ouverts} ticket(s) encore en cours. Encaissez-les ou annulez-les "
            "avant de clôturer."
        )

    z = session_totals(session)
    session.counted_cash = to_millime(counted_cash)
    session.expected_cash = z['expected_cash']
    session.cash_difference = session.counted_cash - session.expected_cash
    session.closed_at = timezone.now()
    session.closed_by = user
    session.closing_note = note
    session.status = 'closed'
    session.save(update_fields=[
        'counted_cash', 'expected_cash', 'cash_difference', 'closed_at',
        'closed_by', 'closing_note', 'status', 'updated_at',
    ])

    # Le comptage est enregistré même si la comptabilisation échoue : sans le
    # filet, une société qui n'a pas semé son plan comptable ne pourrait pas
    # fermer sa caisse. Le diagnostic du journal liste ensuite ce qui n'est
    # pas passé, et la synchronisation rattrape.
    from apps.accounting.signals import safe_post
    from apps.pos.posting import post_session

    safe_post(
        lambda s, repost=True: post_session(s, created_by=user, repost=repost),
        session, 'caisse',
    )
    return session


# ---------------------------------------------------------------------------
# Tickets
# ---------------------------------------------------------------------------

def _numero_ticket(session):
    rang = Order.objects.filter(session=session).count() + 1
    return f"S{session.number}-{rang:04d}"


@transaction.atomic
def open_order(session, user, table=None, covers=0, contact=None, client_uid=''):
    """Ouvre un ticket. Le même ``client_uid`` renvoie le ticket déjà créé."""
    if session.status != 'open':
        raise PosError("La session de caisse est clôturée.")

    if client_uid:
        existant = Order.objects.filter(session=session, client_uid=client_uid).first()
        if existant:
            return existant

    if table is not None and table.orders.filter(status='open').exists():
        raise PosError(f"La table {table.name} a déjà un ticket en cours.")

    return Order.objects.create(
        company=session.company,
        session=session,
        number=_numero_ticket(session),
        contact=contact,
        table=table,
        covers=covers or 0,
        client_uid=client_uid,
        created_by=user,
    )


def _prix_ttc(article):
    """
    Prix de vente TTC d'un article.

    ``sale_price`` est enregistré HT ou TTC selon ``tax_inclusive`` : ignorer
    ce drapeau ferait vendre 19 % trop cher ou trop bon marché selon les
    fiches, sans que rien ne le signale.
    """
    prix = Decimal(article.sale_price or 0)
    taux = Decimal(article.tax_rate or 0)
    if taux > 1:                       # fiches saisies en pourcentage (19 au lieu de 0.19)
        taux = taux / Decimal('100')
    if article.tax_inclusive:
        return to_millime(prix), taux
    return to_millime(prix * (Decimal('1') + taux)), taux


@transaction.atomic
def add_line(order, article=None, label='', quantity=1, unit_price_ttc=None,
             discount_percent=0, tax_rate=None, course='', note=''):
    """Ajoute (ou cumule) une ligne sur un ticket ouvert."""
    _exiger_ouvert(order)
    if article is None and not label:
        raise PosError("Une ligne libre doit porter un libellé.")

    taux = Decimal(tax_rate) if tax_rate is not None else None
    if article is not None:
        prix_defaut, taux_article = _prix_ttc(article)
        if unit_price_ttc is None:
            unit_price_ttc = prix_defaut
        if taux is None:
            taux = taux_article
        label = label or article.name

    ligne = OrderLine(
        order=order,
        article=article,
        label=label,
        quantity=Decimal(str(quantity)),
        unit_price_ttc=to_millime(unit_price_ttc or 0),
        discount_percent=Decimal(str(discount_percent or 0)),
        tax_rate=taux or ZERO,
        course=course or '',
        note=note or '',
    )
    ligne.save()
    _sauver_totaux(order)
    return ligne


@transaction.atomic
def remove_line(line):
    order = line.order
    _exiger_ouvert(order)
    line.delete()
    _sauver_totaux(order)
    return order


@transaction.atomic
def pay_order(order, payments, user=None):
    """
    Encaisse un ticket.

    ``payments`` est une liste de ``{'method', 'amount', 'tendered', 'reference'}``.
    La somme doit couvrir le ticket : un ticket réglé à moitié n'est pas un
    ticket payé, c'est une table encore ouverte.
    """
    _exiger_ouvert(order)
    order.recompute()
    if not order.lines.exists():
        raise PosError("Ticket vide.")

    total = to_millime(sum((Decimal(str(p.get('amount') or 0)) for p in payments), ZERO))
    attendu = to_millime(order.total_ttc)
    if total != attendu:
        raise PosError(
            f"Les règlements ({total}) ne couvrent pas le ticket ({attendu})."
        )

    a_credit = any(p.get('method') == 'credit' for p in payments)
    if a_credit and order.contact_id is None:
        raise PosError("Une vente à crédit exige un client identifié.")

    for p in payments:
        OrderPayment.objects.create(
            order=order,
            method=p.get('method') or 'cash',
            amount=to_millime(p.get('amount') or 0),
            tendered=to_millime(p['tendered']) if p.get('tendered') is not None else None,
            reference=p.get('reference') or '',
            created_by=user,
        )

    order.status = 'paid'
    order.paid_at = timezone.now()
    order.save(update_fields=[
        'status', 'paid_at', 'total_ttc', 'total_ht', 'total_tax',
        'total_discount', 'updated_at',
    ])
    _sortir_du_stock(order, user)
    return order


@transaction.atomic
def cancel_order(order, user=None):
    """Annule un ticket non encaissé. Un ticket payé se rembourse, il ne s'annule pas."""
    if order.status == 'paid':
        raise PosError("Ticket déjà encaissé : passez par un remboursement.")
    if order.status == 'cancelled':
        return order
    order.status = 'cancelled'
    order.save(update_fields=['status', 'updated_at'])
    return order


@transaction.atomic
def refund_order(order, session, user=None, line_quantities=None, method='cash'):
    """
    Rembourse tout ou partie d'un ticket payé, par un ticket inverse.

    ``line_quantities`` associe l'identifiant d'une ligne à la quantité rendue ;
    absent, tout le ticket est repris. Les quantités rendues sont négatives —
    le ticket de remboursement sort donc de l'argent du tiroir et se cumule
    naturellement au Z.
    """
    if order.status != 'paid':
        raise PosError("Seul un ticket encaissé peut être remboursé.")
    if order.is_refund:
        raise PosError("Un ticket de remboursement ne se rembourse pas.")
    if session.status != 'open':
        raise PosError("La session de caisse est clôturée.")

    deja = _quantites_deja_rendues(order)
    ticket = Order.objects.create(
        company=order.company,
        session=session,
        number=_numero_ticket(session),
        contact=order.contact,
        is_refund=True,
        refund_of=order,
        created_by=user,
        note=f"Remboursement du ticket {order.number}",
    )

    for ligne in order.lines.all():
        demandee = (
            Decimal(str(line_quantities[str(ligne.id)]))
            if line_quantities and str(ligne.id) in line_quantities
            else Decimal(ligne.quantity)
        )
        restante = Decimal(ligne.quantity) - deja.get(ligne.id, ZERO)
        if demandee <= ZERO:
            continue
        if demandee > restante:
            raise PosError(
                f"« {ligne.label} » : {restante} restant(s) à rembourser sur "
                f"{ligne.quantity} vendu(s)."
            )
        OrderLine(
            order=ticket,
            article=ligne.article,
            label=ligne.label,
            quantity=-demandee,
            unit_price_ttc=ligne.unit_price_ttc,
            discount_percent=ligne.discount_percent,
            tax_rate=ligne.tax_rate,
        ).save()

    if not ticket.lines.exists():
        raise PosError("Rien à rembourser sur ce ticket.")

    _sauver_totaux(ticket)
    OrderPayment.objects.create(
        order=ticket, method=method, amount=ticket.total_ttc, created_by=user,
    )
    ticket.status = 'paid'
    ticket.paid_at = timezone.now()
    ticket.save(update_fields=['status', 'paid_at', 'updated_at'])
    _sortir_du_stock(ticket, user)
    return ticket


def _quantites_deja_rendues(order):
    rendues = {}
    for remboursement in order.refunds.filter(status='paid'):
        for ligne in remboursement.lines.all():
            for origine in order.lines.all():
                if origine.label == ligne.label and origine.article_id == ligne.article_id:
                    rendues[origine.id] = rendues.get(origine.id, ZERO) + abs(Decimal(ligne.quantity))
                    break
    return rendues


@transaction.atomic
def invoice_order(order, contact=None, user=None):
    """
    Émet une vraie facture pour un ticket encaissé.

    Le ticket sort alors du cumul comptable de la session : sa vente est
    portée par la facture, au journal des ventes, avec un numéro légal. Sans
    cette sortie, le chiffre d'affaires du jour serait compté deux fois.
    """
    from apps.billing.models import Invoice, InvoiceItem

    if order.status != 'paid':
        raise PosError("Facturez un ticket une fois encaissé.")
    if order.invoice_id:
        return order.invoice
    if order.session.status == 'closed':
        raise PosError(
            "Session clôturée : sa recette est déjà comptabilisée. Émettez une "
            "facture depuis la facturation."
        )

    client = contact or order.contact or order.session.register.default_contact
    if client is None:
        raise PosError("Indiquez le client à facturer.")

    aujourdhui = timezone.localdate()
    facture = Invoice.objects.create(
        company=order.company,
        contact=client,
        invoice_date=aujourdhui,
        due_date=aujourdhui,
        status='draft',
        # Le client a payé le prix affiché sur le ticket. Ajouter le timbre à
        # la facture ferait réclamer un dinar déjà encaissé — ou creuserait un
        # impayé d'un dinar sur une vente réglée comptant.
        stamp_duty=ZERO,
        notes=f"Ticket de caisse {order.number}",
        assigned_user=user,
    )
    for ligne in order.lines.all():
        InvoiceItem.objects.create(
            invoice=facture,
            article=ligne.article,
            description=ligne.label,
            quantity=ligne.quantity,
            unit_price=to_millime(ligne.line_ht / Decimal(ligne.quantity))
            if ligne.quantity else ZERO,
            tax_rate=ligne.tax_rate,
        )

    # Validation : c'est elle qui attribue le numéro légal et déclenche
    # l'écriture de vente. Une facture laissée en brouillon ne prouve rien.
    facture.refresh_from_db()
    facture.status = 'open'
    facture.save()

    _reporter_reglements(order, facture, user)

    order.invoice = facture
    order.contact = client
    order.save(update_fields=['invoice', 'contact', 'updated_at'])
    return facture


# Correspondance des modes de règlement caisse -> facturation. Le crédit n'a
# pas d'équivalent : c'est justement l'absence de règlement.
_MODES_FACTURE = {
    'cash': 'cash',
    'card': 'credit_card',
    'check': 'check',
    'transfer': 'bank_transfer',
    'voucher': 'other',
}


def _reporter_reglements(order, facture, user=None):
    """
    Recopie les encaissements du ticket sur la facture.

    Sans cela, la facture d'un ticket payé comptant apparaîtrait en impayé, et
    partirait en relance chez un client qui a réglé au comptoir.
    """
    from apps.billing.models import Payment

    for reglement in order.payments.all():
        mode = _MODES_FACTURE.get(reglement.method)
        if mode is None:                   # vente à crédit : la facture reste due
            continue
        Payment.objects.create(
            company=order.company,
            invoice=facture,
            contact=facture.contact,
            amount=to_millime(reglement.amount),
            currency=facture.currency,
            payment_method=mode,
            status='completed',
            payment_date=facture.invoice_date,
            reference=reglement.reference or f"Ticket {order.number}",
            recorded_by=user,
        )


# ---------------------------------------------------------------------------
# Salle
# ---------------------------------------------------------------------------

def floor_state(register):
    """État des tables d'une caisse restaurant, pour le plan de salle."""
    tickets = {
        o.table_id: o
        for o in Order.objects.filter(
            session__register=register, status='open', table__isnull=False,
        ).select_related('table')
    }
    salles = []
    for salle in register.floors.prefetch_related('tables'):
        tables = []
        for table in salle.tables.filter(is_active=True):
            ticket = tickets.get(table.id)
            tables.append({
                'id': table.id,
                'name': table.name,
                'seats': table.seats,
                'occupied': ticket is not None,
                'order_id': ticket.id if ticket else None,
                'order_number': ticket.number if ticket else '',
                'total_ttc': to_millime(ticket.total_ttc) if ticket else ZERO,
                'covers': ticket.covers if ticket else 0,
                'opened_at': ticket.created_at if ticket else None,
            })
        salles.append({'id': salle.id, 'name': salle.name, 'tables': tables})
    return salles


@transaction.atomic
def send_to_kitchen(order, course=''):
    """
    Marque les lignes comme envoyées en cuisine et renvoie ce qui vient de partir.

    Seules les lignes non encore envoyées sont retenues : réappuyer sur
    « Envoyer » ne doit pas faire refaire les plats déjà en cours.
    """
    _exiger_ouvert(order)
    lignes = order.lines.filter(sent_at__isnull=True)
    if course:
        lignes = lignes.filter(course=course)
    a_envoyer = list(lignes)
    if not a_envoyer:
        return []
    maintenant = timezone.now()
    OrderLine.objects.filter(id__in=[l.id for l in a_envoyer]).update(sent_at=maintenant)
    return a_envoyer


@transaction.atomic
def move_table(order, table):
    """Déplace un ticket vers une autre table (le couple change de place)."""
    _exiger_ouvert(order)
    if table.orders.filter(status='open').exclude(pk=order.pk).exists():
        raise PosError(f"La table {table.name} est déjà occupée.")
    order.table = table
    order.save(update_fields=['table', 'updated_at'])
    return order


@transaction.atomic
def split_order(order, line_ids, user=None):
    """
    Détache des lignes vers un nouveau ticket, sur la même table.

    C'est le partage d'addition : chacun règle ce qu'il a pris. Le ticket
    d'origine garde le reste.
    """
    _exiger_ouvert(order)
    lignes = list(order.lines.filter(id__in=line_ids))
    if not lignes:
        raise PosError("Sélectionnez les lignes à détacher.")
    if len(lignes) == order.lines.count():
        raise PosError("Détacher toutes les lignes reviendrait à déplacer le ticket.")

    nouveau = Order.objects.create(
        company=order.company,
        session=order.session,
        number=_numero_ticket(order.session),
        contact=order.contact,
        table=order.table,
        created_by=user,
        note=f"Partagé depuis {order.number}",
    )
    OrderLine.objects.filter(id__in=[l.id for l in lignes]).update(order=nouveau)
    _sauver_totaux(order)
    _sauver_totaux(nouveau)
    return nouveau


# ---------------------------------------------------------------------------
# Espèces hors vente
# ---------------------------------------------------------------------------

@transaction.atomic
def cash_movement(session, kind, amount, reason, user=None):
    if session.status != 'open':
        raise PosError("La session de caisse est clôturée.")
    if to_millime(amount) <= ZERO:
        raise PosError("Le montant doit être positif.")
    if not reason:
        raise PosError("Indiquez le motif du mouvement de caisse.")
    return CashMovement.objects.create(
        session=session, kind=kind, amount=to_millime(amount),
        reason=reason, created_by=user,
    )


# ---------------------------------------------------------------------------
# Internes
# ---------------------------------------------------------------------------

def _exiger_ouvert(order):
    if order.status != 'open':
        raise PosError("Ce ticket n'est plus modifiable.")
    if order.session.status != 'open':
        raise PosError("La session de caisse est clôturée.")


def _sauver_totaux(order):
    order.recompute()
    order.save(update_fields=[
        'total_ttc', 'total_ht', 'total_tax', 'total_discount', 'updated_at',
    ])
    return order


def _sortir_du_stock(order, user=None):
    """
    Sort du stock ce qui a été vendu, si la caisse est rattachée à un dépôt.

    Les services et les articles non stockés sont ignorés : leur créer un
    mouvement produirait un stock négatif permanent sur des lignes qui n'ont
    jamais eu de stock.
    """
    depot = order.session.register.warehouse
    if depot is None:
        return

    from apps.inventory.models import StockMove

    date_vente = timezone.localdate()
    for ligne in order.lines.select_related('article'):
        article = ligne.article
        if article is None or article.article_type != 'stockable_product':
            continue
        quantite = Decimal(ligne.quantity)
        if quantite == ZERO:
            continue
        StockMove.objects.create(
            company=order.company,
            article=article,
            warehouse=depot,
            move_type='out' if quantite > ZERO else 'in',
            quantity=abs(quantite),
            date=date_vente,
            reference=f"Ticket {order.number}",
            created_by=user,
        )
