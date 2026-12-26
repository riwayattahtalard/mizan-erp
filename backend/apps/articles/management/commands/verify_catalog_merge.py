"""
Contrôle d'intégrité du catalogue après la fusion des « produits » dans les articles.

À lancer avant ET après la migration sur une base réelle :

    python manage.py verify_catalog_merge --avant
    python manage.py verify_catalog_merge

Avant, il compte ce qui va être déplacé et sert de point de comparaison. Après,
il vérifie que rien n'a été perdu en route et sort en code 1 si un invariant
est rompu — pour qu'un script de déploiement puisse s'arrêter là plutôt que de
continuer sur une base incohérente.

Ce que « vérifier » veut dire ici : pas « la migration a tourné sans erreur »
(Django le dit déjà) mais « le résultat est celui qu'on voulait » — chaque
ligne de contrat pointe vers un article existant, aucune ligne de document ne
référence encore un catalogue disparu, et l'ancien plan comptable n'a pas
laissé d'imputation dans le vide.
"""
from django.core.management.base import BaseCommand
from django.db import connection


def _table_existe(nom):
    with connection.cursor() as cur:
        cur.execute("SELECT to_regclass(%s)", [nom])
        return cur.fetchone()[0] is not None


def _compter(sql):
    with connection.cursor() as cur:
        cur.execute(sql)
        return cur.fetchone()[0]


class Command(BaseCommand):
    help = "Vérifie l'intégrité du catalogue unique (articles) après fusion."

    def add_arguments(self, parser):
        parser.add_argument(
            '--avant', action='store_true',
            help="État avant migration : compte ce qui sera déplacé, sans rien vérifier.")

    def handle(self, *args, **options):
        if options['avant']:
            return self._etat_avant()
        return self._verifier_apres()

    # ------------------------------------------------------------------ #

    def _etat_avant(self):
        self.stdout.write(self.style.MIGRATE_HEADING('\nÉtat AVANT migration'))

        if not _table_existe('products'):
            self.stdout.write(
                "  La table « products » n'existe pas : la fusion a déjà été appliquée "
                "sur cette base, ou elle n'a jamais eu de catalogue produits.")
            return

        lignes = [
            ('Produits à reprendre', "SELECT count(*) FROM products"),
            ('Catégories de produits', "SELECT count(*) FROM product_categories"),
            ('Articles existants', "SELECT count(*) FROM articles_article"),
            ('Lignes de contrat', "SELECT count(*) FROM contract_lines"),
            ('Lignes de facture liées à un produit',
             "SELECT count(*) FROM invoice_items WHERE product_id IS NOT NULL"),
            ('Lignes de devis liées à un produit',
             "SELECT count(*) FROM sales_order_items WHERE product_id IS NOT NULL"),
        ]
        for libelle, sql in lignes:
            self.stdout.write(f"  {libelle:.<52} {_compter(sql):>6}")

        # Un produit dont le nom existe déjà en article sera fusionné dans cet
        # article plutôt que dupliqué. Le signaler à l'avance évite la surprise
        # d'un compte final inférieur à la somme des deux catalogues.
        collisions = _compter("""
            SELECT count(*) FROM products p
            WHERE EXISTS (SELECT 1 FROM articles_article a
                          WHERE a.company_id = p.company_id AND a.name = p.name)
        """)
        if collisions:
            self.stdout.write(self.style.WARNING(
                f"\n  {collisions} produit(s) portent le nom d'un article existant : "
                f"ils seront FUSIONNÉS dans cet article, pas dupliqués.\n"
                f"  L'article conserve ses propres valeurs et ne reçoit que ce qui "
                f"lui manque (code, tarification, TVA)."))

        if _table_existe('articles_accountingaccount'):
            comptes = _compter("SELECT count(*) FROM articles_accountingaccount")
            self.stdout.write(f"\n  Comptes du plan en double{'.' * 28} {comptes:>6}")
            if comptes:
                sans_equivalent = _compter("""
                    SELECT count(*) FROM articles_accountingaccount a
                    WHERE NOT EXISTS (SELECT 1 FROM ledger_accounts l
                                      WHERE l.company_id = a.company_id AND l.code = a.code)
                """)
                if sans_equivalent:
                    self.stdout.write(self.style.WARNING(
                        f"  dont {sans_equivalent} sans équivalent dans le plan comptable : "
                        f"les imputations correspondantes ne seront pas reprises "
                        f"(elles n'alimentaient aucune écriture)."))

        self.stdout.write('')

    # ------------------------------------------------------------------ #

    def _verifier_apres(self):
        self.stdout.write(self.style.MIGRATE_HEADING('\nVérification APRÈS migration'))
        problemes = []

        def controle(libelle, condition_ok, detail=''):
            if condition_ok:
                self.stdout.write(f"  {self.style.SUCCESS('OK')}  {libelle}")
            else:
                self.stdout.write(f"  {self.style.ERROR('KO')}  {libelle}  {detail}")
                problemes.append(libelle)

        # 1. Les tables du catalogue en double ont disparu.
        for table in ('products', 'product_categories', 'articles_accountingaccount'):
            controle(f"La table « {table} » a bien été supprimée",
                     not _table_existe(table))

        # 2. Aucune ligne de contrat n'est orpheline.
        orphelines = _compter(
            "SELECT count(*) FROM contract_lines WHERE article_id IS NULL")
        controle("Chaque ligne de contrat pointe vers un article",
                 orphelines == 0, f"({orphelines} orpheline(s))")

        # 3. Et chaque article référencé existe réellement.
        cassees = _compter("""
            SELECT count(*) FROM contract_lines cl
            WHERE cl.article_id IS NOT NULL
              AND NOT EXISTS (SELECT 1 FROM articles_article a WHERE a.id = cl.article_id)
        """)
        controle("Les articles référencés par les contrats existent",
                 cassees == 0, f"({cassees} référence(s) cassée(s))")

        # 4. Les imputations des catégories pointent vers le plan comptable réel.
        for champ in ('income_account_id', 'expense_account_id', 'stock_input_account_id',
                      'stock_output_account_id', 'stock_valuation_account_id'):
            invalides = _compter(f"""
                SELECT count(*) FROM articles_category c
                WHERE c.{champ} IS NOT NULL
                  AND NOT EXISTS (SELECT 1 FROM ledger_accounts l WHERE l.id = c.{champ})
            """)
            controle(f"Imputation « {champ.replace('_id', '')} » valide",
                     invalides == 0, f"({invalides} invalide(s))")

        # 5. Rien ne subsiste de la table de travail de la bascule comptable.
        controle("La table de travail de la migration a été nettoyée",
                 not _table_existe('_migration_category_accounts'))

        # ---- Résumé ------------------------------------------------------
        self.stdout.write(self.style.MIGRATE_HEADING('\nCatalogue après fusion'))
        for libelle, sql in [
            ('Articles', "SELECT count(*) FROM articles_article"),
            ('  dont avec un code', "SELECT count(*) FROM articles_article WHERE code <> ''"),
            ('Catégories d\'articles', "SELECT count(*) FROM articles_category"),
            ('Lignes de contrat', "SELECT count(*) FROM contract_lines"),
            ('Comptes du plan comptable', "SELECT count(*) FROM ledger_accounts"),
        ]:
            self.stdout.write(f"  {libelle:.<52} {_compter(sql):>6}")

        if problemes:
            self.stdout.write(self.style.ERROR(
                f"\n{len(problemes)} contrôle(s) en échec. "
                f"La base n'est PAS dans l'état attendu — restaurez la sauvegarde "
                f"prise avant migration avant de remettre le service en ligne.\n"))
            raise SystemExit(1)

        self.stdout.write(self.style.SUCCESS(
            "\nTous les contrôles passent : le catalogue est unifié.\n"))
