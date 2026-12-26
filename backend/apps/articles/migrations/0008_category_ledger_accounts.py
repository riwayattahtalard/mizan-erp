"""
Bascule des imputations vers le plan comptable (2/3).

``articles.AccountingAccount`` et ``accounting.LedgerAccount`` étaient deux
plans de comptes, avec la même clé (société, code). Les catégories d'articles
imputaient sur le premier ; tout le moteur d'écritures — comptabilisation,
clôture, valorisation de stock, immobilisations, états financiers — travaille
sur le second. Autrement dit, le paramétrage comptable saisi sur les catégories
n'atteignait jamais le bilan.

La bascule se fait en trois migrations distinctes, parce qu'on ne peut pas
changer la cible
d'une clé étrangère tout en gardant des identifiants qui désignaient l'autre
table :

  1. **0007** met les imputations de côté dans une table de travail, sous forme
     de codes de compte — un code survit au changement d'identifiant — puis vide
     les cinq colonnes ;
  2. **0008** repointe les colonnes vers le plan comptable et réapplique les
     imputations en résolvant chaque code dans le plan d'arrivée ;
  3. **0009** supprime le plan comptable en double.

Trois migrations et non une seule parce que PostgreSQL refuse un ``ALTER TABLE``
sur une table déjà modifiée dans la même transaction (« pending trigger
events ») : chaque migration ayant sa propre transaction, la contrainte tombe.

Un compte absent du plan comptable d'arrivée est signalé sans interrompre la
migration : l'imputation est perdue, mais elle ne servait à rien puisqu'aucune
écriture ne la lisait. Le message nomme la catégorie pour qu'on puisse la
reparamétrer.
"""
from django.db import migrations, models
import django.db.models.deletion

CHAMPS = [
    'income_account_id',
    'expense_account_id',
    'stock_input_account_id',
    'stock_output_account_id',
    'stock_valuation_account_id',
]

TABLE_TRAVAIL = '_migration_category_accounts'


def sauvegarder_imputations(apps, schema_editor):
    """Met les imputations de côté sous forme de codes, puis vide les colonnes."""
    with schema_editor.connection.cursor() as cur:
        cur.execute(f"""
            CREATE TABLE {TABLE_TRAVAIL} (
                category_id integer NOT NULL,
                field_name  varchar(64) NOT NULL,
                account_code varchar(20) NOT NULL
            )
        """)
        for champ in CHAMPS:
            cur.execute(f"""
                INSERT INTO {TABLE_TRAVAIL} (category_id, field_name, account_code)
                SELECT c.id, %s, a.code
                FROM articles_category c
                JOIN articles_accountingaccount a ON a.id = c.{champ}
                WHERE c.{champ} IS NOT NULL
            """, [champ])
            cur.execute(f"UPDATE articles_category SET {champ} = NULL")

        cur.execute(f"SELECT count(*) FROM {TABLE_TRAVAIL}")
        total = cur.fetchone()[0]
    if total:
        print(f"\n  {total} imputation(s) comptable(s) mise(s) de côté le temps de la bascule.")


def reappliquer_imputations(apps, schema_editor):
    """Résout chaque code dans le plan comptable et réapplique."""
    perdues = []
    with schema_editor.connection.cursor() as cur:
        cur.execute(f"""
            SELECT t.category_id, t.field_name, t.account_code, c.name, c.company_id
            FROM {TABLE_TRAVAIL} t
            JOIN articles_category c ON c.id = t.category_id
        """)
        lignes = cur.fetchall()

        for category_id, champ, code, nom_categorie, company_id in lignes:
            cur.execute(
                "SELECT id FROM ledger_accounts WHERE company_id = %s AND code = %s",
                [company_id, code],
            )
            trouve = cur.fetchone()
            if trouve:
                cur.execute(
                    f"UPDATE articles_category SET {champ} = %s WHERE id = %s",
                    [trouve[0], category_id],
                )
            else:
                perdues.append(f"{nom_categorie} → {champ.replace('_id', '')} = {code}")

        cur.execute(f"DROP TABLE {TABLE_TRAVAIL}")

    if perdues:
        print(
            "\n  Imputations non reprises (compte absent du plan comptable) :\n    "
            + "\n    ".join(perdues)
            + "\n  Ces comptes n'alimentaient aucune écriture ; reparamétrez ces "
              "catégories depuis la comptabilité si nécessaire."
        )


def refuser_retour(apps, schema_editor):
    raise RuntimeError(
        "Le retour en arrière recréerait le plan comptable en double que cette "
        "migration supprime. Restaurez la sauvegarde prise avant migration."
    )


class Migration(migrations.Migration):

    dependencies = [
        ('articles', '0007_save_category_accounts'),
    ]

    operations = [
        migrations.AlterField(
            model_name='category', name='income_account',
            field=models.ForeignKey(
                blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL,
                related_name='income_categories', to='accounting.ledgeraccount',
                verbose_name='Compte de revenus'),
        ),
        migrations.AlterField(
            model_name='category', name='expense_account',
            field=models.ForeignKey(
                blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL,
                related_name='expense_categories', to='accounting.ledgeraccount',
                verbose_name='Compte de dépenses'),
        ),
        migrations.AlterField(
            model_name='category', name='stock_input_account',
            field=models.ForeignKey(
                blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL,
                related_name='stock_input_categories', to='accounting.ledgeraccount',
                verbose_name="Compte d'entrée en stock"),
        ),
        migrations.AlterField(
            model_name='category', name='stock_output_account',
            field=models.ForeignKey(
                blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL,
                related_name='stock_output_categories', to='accounting.ledgeraccount',
                verbose_name='Compte de sortie de stock'),
        ),
        migrations.AlterField(
            model_name='category', name='stock_valuation_account',
            field=models.ForeignKey(
                blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL,
                related_name='stock_valuation_categories', to='accounting.ledgeraccount',
                verbose_name='Compte de valorisation de stock'),
        ),

        migrations.RunPython(reappliquer_imputations, migrations.RunPython.noop),
    ]
