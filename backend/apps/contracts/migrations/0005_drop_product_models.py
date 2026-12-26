"""
Dernier pas de la fusion : le catalogue en double disparaît.

À ce stade, plus rien ne référence Product — les lignes de contrat pointent
vers un article (contracts/0004), les lignes de facture et de devis ont perdu
leur seconde clé (billing/0018). ``article`` peut donc devenir obligatoire, et
les deux modèles peuvent être supprimés.

``on_delete=PROTECT`` remplace l'ancien ``CASCADE`` : supprimer une prestation
du catalogue effaçait au passage les lignes des contrats qui s'y référaient,
c'est-à-dire l'engagement commercial lui-même.
"""
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        ('contracts', '0004_merge_products_into_articles'),
        ('billing', '0018_remove_item_product'),
    ]

    operations = [
        migrations.RemoveIndex(
            model_name='contractline',
            name='contract_li_contrac_52617f_idx',
        ),
        migrations.AlterField(
            model_name='contractline',
            name='article',
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name='contract_lines',
                to='articles.article'),
        ),
        migrations.RemoveField(model_name='contractline', name='product'),
        migrations.AddIndex(
            model_name='contractline',
            index=models.Index(fields=['contract', 'article'],
                               name='contract_li_contrac_3cc638_idx'),
        ),
        # On supprime les tables plutôt que leurs colonnes une à une : SQLite
        # reconstruit la table à chaque suppression de colonne et bute alors sur
        # les contraintes qui référencent une colonne déjà retirée. Un DROP
        # TABLE n'a pas ce problème, et l'ordre (Product puis ProductCategory)
        # suffit à dénouer la clé étrangère entre les deux.
        migrations.DeleteModel(name='Product'),
        migrations.DeleteModel(name='ProductCategory'),
    ]
