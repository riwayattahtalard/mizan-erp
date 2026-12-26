"""
Reprise de données : contracts.Product -> articles.Article.

Le cœur de la fusion. Deux catalogues décrivaient la même chose ; celui-ci
recopie le plus petit (les « produits », un catalogue de prestations) dans le
plus large (les « articles », qui alimentent déjà achats, stock, passages et
l'import Odoo), puis fait pointer tout ce qui référençait un produit vers
l'article correspondant.

Trois décisions, prises ici plutôt que laissées au hasard :

1. **Un produit dont le nom existe déjà en article est fusionné, pas dupliqué.**
   C'est précisément le doublon que l'opération vise à supprimer ; en créer un
   nouveau à côté irait à l'encontre du but. L'article existant est enrichi des
   champs qu'il n'avait pas (code, tarification, TVA), sans jamais écraser une
   valeur déjà renseignée.

2. **``product_type`` faisait office de catégorie.** Ses valeurs — nettoyage,
   sécurité, maintenance, conseil — décrivent une activité, pas une nature
   d'article. Elles deviennent donc des catégories d'articles, et le type
   d'article devient « service » (ou « produit stockable » pour le seul type
   qui en désignait un). L'information est conservée, à sa vraie place.

3. **Aucune ligne de facture n'est modifiée si elle référence déjà un article.**
   La colonne ``product`` des lignes de facture et de devis n'a, à ma
   connaissance, jamais été renseignée ; la reprise la traite quand même, pour
   que la migration soit correcte sur n'importe quel jeu de données.

Réversible : la migration inverse est refusée explicitement plutôt que
silencieusement incomplète — une fois les produits fusionnés dans des articles
préexistants, on ne sait plus les redécouper.
"""
from django.db import migrations

# product_type -> (type d'article, nom de catégorie ou None)
# Les libellés de catégorie sont en français : ils apparaîtront tels quels dans
# l'interface, à côté des catégories existantes.
TYPE_MAPPING = {
    'service':      ('service', None),
    'product':      ('stockable_product', None),
    'subscription': ('service', 'Abonnements'),
    'maintenance':  ('service', 'Maintenance'),
    'cleaning':     ('service', 'Nettoyage'),
    'security':     ('service', 'Sécurité'),
    'consulting':   ('service', 'Conseil'),
}

# Champs recopiés tels quels quand l'article est créé, et remplis seulement
# s'ils sont vides quand l'article existait déjà.
DIRECT_FIELDS = [
    ('code', 'code', ''),
    ('description', 'description', ''),
    ('pricing_model', 'pricing_model', 'fixed'),
    ('duration_minutes', 'duration_minutes', None),
    ('tax_rate', 'tax_rate', None),
    ('tax_inclusive', 'tax_inclusive', False),
    ('is_billable', 'is_billable', True),
    ('requires_approval', 'requires_approval', False),
    ('is_active', 'is_active', True),
]


def _category_for(Category, company_id, product, cache):
    """Catégorie d'articles correspondant au produit, créée au besoin."""
    nom = None
    if product.category_id and product.category:
        nom = product.category.name
    else:
        nom = TYPE_MAPPING.get(product.product_type, ('service', None))[1]
    if not nom:
        return None

    cle = (company_id, nom)
    if cle not in cache:
        cache[cle] = Category.objects.get_or_create(
            company_id=company_id, name=nom,
        )[0]
    return cache[cle]


def merge_products(apps, schema_editor):
    Product = apps.get_model('contracts', 'Product')
    ContractLine = apps.get_model('contracts', 'ContractLine')
    Article = apps.get_model('articles', 'Article')
    Category = apps.get_model('articles', 'Category')
    InvoiceItem = apps.get_model('billing', 'InvoiceItem')
    SalesOrderItem = apps.get_model('billing', 'SalesOrderItem')

    produit_vers_article = {}
    cache_categories = {}
    cree = fusionne = 0

    for product in Product.objects.select_related('category').iterator():
        type_article, _ = TYPE_MAPPING.get(product.product_type, ('service', None))
        categorie = _category_for(Category, product.company_id, product, cache_categories)

        # ``unique_together = (name, company)`` sur Article : un nom identique
        # dans la même société EST le même article, pas un homonyme.
        article = Article.objects.filter(
            company_id=product.company_id, name=product.name,
        ).first()

        if article is None:
            article = Article(
                company_id=product.company_id,
                name=product.name,
                article_type=type_article,
                category=categorie,
                sale_price=product.list_price,
                cost=product.cost_price,
                can_be_sold=True,
                can_be_purchased=(type_article == 'stockable_product'),
            )
            for champ_article, champ_produit, _defaut in DIRECT_FIELDS:
                setattr(article, champ_article, getattr(product, champ_produit))
            article.save()
            cree += 1
        else:
            # L'article gagne ce qui lui manque, et ne perd jamais ce qu'il a :
            # ses données viennent d'Odoo ou de la saisie courante, celles du
            # produit d'un catalogue parallèle moins utilisé.
            a_modifier = []
            for champ_article, champ_produit, defaut in DIRECT_FIELDS:
                actuel = getattr(article, champ_article)
                if actuel in (defaut, None, ''):
                    nouveau = getattr(product, champ_produit)
                    if nouveau not in (None, ''):
                        setattr(article, champ_article, nouveau)
                        a_modifier.append(champ_article)
            if article.category_id is None and categorie is not None:
                article.category = categorie
                a_modifier.append('category')
            if not article.sale_price and product.list_price:
                article.sale_price = product.list_price
                a_modifier.append('sale_price')
            if not article.cost and product.cost_price:
                article.cost = product.cost_price
                a_modifier.append('cost')
            if a_modifier:
                article.save(update_fields=a_modifier + ['updated_at'])
            fusionne += 1

        produit_vers_article[product.id] = article.id

    # ---- Report des références ------------------------------------------
    lignes_contrat = 0
    for ligne in ContractLine.objects.filter(article__isnull=True).iterator():
        cible = produit_vers_article.get(ligne.product_id)
        if cible:
            ContractLine.objects.filter(pk=ligne.pk).update(article_id=cible)
            lignes_contrat += 1

    # Les lignes de facture et de devis portaient les deux clés à la fois.
    # On ne remplit ``article`` que s'il est vide : une ligne qui référence
    # déjà un article dit la vérité, celle du produit était redondante.
    lignes_doc = 0
    for modele in (InvoiceItem, SalesOrderItem):
        for ligne in modele.objects.filter(
            product_id__isnull=False, article_id__isnull=True,
        ).iterator():
            cible = produit_vers_article.get(ligne.product_id)
            if cible:
                modele.objects.filter(pk=ligne.pk).update(article_id=cible)
                lignes_doc += 1

    print(
        f"\n  Fusion des catalogues : {cree} article(s) créé(s), "
        f"{fusionne} fusionné(s) dans un article existant ; "
        f"{lignes_contrat} ligne(s) de contrat et {lignes_doc} ligne(s) de "
        f"document repointées."
    )

    # Un produit qu'on n'a pas su rattacher laisserait une ligne de contrat
    # orpheline, que contracts/0005 refuserait de rendre obligatoire. Mieux
    # vaut échouer ici, avec la cause sous les yeux.
    orphelines = ContractLine.objects.filter(article__isnull=True).count()
    if orphelines:
        raise RuntimeError(
            f"{orphelines} ligne(s) de contrat n'ont pas pu être rattachées à "
            f"un article. Migration interrompue : la base est intacte."
        )


def refuser_retour(apps, schema_editor):
    raise RuntimeError(
        "La fusion des catalogues n'est pas réversible : les produits fusionnés "
        "dans un article préexistant ne peuvent plus en être redécoupés. "
        "Pour revenir en arrière, restaurez la sauvegarde prise avant migration."
    )


class Migration(migrations.Migration):

    dependencies = [
        ('contracts', '0003_contractline_article'),
        ('billing', '0017_salesorder_signature_token_bidx_and_more'),
    ]

    operations = [
        migrations.RunPython(merge_products, refuser_retour),
    ]
