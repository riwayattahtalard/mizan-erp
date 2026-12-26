# backend/apps/accounting/services/export.py
"""
Export accounting reports to Excel (.xlsx) and PDF.

Each report's computed dict is normalised into one or more simple tables
(title + column headers + rows), then rendered to xlsx (openpyxl) or pdf
(WeasyPrint). Money cells are right-aligned and formatted with 3 decimals.
"""
import re
from io import BytesIO
from decimal import Decimal

try:
    import openpyxl
    from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
    from openpyxl.utils import get_column_letter
except Exception:  # pragma: no cover - openpyxl absent (ex: image celery)
    openpyxl = None

try:
    from weasyprint import HTML
except Exception:  # pragma: no cover
    HTML = None


# --------------------------------------------------------------------------- #
# Normalisation: report dict -> (report_title, [Table])
# A Table is a dict: {title, columns: [str], rows: [[cell]], money_cols: set[int]}
# --------------------------------------------------------------------------- #
def _money(v):
    return float(v) if isinstance(v, (int, float, Decimal)) else (float(v) if v not in (None, '') else 0.0)


def _date(v):
    """Date au format français JJ/MM/AAAA — objet date/datetime ou texte ISO
    (les rapports arrivent souvent sérialisés en « 2025-12-30 »)."""
    if hasattr(v, 'strftime'):
        return v.strftime('%d/%m/%Y')
    if isinstance(v, str) and re.match(r'^\d{4}-\d{2}-\d{2}', v):
        return f"{v[8:10]}/{v[5:7]}/{v[:4]}"
    return v or ''


def _table(title, columns, rows, money_cols, summary=None):
    """Une table exportable.

    ``summary`` est une table de même forme, sans détail : le PDF s'y replie
    quand le détail dépasse ce qu'un document imprimé peut porter (voir
    ``MAX_PDF_ROWS``). Les rapports qui savent se résumer la fournissent ;
    les autres sont tronqués avec un avertissement.
    """
    return {'title': title, 'columns': columns, 'rows': rows,
            'money_cols': set(money_cols), 'summary': summary}


# Un PDF est un document qu'on lit, pas un entrepôt de données. Le grand livre
# sur un exercice complet dépasse les 80 000 lignes : WeasyPrint met plus de
# deux minutes à le paginer sur un Raspberry Pi — au-delà du délai du client,
# qui abandonne et affiche « export impossible ». Et personne ne lit deux mille
# pages de tableau. Le détail intégral reste dans l'export Excel, qui est fait
# pour ça ; le PDF donne la synthèse.
MAX_PDF_ROWS = 1200
# Plafond quand le détail ligne à ligne est demandé explicitement : l'utilisateur
# sait ce qu'il fait, on ne se replie plus sur la synthèse — mais un PDF reste un
# document, pas un entrepôt. Au-delà, on tronque en le disant.
MAX_PDF_ROWS_FORCED = 5000
MAX_XLSX_ROWS = 100000


def _nb(n):
    """12345 -> « 12 345 » (espace fine insécable, comme le reste des montants)."""
    return f"{n:,}".replace(',', '\u00a0')


def _capped(rows, limit, ncols):
    if len(rows) <= limit:
        return rows, 0
    extra = len(rows) - limit
    note = [''] * ncols
    note[0] = f"\u2026 {_nb(extra)} lignes supplémentaires (filtrez par compte/période ou utilisez Excel)"
    return rows[:limit] + [note], extra


def _grouped_summary(rows, key, money_cols, ncols):
    """Agrège ``rows`` par ``key(row)`` : nombre de lignes + somme des montants.

    Sert à construire la synthèse PDF d'un rapport de détail (grand livre par
    compte, journal des ventes par mois…) sans que chaque rapport réécrive la
    même boucle d'agrégation. ``key`` renvoie un tuple, qui sert aussi de
    libellé des premières colonnes de la synthèse.
    """
    from collections import OrderedDict
    groupes = OrderedDict()
    for r in rows:
        agg = groupes.setdefault(key(r), {'count': 0, 'sums': [0.0] * ncols})
        agg['count'] += 1
        for c in money_cols:
            if c < len(r) and isinstance(r[c], (int, float, Decimal)):
                agg['sums'][c] += float(r[c])
    return groupes


def _bilan_tables(data, company):
    """
    Bilan SCE : une table par côté (rubriques normalisées NC 01, colonnes
    Brut / Amortissements / Net / Net N-1), suivie du détail des comptes.
    """
    fy = data.get('fiscal_year') or {}
    prev_label = f"Net {_date(data.get('previous_as_of'))}" if data.get('previous_as_of') else 'Net N-1'
    detail = []

    def side_rows(side_key, with_amort):
        rows = []
        for section in (data.get(side_key) or {}).get('sections', []):
            rows.append([section['label'].upper()] + [''] * (4 if with_amort else 2))
            for rub in section['rubriques']:
                if with_amort:
                    rows.append([f"  {rub['label']}", _money(rub.get('brut')),
                                 _money(rub.get('amortissements')), _money(rub['net']),
                                 _money(rub['net_prev'])])
                else:
                    rows.append([f"  {rub['label']}", _money(rub['net']), _money(rub['net_prev'])])
                for acc in rub.get('accounts', []):
                    detail.append([section['label'], rub['label'], acc['code'], acc['name'],
                                   _money(acc['brut']), _money(acc['amortissements']), _money(acc['net'])])
            total = [f"Total {section['label'].lower()}"]
            if with_amort:
                total += [_money(section.get('total_brut')), _money(section.get('total_amortissements'))]
            total += [_money(section['total_net']), _money(section['total_net_prev'])]
            rows.append(total)
        return rows

    actif = side_rows('actif', True)
    actif.append(['TOTAL DES ACTIFS', _money(data['actif'].get('total_brut')),
                  _money(data['actif'].get('total_amortissements')),
                  _money(data.get('total_actif')), _money(data.get('total_actif_prev'))])
    passif = side_rows('passif', False)
    passif.append(['TOTAL DES CAPITAUX PROPRES ET PASSIFS',
                   _money(data.get('total_passif')), _money(data.get('total_passif_prev'))])

    title = f"Bilan au {_date(data.get('as_of'))} — {company}"
    if fy.get('label'):
        title += f" (exercice {fy['label']})"
    tables = [
        _table("ACTIFS", ['Rubrique', 'Brut', 'Amort. & prov.', 'Net', prev_label], actif, {1, 2, 3, 4}),
        _table("CAPITAUX PROPRES ET PASSIFS", ['Rubrique', 'Net', prev_label], passif, {1, 2}),
        _table("Détail des comptes",
               ['Section', 'Rubrique', 'Compte', 'Intitulé', 'Brut', 'Amort. & prov.', 'Net'],
               detail, {4, 5, 6}),
    ]
    if not data.get('is_balanced'):
        tables.append(_table("Contrôle", ['Libellé', 'Montant'],
                             [['Écart actif - passif', _money(data.get('ecart'))]], {1}))
    return title, tables


def build_tables(key, data):
    company = data.get('company', '')

    if key == 'vat':
        p = data.get('period', {})
        title = f"Déclaration TVA {p.get('month')}/{p.get('year')} — {company}"
        t1 = _table("Base imposable par taux", ['Taux', 'Base', 'TVA'],
                    [[r['rate_label'], _money(r['base']), _money(r['vat'])] for r in data.get('taxable_base_by_rate', [])],
                    {1, 2})
        t2 = _table("Récapitulatif", ['Libellé', 'Montant'], [
            ['Total HT', _money(data.get('total_ht'))],
            ['TVA collectée', _money(data.get('vat_collected'))],
            ['TVA déductible', _money(data.get('vat_deductible'))],
            ['TVA à payer', _money(data.get('vat_due'))],
            ['FODEC', _money(data.get('fodec_collected'))],
            ['Droit de timbre', _money(data.get('stamp_duty'))],
            ['Total TTC', _money(data.get('total_ttc'))],
        ], {1})
        return title, [t1, t2]

    if key == 'sales':
        rows = [[_date(r['date']), r['invoice_number'], r['client'], _money(r['ht']),
                 _money(r['vat']), _money(r['stamp']), _money(r['ttc'])] for r in data.get('rows', [])]
        tot = data.get('totals', {})
        rows.append(['', '', 'TOTAUX', _money(tot.get('ht')), _money(tot.get('vat')),
                     _money(tot.get('stamp')), _money(tot.get('ttc'))])
        cols = ['Date', 'N° facture', 'Client', 'HT', 'TVA', 'Timbre', 'TTC']
        # Synthèse imprimable : un journal des ventes sur un exercice compte des
        # milliers de factures ; par mois, il tient sur une page et se contrôle.
        par_mois = _grouped_summary(
            rows[:-1], key=lambda r: (str(r[0])[:7] or '—',), money_cols=[3, 4, 5, 6], ncols=7)
        s_rows = [[cle[0], agg['count'], agg['sums'][3], agg['sums'][4],
                   agg['sums'][5], agg['sums'][6]]
                  for cle, agg in sorted(par_mois.items())]
        s_rows.append(['TOTAUX', sum(r[1] for r in s_rows), _money(tot.get('ht')),
                       _money(tot.get('vat')), _money(tot.get('stamp')), _money(tot.get('ttc'))])
        synthese = _table("Journal des ventes — synthèse mensuelle",
                          ['Mois', 'Nb factures', 'HT', 'TVA', 'Timbre', 'TTC'], s_rows, {2, 3, 4, 5})
        return f"Journal des ventes — {company}", [_table(
            "Journal des ventes", cols, rows, {3, 4, 5, 6}, summary=synthese)]

    if key == 'balance':
        rows = [[r['code'], r['name'], _money(r['debit']), _money(r['credit']),
                 _money(r['balance_debit']), _money(r['balance_credit'])] for r in data.get('rows', [])]
        tot = data.get('totals', {})
        rows.append(['', 'TOTAUX', _money(tot.get('debit')), _money(tot.get('credit')), '', ''])
        return f"Balance générale — {company}", [_table(
            "Balance générale", ['Compte', 'Intitulé', 'Débit', 'Crédit', 'Solde débit', 'Solde crédit'], rows, {2, 3, 4, 5})]

    if key == 'ledger':
        rows = []
        for acc in data.get('accounts', []):
            for m in acc.get('movements', []):
                rows.append([acc['code'], acc['name'], _date(m['date']), m['journal'],
                             m['entry_number'], m['label'], _money(m['debit']),
                             _money(m['credit']), _money(m['running_balance'])])
        # Synthèse imprimable : le grand livre détaillé d'un exercice dépasse les
        # 80 000 mouvements. Par compte, avec le solde de clôture, il reste lisible.
        par_compte = _grouped_summary(
            rows, key=lambda r: (r[0], r[1]), money_cols=[6, 7], ncols=9)
        s_rows = [[cle[0], cle[1], agg['count'], agg['sums'][6], agg['sums'][7],
                   agg['sums'][6] - agg['sums'][7]]
                  for cle, agg in par_compte.items()]
        s_rows.append(['', 'TOTAUX', sum(r[2] for r in s_rows),
                       sum(r[3] for r in s_rows), sum(r[4] for r in s_rows),
                       sum(r[5] for r in s_rows)])
        synthese = _table("Grand livre — synthèse par compte",
                          ['Compte', 'Intitulé', 'Nb mouvements', 'Débit', 'Crédit', 'Solde'],
                          s_rows, {3, 4, 5})
        return f"Grand livre — {company}", [_table(
            "Grand livre", ['Compte', 'Intitulé', 'Date', 'Journal', 'Pièce', 'Libellé', 'Débit', 'Crédit', 'Solde'],
            rows, {6, 7, 8}, summary=synthese)]

    if key == 'income':
        produits = [[r['code'], r['name'], _money(r['amount'])] for r in data.get('produits', [])]
        produits.append(['', 'TOTAL PRODUITS', _money(data.get('total_produits'))])
        charges = [[r['code'], r['name'], _money(r['amount'])] for r in data.get('charges', [])]
        charges.append(['', 'TOTAL CHARGES', _money(data.get('total_charges'))])
        net = _table("Résultat", ['Libellé', 'Montant'],
                     [[f"Résultat net ({data.get('resultat_type')})", _money(data.get('resultat_net'))]], {1})
        return f"État de résultat — {company}", [
            _table("Produits", ['Compte', 'Intitulé', 'Montant'], produits, {2}),
            _table("Charges", ['Compte', 'Intitulé', 'Montant'], charges, {2}),
            net,
        ]

    if key == 'bilan':
        return _bilan_tables(data, company)

    if key == 'resultat_sce':
        prev = data.get('previous_period') or {}
        prev_label = f"{_date(prev.get('start'))} - {_date(prev.get('end'))}" if prev else 'N-1'
        rows, detail = [], []
        for section in data.get('sections', []):
            rows.append([section['label'].upper(), '', ''])
            for rub in section['rubriques']:
                # Une charge se lit en négatif dans la cascade : on la signale.
                prefix = '  (-) ' if rub['is_deduction'] else '  '
                rows.append([f"{prefix}{rub['label']}", _money(rub['amount']), _money(rub['amount_prev'])])
                for acc in rub.get('accounts', []):
                    detail.append([section['label'], rub['label'], acc['code'], acc['name'],
                                   _money(acc['amount'])])
        for sub in data.get('subtotals', []):
            rows.append([sub['label'].upper(), _money(sub['amount']), _money(sub['amount_prev'])])

        p = data.get('period', {})
        title = (f"État de résultat (NC 01) du {_date(p.get('start'))} "
                 f"au {_date(p.get('end'))} — {company}")
        return title, [
            _table("État de résultat", ['Rubrique', 'Exercice', prev_label], rows, {1, 2}),
            _table("Détail des comptes",
                   ['Section', 'Rubrique', 'Compte', 'Intitulé', 'Montant'], detail, {4}),
        ]

    if key == 'entries':
        # Export d'échange : une ligne par mouvement, colonnes stables, destiné
        # à être relu par un autre logiciel comptable — pas à être imprimé.
        rows = [[r['journal'], r['entry_number'], _date(r['date']), r['reference'],
                 r['account_code'], r['account_name'], r['partner'],
                 r['label'] or r['entry_label'], _money(r['debit']), _money(r['credit']),
                 _date(r['due_date']), r['reconcile_ref']]
                for r in data.get('rows', [])]
        tot = data.get('totals', {})
        rows.append(['', '', '', '', '', '', '', 'TOTAUX',
                     _money(tot.get('debit')), _money(tot.get('credit')), '', ''])
        p = data.get('period', {})
        title = f"Écritures comptables du {_date(p.get('start'))} au {_date(p.get('end'))} — {company}"
        # Cet export est fait pour être relu par un logiciel, pas imprimé : sa
        # version PDF se contente donc du récapitulatif par journal, qui est la
        # seule lecture humaine utile. Le détail reste dans le fichier Excel.
        par_journal = _grouped_summary(
            rows[:-1], key=lambda r: (r[0] or '—',), money_cols=[8, 9], ncols=12)
        s_rows = [[cle[0], agg['count'], agg['sums'][8], agg['sums'][9]]
                  for cle, agg in sorted(par_journal.items())]
        s_rows.append(['TOTAUX', sum(r[1] for r in s_rows),
                       _money(tot.get('debit')), _money(tot.get('credit'))])
        synthese = _table("Écritures — récapitulatif par journal",
                          ['Journal', 'Nb mouvements', 'Débit', 'Crédit'], s_rows, {2, 3})
        return title, [_table(
            "Écritures",
            ['Journal', 'N° pièce', 'Date', 'Référence', 'Compte', 'Intitulé du compte',
             'Tiers', 'Libellé', 'Débit', 'Crédit', 'Échéance', 'Lettrage'],
            rows, {8, 9}, summary=synthese)]

    if key == 'partners':
        rows = [[r['partner'], _money(r['debit']), _money(r['credit']), _money(r['balance'])]
                for r in data.get('rows', [])]
        return f"Livre des tiers — {company}", [_table(
            "Livre des tiers", ['Tiers', 'Débit', 'Crédit', 'Solde'], rows, {1, 2, 3})]

    if key == 'aged':
        labels = {'not_due': 'Non échu', 'd0_30': '0-30 j', 'd31_60': '31-60 j', 'd61_90': '61-90 j', 'd90_plus': '+90 j'}
        buckets = data.get('buckets', [])
        cols = ['Tiers'] + [labels.get(b, b) for b in buckets] + ['Total']
        rows = []
        for r in data.get('rows', []):
            rows.append([r['partner']] + [_money(r.get(b)) for b in buckets] + [_money(r.get('total'))])
        tot = data.get('totals', {})
        rows.append(['TOTAUX'] + [_money(tot.get(b)) for b in buckets] + [_money(tot.get('total'))])
        money = set(range(1, len(cols)))
        return f"Balance âgée des tiers au {_date(data.get('as_of'))} — {company}", [
            _table("Balance âgée des tiers", cols, rows, money)]

    if key == 'tax':
        rows = [[r['code'], r['name'], _money(r['debit']), _money(r['credit']), _money(r['balance'])]
                for r in data.get('rows', [])]
        tot = data.get('totals', {})
        rows.append(['', 'NET TAXES', _money(tot.get('debit')), _money(tot.get('credit')), _money(tot.get('net'))])
        return f"Rapport de taxes — {company}", [_table(
            "Rapport de taxes (TVA + Retenue à la source)", ['Compte', 'Intitulé', 'Débit', 'Crédit', 'Solde'], rows, {2, 3, 4})]

    if key == 'rev_client':
        rows = [[r['partner'], r['count'], _money(r['ht']), _money(r['ttc'])] for r in data.get('rows', [])]
        tot = data.get('totals', {})
        rows.append(['TOTAUX', tot.get('count'), _money(tot.get('ht')), _money(tot.get('ttc'))])
        return f"État par client — {company}", [_table(
            "État par client", ['Client', 'Nb factures', 'CA HT', 'CA TTC'], rows, {2, 3})]

    if key == 'unpaid_team':
        cols = ['Code', 'Client', 'Num facture', 'Date facture', 'Montant réglé', 'Montant HT',
                'Montant TVA', 'Timbre', 'Montant TTC', 'Solde']
        keys = ['paid', 'ht', 'tva', 'stamp', 'ttc', 'remaining']
        tables, summary = [], []
        for team in data.get('rows', []):
            name = team['team'] or 'Sans équipe'
            rows = []
            for cl in team['clients']:
                for i in cl['invoices']:
                    rows.append([cl['code'], cl['partner'], i['invoice_number'], _date(i['invoice_date'])]
                                + [_money(i[k]) for k in keys])
                rows.append(['', f"Total : {cl['partner']}", '', ''] + [_money(cl[k]) for k in keys])
            rows.append([f"TOTAL : {name}", '', '', ''] + [_money(team[k]) for k in keys])
            tables.append(_table(name, cols, rows, set(range(4, 10))))
            summary.append([name, team['count']] + [_money(team[k]) for k in keys])
        tot = data.get('totals', {})
        summary.append(['TOTAUX', tot.get('count')] + [_money(tot.get(k)) for k in keys])
        tables.insert(0, _table("Synthèse par équipe", ['Équipe', 'Nb factures', 'Montant réglé', 'Montant HT',
                                                         'Montant TVA', 'Timbre', 'Montant TTC', 'Solde'],
                                summary, set(range(2, 8))))
        return f"Factures non payées par PV — {company}", tables

    if key == 'rev_month':
        names = ['Jan', 'Fév', 'Mar', 'Avr', 'Mai', 'Juin', 'Juil', 'Août', 'Sep', 'Oct', 'Nov', 'Déc']
        full = ['janvier', 'février', 'mars', 'avril', 'mai', 'juin', 'juillet', 'août',
                'septembre', 'octobre', 'novembre', 'décembre']
        year, month = data.get('year'), data.get('month')
        rows = [[names[m['month'] - 1], m['count'], _money(m['ht']), _money(m['ttc'])] for m in data.get('months', [])]
        tot = data.get('totals', {})
        rows.append([f"TOTAL {year}", tot.get('count'), _money(tot.get('ht')), _money(tot.get('ttc'))])
        summary = _table("Synthèse par mois", ['Mois', 'Nb factures', 'CA HT', 'CA TTC'], rows, {2, 3})

        # Détail facture par facture, colonnes du « Rapport mensuel » d'Odoo.
        fodec = data.get('has_fodec')
        cols = ['Numéro facture', 'Compte client', 'Client', 'Date facture', 'Montant HT',
                'Montant remise', 'Montant après remise', 'TVA'] + (['FODEC'] if fodec else []) \
            + ['Timbre', 'Montant TTC']
        sums = ['ht_gross', 'discount', 'ht', 'tva'] + (['fodec'] if fodec else []) + ['stamp', 'ttc']
        detail = [[r['number'], r['account'], r['partner'], _date(r['date'])]
                  + [_money(r[k]) for k in sums] for r in data.get('invoices', [])]
        itot = data.get('invoice_totals', {})
        detail.append([f"TOTAL ({itot.get('count', 0)} factures)", '', '', '']
                      + [_money(itot.get(k)) for k in sums])
        period = f"{full[month - 1]} {year}" if month else str(year)
        money = set(range(4, 4 + len(sums)))
        # Sur un mois, la synthèse ne sert que de repli PDF ; sur l'année elle est
        # déjà imprimée en tête — la reprendre en repli la doublerait.
        detail_table = _table(f"Factures — {period}", cols, detail, money,
                              summary=summary if month else None)
        title = f"État du mois de {period} — {company}" if month else f"État par mois {year} — {company}"
        return title, ([detail_table] if month else [summary, detail_table])

    if key == 'partner_detail':
        cols = ['Date', 'Journal', 'Pièce', 'Compte', 'Libellé', 'Débit', 'Crédit', 'Solde']
        rows = [[
            _date(m['date']), m['journal'], m['entry_number'], m['account'], m['label'],
            _money(m['debit']), _money(m['credit']), _money(m['running_balance']),
        ] for m in data.get('movements', [])]
        rows.append(['', '', '', '', 'TOTAUX',
                     _money(data.get('total_debit')), _money(data.get('total_credit')), _money(data.get('balance'))])
        return f"Mouvements — {data.get('partner', '')} ({company})", [_table(
            f"Mouvements du tiers {data.get('partner', '')}", cols, rows, {5, 6, 7})]

    if key == 'unpaid':
        cols = ['Client', 'N° facture', 'Date', 'Échéance', 'Retard (j)',
                'Total', 'Payé', 'Reste dû']
        rows = []
        for g in data.get('rows', []):
            for inv in g.get('invoices', []):
                rows.append([
                    g['partner'], inv['invoice_number'], _date(inv['invoice_date']),
                    _date(inv['due_date']), inv.get('overdue_days') or '',
                    _money(inv['total']), _money(inv['paid']), _money(inv['remaining']),
                ])
            # Sous-total par client (mis en gras via le préfixe TOTAL)
            rows.append(['', '', '', '', f"TOTAL {g['partner']}", '', '', _money(g['total'])])
        tot = data.get('totals', {})
        rows.append(['', '', '', '', f"TOTAUX ({tot.get('count', 0)} factures)", '', '', _money(tot.get('remaining'))])
        # Synthèse imprimable : l'encours d'un vrai portefeuille dépasse les cinq
        # mille factures. Une relance se pilote par client — total dû, nombre de
        # factures, ancienneté de la plus vieille — pas facture par facture.
        s_rows = []
        for g in data.get('rows', []):
            retard_max = max((inv.get('overdue_days') or 0) for inv in g.get('invoices', [])) \
                if g.get('invoices') else 0
            s_rows.append([g['partner'], g['count'], retard_max or '', _money(g['total'])])
        s_rows.append([f"TOTAUX ({_nb(len(s_rows))} clients)", tot.get('count', 0), '',
                       _money(tot.get('remaining'))])
        synthese = _table("Encours clients — synthèse par client",
                          ['Client', 'Nb factures', 'Retard max (j)', 'Reste dû'], s_rows, {3})
        return f"Factures impayées au {_date(data.get('as_of'))} — {company}", [_table(
            "Factures impayées (encours clients)", cols, rows, {5, 6, 7}, summary=synthese)]

    return f"Rapport — {company}", []


# --------------------------------------------------------------------------- #
# XLSX
# --------------------------------------------------------------------------- #
if openpyxl is not None:
    _HEADER_FILL = PatternFill('solid', fgColor='E2001A')
    _HEADER_FONT = Font(bold=True, color='FFFFFF')
    _TITLE_FONT = Font(bold=True, size=13, color='E2001A')
    _TOTAL_FONT = Font(bold=True)
    _THIN = Side(style='thin', color='DDDDDD')
    _BORDER = Border(left=_THIN, right=_THIN, top=_THIN, bottom=_THIN)
else:  # openpyxl absent (ex: image celery) — l'export xlsx ne sera pas appelé ici.
    _HEADER_FILL = _HEADER_FONT = _TITLE_FONT = _TOTAL_FONT = _THIN = _BORDER = None


def to_xlsx(report_title, tables):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Rapport"
    row = 1
    ws.cell(row=row, column=1, value=report_title).font = _TITLE_FONT
    row += 2

    max_cols = 1
    for t in tables:
        cols = t['columns']
        max_cols = max(max_cols, len(cols))
        if t['title']:
            ws.cell(row=row, column=1, value=t['title']).font = Font(bold=True)
            row += 1
        for j, col in enumerate(cols, start=1):
            c = ws.cell(row=row, column=j, value=col)
            c.fill, c.font, c.border = _HEADER_FILL, _HEADER_FONT, _BORDER
        row += 1
        capped_rows, _ = _capped(t['rows'], MAX_XLSX_ROWS, len(cols))
        for r in capped_rows:
            is_total = any(isinstance(v, str) and v.upper().startswith(('TOTAL', 'TOTAUX', 'NET')) for v in r)
            for j, val in enumerate(r, start=1):
                c = ws.cell(row=row, column=j, value=val)
                c.border = _BORDER
                if (j - 1) in t['money_cols']:
                    c.number_format = '#,##0.000'
                    c.alignment = Alignment(horizontal='right')
                if is_total:
                    c.font = _TOTAL_FONT
            row += 1
        row += 1  # blank line between tables

    # Column widths.
    for j in range(1, max_cols + 1):
        ws.column_dimensions[get_column_letter(j)].width = 22 if j <= 2 else 16

    buff = BytesIO()
    wb.save(buff)
    return buff.getvalue()


# --------------------------------------------------------------------------- #
# PDF
# --------------------------------------------------------------------------- #
def _pdf_table(t, detail=None):
    """Table réellement imprimée, l'avertissement qui l'accompagne, et le
    nombre de lignes à conserver.

    ``detail`` porte le choix de l'utilisateur :

    * ``None`` — automatique. Le détail tient (on l'imprime tel quel) ; il
      déborde et le rapport sait se résumer (on imprime la synthèse, complète) ;
      il déborde sans synthèse (on tronque). Une synthèse complète vaut mieux
      qu'un détail coupé au millième de ligne : elle, au moins, ne ment pas sur
      les totaux.
    * ``True`` — détail ligne à ligne demandé. La bascule automatique ne joue
      plus ; seul le plafond dur ``MAX_PDF_ROWS_FORCED`` protège encore le
      rendu. Sans ce choix explicite, un encours qui grossit d'une dizaine de
      factures faisait basculer le même rapport du détail à la synthèse d'un
      jour à l'autre, sans que personne n'ait rien changé.
    * ``False`` — synthèse demandée, même si le détail tenait.
    """
    n = len(t['rows'])
    if detail is False and t.get('summary'):
        return t['summary'], None, MAX_PDF_ROWS
    if detail is True:
        if n <= MAX_PDF_ROWS_FORCED:
            return t, None, MAX_PDF_ROWS_FORCED
        return t, (
            f"Détail ligne à ligne demandé : document tronqué aux "
            f"{_nb(MAX_PDF_ROWS_FORCED)} premières lignes sur {_nb(n)}. "
            f"Restreignez la période ou le compte, ou utilisez l'export Excel "
            f"pour la liste complète."), MAX_PDF_ROWS_FORCED
    if n <= MAX_PDF_ROWS:
        return t, None, MAX_PDF_ROWS
    if t.get('summary'):
        return t['summary'], (
            f"Le détail compte {_nb(n)} lignes — trop pour un document imprimable. "
            f"Voici la synthèse, complète. Pour la liste ligne à ligne, cochez "
            f"« détail ligne à ligne » avant d'exporter, ou utilisez l'export "
            f"Excel."), MAX_PDF_ROWS
    return t, (
        f"Document tronqué aux {_nb(MAX_PDF_ROWS)} premières lignes sur {_nb(n)}. "
        f"Restreignez la période ou le compte, ou utilisez l'export Excel pour "
        f"la liste complète."), MAX_PDF_ROWS


def to_pdf(report_title, tables, detail=None, company=None):
    if HTML is None:
        return None

    from html import escape

    def fmt(v, money):
        if money and isinstance(v, (int, float, Decimal)):
            return escape(f"{float(v):,.3f}".replace(',', '\u00a0'))
        return '' if v is None else escape(str(v))

    parts = []
    if company is not None:
        from apps.billing.services import company_logo_data_uri
        logo = company_logo_data_uri(company)
        name = escape(company.legal_name or company.name)
        parts.append('<div class="societe">'
                     + (f'<img src="{logo}" alt="Logo">' if logo else '')
                     + f'<span>{name}</span></div>')
    parts.append(f"<h1>{escape(str(report_title))}</h1>")
    for table in tables:
        t, avertissement, limite = _pdf_table(table, detail)
        if t['title']:
            parts.append(f"<h3>{escape(str(t['title']))}</h3>")
        if avertissement:
            parts.append(f'<p class="avert">{escape(avertissement)}</p>')
        parts.append("<table><thead><tr>")
        for col in t['columns']:
            parts.append(f"<th>{escape(str(col))}</th>")
        parts.append("</tr></thead><tbody>")
        capped_rows, _ = _capped(t['rows'], limite, len(t['columns']))
        for r in capped_rows:
            is_total = any(isinstance(v, str) and v.upper().startswith(('TOTAL', 'TOTAUX', 'NET')) for v in r)
            cls = ' class="total"' if is_total else ''
            parts.append(f"<tr{cls}>")
            for j, val in enumerate(r):
                money = j in t['money_cols']
                align = ' style="text-align:right"' if money else ''
                parts.append(f"<td{align}>{fmt(val, money)}</td>")
            parts.append("</tr>")
        parts.append("</tbody></table>")

    html = f"""<!DOCTYPE html><html><head><meta charset="utf-8"><style>
        @page {{ size: A4 landscape; margin: 1.2cm; }}
        body {{ font-family: Arial, sans-serif; font-size: 8.5pt; color: #222; }}
        h1 {{ color: #E2001A; font-size: 15pt; margin: 0 0 4px; }}
        .societe {{ display: flex; align-items: center; gap: 10px; margin-bottom: 6px; color: #555; }}
        .societe img {{ max-height: 40px; max-width: 140px; }}
        h3 {{ margin: 12px 0 4px; font-size: 10pt; }}
        /* Mise en page fixe + bordures séparées : WeasyPrint calcule la largeur
           des colonnes sur la 1re ligne au lieu de toutes, et ne résout plus
           les bordures fusionnées cellule par cellule. Sur ~1000 lignes, c'est
           ce qui faisait passer le PDF au-delà des 2 min du navigateur. */
        table {{ width: 100%; table-layout: fixed; border-collapse: separate;
                 border-spacing: 0; margin-bottom: 10px; }}
        th {{ background: #E2001A; color: #fff; padding: 4px 6px; text-align: left; font-size: 8pt; }}
        td {{ border-bottom: 1px solid #ddd; padding: 3px 6px; overflow-wrap: anywhere; }}
        tr.total td {{ font-weight: bold; background: #f4f4f4; }}
        p.avert {{ margin: 0 0 6px; padding: 5px 8px; font-size: 8pt;
                   background: #fff6e5; border-left: 3px solid #E2001A; color: #6b4a00; }}
    </style></head><body>{''.join(parts)}</body></html>"""

    return HTML(string=html).write_pdf()


# --------------------------------------------------------------------------- #
# Export en lot
# --------------------------------------------------------------------------- #
# Un cabinet ne sort pas un rapport : il sort une période. Quarante dossiers
# fois quinze rapports, ce sont six cents téléchargements — c'est exactement le
# genre de frottement qui fait garder l'ancien logiciel.

# Rapports retenus par défaut dans un dossier de fin de période. Volontairement
# court : un ZIP de quinze fichiers dont douze ne servent jamais se referme
# aussi vite qu'il s'ouvre.
LOT_PAR_DEFAUT = ('balance', 'ledger', 'sales', 'vat', 'bilan', 'resultat_sce')


def to_zip(fichiers):
    """Assemble des (nom, contenu) en une archive ZIP.

    Les contenus sont déjà produits par l'appelant : ce module ne sait pas
    calculer un rapport, et ne doit pas apprendre à le faire.
    """
    import io
    import zipfile

    tampon = io.BytesIO()
    with zipfile.ZipFile(tampon, 'w', zipfile.ZIP_DEFLATED) as archive:
        for nom, contenu in fichiers:
            if contenu:
                archive.writestr(nom, contenu)
    return tampon.getvalue()
