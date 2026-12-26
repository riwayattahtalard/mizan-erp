"""
Ajoute ContractLine.article, encore vide et facultatif.

Volontairement séparé de la migration de données : tant que la colonne est
nullable, l'ajout est instantané et sans verrou long sur la table. C'est
contracts/0005 qui la rendra obligatoire, une fois remplie.
"""
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        ('contracts', '0002_initial'),
        ('articles', '0006_article_catalog_fields'),
    ]

    operations = [
        migrations.AddField(
            model_name='contractline',
            name='article',
            field=models.ForeignKey(
                null=True, blank=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name='contract_lines',
                to='articles.article'),
        ),
    ]
