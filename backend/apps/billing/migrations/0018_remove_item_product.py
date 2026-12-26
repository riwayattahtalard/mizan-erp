"""
Retire la seconde clé catalogue des lignes de facture et de devis.

``InvoiceItem`` et ``SalesOrderItem`` portaient ``article`` ET ``product`` sur
la même ligne : rien n'empêchait une ligne de facture de désigner deux produits
différents. Les valeurs ont été reportées sur ``article`` par
contracts/0004 — d'où la dépendance : supprimer la colonne avant d'avoir lu son
contenu perdrait la donnée.
"""
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        ('billing', '0017_salesorder_signature_token_bidx_and_more'),
        ('contracts', '0004_merge_products_into_articles'),
    ]

    operations = [
        migrations.RemoveField(model_name='invoiceitem', name='product'),
        migrations.RemoveField(model_name='salesorderitem', name='product'),
        # ``article`` devient la seule référence catalogue : l'aide en ligne le
        # dit, pour que le prochain lecteur du modèle n'aille pas en chercher
        # une seconde.
        migrations.AlterField(
            model_name='invoiceitem', name='article',
            field=models.ForeignKey(
                blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL,
                to='articles.article',
                help_text='Article du catalogue — référence unique depuis la fusion '
                          'des « produits » dans les articles'),
        ),
        migrations.AlterField(
            model_name='salesorderitem', name='article',
            field=models.ForeignKey(
                blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL,
                to='articles.article',
                help_text='Article du catalogue — référence unique depuis la fusion '
                          'des « produits » dans les articles'),
        ),
    ]
