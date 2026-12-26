# backend/apps/accounting/tests/test_export_rapports.py
"""Tests des exports de rapports comptables (Excel et PDF).

Le risque tenu ici est celui d'un export qui « ne marche pas » sans rien dire :
le grand livre d'un exercice compte plus de quatre-vingt mille mouvements, et
les rendre en PDF prenait plusieurs minutes — au-delà du délai d'attente du
navigateur, qui abandonnait et affichait une erreur générique. Un PDF doit
donc toujours sortir, en un temps borné, quitte à se replier sur la synthèse ;
c'est ce que ces tests vérifient, ainsi que la justesse de cette synthèse :
un résumé dont les totaux ne collent pas au détail est pire que pas de résumé.
"""
from decimal import Decimal

from django.test import SimpleTestCase

from apps.accounting.services import export as export_service


def _lignes_impayes(nb_clients, factures_par_client):
    """Jeu de données ``unpaid`` de la forme produite par le service de rapport."""
    groupes = []
    for c in range(nb_clients):
        factures = [{
            'invoice_number': f'FA2026/{c:03d}{i:03d}',
            'invoice_date': '2026-01-15',
            'due_date': '2026-02-15',
            'total': Decimal('120.000'),
            'paid': Decimal('20.000'),
            'remaining': Decimal('100.000'),
            'status': 'open',
            'overdue_days': 10 + i,
        } for i in range(factures_par_client)]
        groupes.append({
            'partner_id': c + 1,
            'partner': f'Client {c}',
            'invoices': factures,
            'total': Decimal('100.000') * factures_par_client,
            'count': factures_par_client,
        })
    total = Decimal('100.000') * factures_par_client * nb_clients
    return {
        'company': 'Société de test',
        'period': {'start': None, 'end': None},
        'as_of': '2026-09-09',
        'rows': groupes,
        'totals': {'count': nb_clients * factures_par_client, 'remaining': total},
    }


class SyntheseImpayesTests(SimpleTestCase):
    """L'encours clients : le rapport qui déborde le plus vite en production."""

    def test_petit_encours_garde_le_detail(self):
        data = _lignes_impayes(nb_clients=3, factures_par_client=2)
        _, tables = export_service.build_tables('unpaid', data)
        imprimee, avertissement, _ = export_service._pdf_table(tables[0])

        self.assertIsNone(avertissement)
        self.assertIs(imprimee, tables[0], "le détail tient : il doit être imprimé tel quel")
        self.assertIn('N° facture', imprimee['columns'])

    def test_gros_encours_bascule_sur_la_synthese(self):
        # 400 clients x 5 factures = 2405 lignes de détail : au-delà du budget.
        data = _lignes_impayes(nb_clients=400, factures_par_client=5)
        _, tables = export_service.build_tables('unpaid', data)
        self.assertGreater(len(tables[0]['rows']), export_service.MAX_PDF_ROWS)

        imprimee, avertissement, _ = export_service._pdf_table(tables[0])
        self.assertIsNotNone(avertissement, "l'utilisateur doit savoir qu'il lit un résumé")
        self.assertIn('Excel', avertissement, "l'avertissement doit indiquer où trouver le détail")
        self.assertLessEqual(len(imprimee['rows']), export_service.MAX_PDF_ROWS)
        self.assertEqual(imprimee['columns'][0], 'Client')

    def test_la_synthese_conserve_les_totaux_du_detail(self):
        """Un résumé faux serait plus nuisible que l'absence de résumé."""
        data = _lignes_impayes(nb_clients=400, factures_par_client=5)
        _, tables = export_service.build_tables('unpaid', data)
        synthese = tables[0]['summary']

        ligne_totaux = synthese['rows'][-1]
        self.assertEqual(ligne_totaux[1], 2000, "nombre de factures de l'encours")
        self.assertAlmostEqual(ligne_totaux[3], 200000.0, places=3)
        # Somme des lignes clients = total annoncé.
        somme_clients = sum(r[3] for r in synthese['rows'][:-1])
        self.assertAlmostEqual(somme_clients, ligne_totaux[3], places=3)

    def test_la_synthese_remonte_le_retard_le_plus_ancien(self):
        """C'est le chiffre qui décide d'une relance : il ne doit pas être moyenné."""
        data = _lignes_impayes(nb_clients=400, factures_par_client=5)
        _, tables = export_service.build_tables('unpaid', data)
        premiere = tables[0]['summary']['rows'][0]
        self.assertEqual(premiere[2], 14, "retard max = 10 + (5-1)")


class ChoixDetailOuSyntheseTests(SimpleTestCase):
    """Le choix explicite de l'utilisateur prime sur la bascule automatique.

    Un encours qui frôle le seuil basculait du détail à la synthèse dès une
    dizaine de factures de plus — même rapport, même société, résultat
    différent d'un jour à l'autre. La bascule reste, comme garde-fou ; elle ne
    décide plus à la place de celui qui exporte.
    """

    def test_detail_demande_ignore_la_bascule_automatique(self):
        data = _lignes_impayes(nb_clients=400, factures_par_client=5)  # 2405 lignes
        _, tables = export_service.build_tables('unpaid', data)

        imprimee, avertissement, limite = export_service._pdf_table(tables[0], detail=True)
        self.assertIs(imprimee, tables[0], 'le détail demandé doit être imprimé')
        self.assertIsNone(avertissement)
        self.assertEqual(limite, export_service.MAX_PDF_ROWS_FORCED)

    def test_detail_demande_reste_borne_par_le_plafond_dur(self):
        """Même explicite, la demande ne doit pas produire un PDF interminable."""
        data = _lignes_impayes(nb_clients=2000, factures_par_client=5)  # > 12 000 lignes
        _, tables = export_service.build_tables('unpaid', data)
        self.assertGreater(len(tables[0]['rows']), export_service.MAX_PDF_ROWS_FORCED)

        imprimee, avertissement, limite = export_service._pdf_table(tables[0], detail=True)
        self.assertIs(imprimee, tables[0])
        self.assertIn('tronqué', avertissement)
        self.assertIn('Excel', avertissement)
        self.assertEqual(limite, export_service.MAX_PDF_ROWS_FORCED)

    def test_synthese_demandee_sur_un_petit_encours(self):
        data = _lignes_impayes(nb_clients=3, factures_par_client=2)
        _, tables = export_service.build_tables('unpaid', data)

        imprimee, avertissement, _ = export_service._pdf_table(tables[0], detail=False)
        self.assertIs(imprimee, tables[0]['summary'])
        self.assertIsNone(avertissement, 'choix explicite : rien à signaler')
        self.assertEqual(imprimee['columns'][0], 'Client')

    def test_synthese_demandee_sur_un_rapport_qui_ne_sait_pas_se_resumer(self):
        table = export_service._table('Détail', ['A', 'B'], [['l', 1.0]], {1})
        imprimee, avertissement, _ = export_service._pdf_table(table, detail=False)
        self.assertIs(imprimee, table, 'pas de synthèse disponible : on garde le détail')
        self.assertIsNone(avertissement)

    def test_le_pdf_force_en_detail_contient_les_lignes_de_detail(self):
        data = _lignes_impayes(nb_clients=400, factures_par_client=5)
        titre, tables = export_service.build_tables('unpaid', data)
        contenu = export_service.to_pdf(titre, tables, detail=True)
        if contenu is None:
            self.skipTest('WeasyPrint absent de cet environnement')
        self.assertTrue(contenu.startswith(b'%PDF'))


class SyntheseGrandLivreTests(SimpleTestCase):
    def _donnees(self, nb_mouvements):
        return {
            'company': 'Société de test',
            'accounts': [{
                'code': '411',
                'name': 'Clients',
                'movements': [{
                    'date': '2026-01-10', 'journal': 'VE', 'entry_number': f'VE{i}',
                    'label': 'Vente', 'debit': Decimal('10.000'),
                    'credit': Decimal('4.000'), 'running_balance': Decimal('6.000'),
                } for i in range(nb_mouvements)],
            }],
        }

    def test_grand_livre_volumineux_se_resume_par_compte(self):
        _, tables = export_service.build_tables('ledger', self._donnees(2000))
        imprimee, avertissement, _ = export_service._pdf_table(tables[0])

        self.assertIsNotNone(avertissement)
        self.assertEqual(len(imprimee['rows']), 2, "un compte + la ligne de totaux")
        compte = imprimee['rows'][0]
        self.assertEqual(compte[0], '411')
        self.assertEqual(compte[2], 2000, 'nombre de mouvements')
        self.assertAlmostEqual(compte[3], 20000.0, places=3)   # débit
        self.assertAlmostEqual(compte[4], 8000.0, places=3)    # crédit
        self.assertAlmostEqual(compte[5], 12000.0, places=3)   # solde = débit - crédit


class RenduPdfTests(SimpleTestCase):
    """Le rendu lui-même : il doit sortir un fichier, et ne pas casser sur un nom."""

    def test_pdf_produit_pour_un_rapport_enorme(self):
        data = _lignes_impayes(nb_clients=800, factures_par_client=10)
        titre, tables = export_service.build_tables('unpaid', data)
        contenu = export_service.to_pdf(titre, tables)
        if contenu is None:
            self.skipTest('WeasyPrint absent de cet environnement')
        self.assertTrue(contenu.startswith(b'%PDF'))

    def test_le_nom_de_client_est_echappe(self):
        """« SOCIÉTÉ ETIQUETTES & ACCESSOIRES » ne doit pas casser le HTML du PDF."""
        data = _lignes_impayes(nb_clients=1, factures_par_client=1)
        data['rows'][0]['partner'] = 'Dupont & <Fils> "SA"'
        titre, tables = export_service.build_tables('unpaid', data)
        contenu = export_service.to_pdf(titre, tables)
        if contenu is None:
            self.skipTest('WeasyPrint absent de cet environnement')
        self.assertTrue(contenu.startswith(b'%PDF'))

    def test_troncature_annoncee_quand_aucune_synthese_nexiste(self):
        table = export_service._table(
            'Détail', ['A', 'B'], [[f'l{i}', float(i)] for i in range(3000)], {1})
        imprimee, avertissement, _ = export_service._pdf_table(table)
        self.assertIs(imprimee, table)
        self.assertIn('tronqué', avertissement)
