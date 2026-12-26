"""
Comptabilisation de la caisse : une écriture par session, pas une par ticket.

Un commerce fait deux cents ventes par jour. Les passer une à une au journal
donnerait soixante mille écritures par an pour un seul comptoir — un grand
livre que personne ne relit, et une balance impossible à pointer. La pratique
comptable, ici comme sur un journal de caisse tenu à la main, est de porter
**la recette de la journée**.

Écriture d'une session (journal CA) ::

    Débit  54    Caisse                     = encaissements en espèces
    Débit  532   Banque                     = carte, chèque, virement, bons
    Débit  411   Clients                    = ventes à crédit (par client)
    Crédit 707   Ventes de marchandises     = total HT
    Crédit 4367  TVA collectée              = TVA

Les tickets transformés en facture en sont **exclus** : leur facture les a
déjà portés au journal des ventes, et leur règlement au journal de trésorerie.
Les compter ici les compterait deux fois.
"""
from decimal import Decimal

from django.db import transaction

from apps.accounting import chart_of_accounts as coa
from apps.accounting.models import JournalEntry
from apps.accounting.services import posting
from apps.accounting.services.posting import (
    _assert_balanced, _assert_period_open, _drop_existing, _write_lines, create_entry,
)
from apps.core.money import to_millime

ZERO = Decimal('0.000')

# Modes de règlement qui entrent dans le tiroir, et ceux qui vont en banque.
_TRESORERIE_BANQUE = ('card', 'check', 'transfer', 'voucher')

# Compte d'écart de caisse : un manque est une charge, un excédent un produit.
ACC_CASH_SHORT = '65'
ACC_CASH_OVER = '75'


def _ventilation_recette(tickets, total_ht):
    """
    Ventile la recette du jour sur ses comptes de produits.

    Même règle qu'en facturation : compte de la catégorie de l'article s'il est
    paramétré, sinon 706 pour un service et 707 pour une marchandise. Un
    comptoir qui vend des prestations ne doit pas voir sa recette atterrir en
    ventes de marchandises.

    L'écart d'arrondi de la ventilation revient à la plus grosse part, pour que
    la somme tienne exactement le HT de la session.
    """
    from apps.accounting.services.posting import _sales_account_code

    par_compte = {}
    for ticket in tickets:
        for ligne in ticket.lines.all():
            code = _sales_account_code(ligne)
            par_compte[code] = par_compte.get(code, ZERO) + to_millime(ligne.line_ht)

    rows = [(code, to_millime(montant))
            for code, montant in sorted(par_compte.items()) if montant != ZERO]
    if not rows:
        return [(coa.ACC_SALES_GOODS, total_ht)] if total_ht != ZERO else []

    ecart = to_millime(total_ht - sum(montant for _, montant in rows))
    if ecart != ZERO:
        plus_grosse = max(range(len(rows)), key=lambda i: abs(rows[i][1]))
        code, montant = rows[plus_grosse]
        rows[plus_grosse] = (code, to_millime(montant + ecart))
    return rows


@transaction.atomic
def post_session(session, created_by=None, repost=False):
    """Écrit (ou réécrit) l'écriture de recette d'une session clôturée."""
    # Lu au moment de l'appel : l'interrupteur des imports en masse est un
    # global qui bascule, l'importer par valeur le figerait à l'import.
    if not posting.AUTO_POST_ENABLED:
        return None

    if session.status != 'closed':
        _drop_existing(JournalEntry.objects.filter(source_pos_session=session))
        return None

    existante = JournalEntry.objects.filter(source_pos_session=session).first()
    if existante and not repost:
        return existante
    if existante:
        existante.delete()

    company = session.company
    date_z = (session.closed_at or session.opened_at).date()
    _assert_period_open(company, date_z, f"la caisse {session.register.name}")

    tickets = list(
        session.orders.filter(status='paid', invoice__isnull=True)
        .prefetch_related('payments', 'lines__article__category__income_account')
        .select_related('contact')
    )
    ecart = to_millime(session.cash_difference or 0)
    mouvements = [m for m in session.cash_movements.all() if m.counterpart_account_id]

    ht = to_millime(sum((t.total_ht for t in tickets), ZERO))
    tva = to_millime(sum((t.total_tax for t in tickets), ZERO))
    if ht == ZERO and tva == ZERO and ecart == ZERO and not mouvements:
        return None                      # session sans vente : rien à écrire

    compte_caisse = _code(session.register.cash_account, coa.ACC_CASH)
    compte_banque = _code(session.register.bank_account, coa.ACC_BANK)

    especes = ZERO
    banque = ZERO
    credits = {}                          # contact -> montant porté au 411
    for ticket in tickets:
        for reglement in ticket.payments.all():
            montant = to_millime(reglement.amount)
            if reglement.method == 'cash':
                especes += montant
            elif reglement.method == 'credit':
                credits[ticket.contact] = credits.get(ticket.contact, ZERO) + montant
            elif reglement.method in _TRESORERIE_BANQUE:
                banque += montant
            else:
                banque += montant

    entry = create_entry(
        company, 'CA', date_z,
        reference=f"Z{session.number}",
        label=f"Recette caisse {session.register.name} — session {session.number}",
        source_pos_session=session,
        created_by=created_by,
    )

    lignes = []
    if especes != ZERO:
        lignes.append((compte_caisse, especes, ZERO))
    if banque != ZERO:
        lignes.append((compte_banque, banque, ZERO))
    for code, montant in _ventilation_recette(tickets, ht):
        lignes.append((code, ZERO, montant))
    if tva != ZERO:
        lignes.append((coa.ACC_VAT_COLLECTED, ZERO, tva))

    # Un manque de caisse est une charge, un excédent un produit. Il n'est
    # jamais absorbé dans la recette : le chiffre d'affaires resterait faux et
    # l'écart, qui est le seul signal d'un problème de tiroir, disparaîtrait.
    if ecart < ZERO:
        lignes.append((ACC_CASH_SHORT, -ecart, ZERO))
        lignes.append((compte_caisse, ZERO, -ecart))
    elif ecart > ZERO:
        lignes.append((compte_caisse, ecart, ZERO))
        lignes.append((ACC_CASH_OVER, ZERO, ecart))

    _write_lines(entry, company, lignes, label=entry.label)

    # Ventes à crédit : une ligne 411 par client, sinon la balance âgée et le
    # livre des tiers ne sauraient pas qui doit quoi.
    for contact, montant in credits.items():
        if montant == ZERO:
            continue
        _write_lines(
            entry, company, [(coa.ACC_CLIENTS, montant, ZERO)],
            label=f"{entry.label} — crédit {contact.get_display_name() if contact else ''}",
            partner=contact,
        )

    # Apports et retraits d'espèces dont la contrepartie a été renseignée.
    for mouvement in mouvements:
        montant = to_millime(mouvement.amount)
        compte = mouvement.counterpart_account.code
        if mouvement.kind == 'in':
            paire = [(compte_caisse, montant, ZERO), (compte, ZERO, montant)]
        else:
            paire = [(compte, montant, ZERO), (compte_caisse, ZERO, montant)]
        _write_lines(entry, company, paire, label=f"{entry.label} — {mouvement.reason}")

    _assert_balanced(entry)
    return entry


def _code(compte, defaut):
    return compte.code if compte is not None else defaut
