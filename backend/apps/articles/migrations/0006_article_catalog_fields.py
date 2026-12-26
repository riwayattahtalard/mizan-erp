"""
Article absorbe les champs que seul contracts.Product portait.

Premier des six pas de la fusion des deux catalogues. Rien n'est déplacé ici :
on ouvre seulement la place où les produits viendront se ranger, pour que la
migration de données (contracts/0004) n'ait plus qu'à recopier.
"""
from decimal import Decimal

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('articles', '0005_article_min_stock_level'),
    ]

    operations = [
        migrations.AddField(
            model_name='article',
            name='code',
            field=models.CharField(
                blank=True, max_length=50,
                help_text="Référence interne, unique dans la société quand elle est renseignée",
                verbose_name='Code'),
        ),
        migrations.AddField(
            model_name='article',
            name='description',
            field=models.TextField(blank=True, verbose_name='Description'),
        ),
        migrations.AddField(
            model_name='article',
            name='pricing_model',
            field=models.CharField(
                choices=[
                    ('fixed', 'Prix fixe'), ('per_unit', "À l'unité"),
                    ('per_hour', "À l'heure"), ('per_visit', 'À la visite'),
                    ('per_month', 'Au mois'), ('per_year', "À l'année"),
                    ('tiered', 'Par paliers'),
                ],
                default='fixed', max_length=20, verbose_name='Modèle de tarification'),
        ),
        migrations.AddField(
            model_name='article',
            name='duration_minutes',
            field=models.IntegerField(
                blank=True, null=True,
                help_text="Durée d'intervention prévue, pour le planning",
                verbose_name='Durée estimée (minutes)'),
        ),
        migrations.AddField(
            model_name='article',
            name='tax_rate',
            field=models.DecimalField(
                decimal_places=4, default=Decimal('0.19'), max_digits=5,
                help_text='Exprimé en décimal : 0.19 pour 19 %',
                verbose_name='Taux de TVA'),
        ),
        migrations.AddField(
            model_name='article',
            name='tax_inclusive',
            field=models.BooleanField(
                default=False, help_text='Le prix de vente inclut déjà la TVA',
                verbose_name='Prix TTC'),
        ),
        migrations.AddField(
            model_name='article',
            name='is_billable',
            field=models.BooleanField(default=True, verbose_name='Facturable'),
        ),
        migrations.AddField(
            model_name='article',
            name='requires_approval',
            field=models.BooleanField(
                default=False,
                help_text='Une vente de cet article doit être approuvée avant facturation',
                verbose_name='Soumis à validation'),
        ),
        migrations.AddField(
            model_name='article',
            name='is_active',
            field=models.BooleanField(default=True, verbose_name='Actif'),
        ),
        migrations.AddConstraint(
            model_name='article',
            constraint=models.UniqueConstraint(
                condition=models.Q(('code__gt', '')),
                fields=('company', 'code'),
                name='unique_article_code_per_company'),
        ),
    ]
