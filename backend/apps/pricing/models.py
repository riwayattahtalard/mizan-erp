"""
Grilles tarifaires : à quel prix ce client achète cet article, aujourd'hui.

Un prix unique par article suffit à un artisan et à personne d'autre. Dès qu'il
y a des revendeurs, des volumes ou des remises négociées, le prix cesse d'être
une propriété de l'article pour devenir le résultat d'une **rencontre** — un
article, un client, une quantité, une date. C'est cette rencontre que ce module
calcule.

Deux principes tiennent tout le reste.

**Un prix résolu est un instantané.** La grille *propose* ; c'est la ligne de
document qui *retient*. Modifier une grille ne doit jamais réécrire une facture
émise, ni même un devis envoyé — sinon le client reçoit un prix et en paie un
autre, et la traçabilité fiscale s'effondre.

**La résolution est déterministe.** À données égales, deux appels rendent le
même prix, et l'utilisateur peut toujours savoir *pourquoi* : le plus
spécifique gagne, les égalités se départagent par priorité explicite puis par
ancienneté. Une résolution qui dépend de l'ordre d'insertion en base produit
des écarts que personne ne sait expliquer.
"""
from django.core.exceptions import ValidationError
from django.db import models

from apps.core.models import TimeStampedModel


class PriceList(TimeStampedModel):
    """Une grille : à qui elle s'applique, et quand.

    Plusieurs grilles peuvent viser le même client — une remise permanente
    « Revendeurs » et une promotion « Ramadan 2026 » qui la remplace pendant
    trois semaines. La priorité décide laquelle l'emporte ; sans elle, on
    dépendrait de l'ordre de création, qui n'a aucun sens métier.
    """

    company = models.ForeignKey(
        'companies.Company', on_delete=models.CASCADE, related_name='price_lists')
    name = models.CharField(max_length=120, verbose_name="Libellé")
    is_active = models.BooleanField(default=True, verbose_name="Active")

    # Portée. Aucun des deux renseigné = grille générale, applicable à tous.
    categories = models.ManyToManyField(
        'contacts.ContactCategory', blank=True, related_name='price_lists',
        verbose_name="Catégories de clients")
    contacts = models.ManyToManyField(
        'contacts.Contact', blank=True, related_name='price_lists',
        verbose_name="Clients désignés")

    valid_from = models.DateField(null=True, blank=True, verbose_name="À partir du")
    valid_to = models.DateField(null=True, blank=True, verbose_name="Jusqu'au")

    priority = models.IntegerField(
        default=0, verbose_name="Priorité",
        help_text="La grille de plus forte priorité l'emporte en cas de recouvrement")

    # Plancher de marge : refuse un prix qui passerait sous le coût majoré de ce
    # pourcentage. C'est le garde-fou qui distingue une remise commerciale d'une
    # vente à perte — et il vaut mieux le poser sur la grille que compter sur la
    # vigilance du commercial en fin de trimestre.
    min_margin_percent = models.DecimalField(
        max_digits=5, decimal_places=2, null=True, blank=True,
        verbose_name="Marge minimale (%)",
        help_text="Vide = aucun plancher. Sinon, un prix sous le coût majoré est refusé.")

    class Meta:
        db_table = 'price_lists'
        verbose_name = 'grille tarifaire'
        verbose_name_plural = 'grilles tarifaires'
        ordering = ['-priority', 'name']
        indexes = [
            models.Index(fields=['company', 'is_active']),
        ]

    def __str__(self):
        return self.name

    def clean(self):
        if self.valid_from and self.valid_to and self.valid_to < self.valid_from:
            raise ValidationError(
                {'valid_to': "La fin de validité précède le début."})

    def applies_on(self, day):
        if self.valid_from and day < self.valid_from:
            return False
        if self.valid_to and day > self.valid_to:
            return False
        return True


class PriceRule(TimeStampedModel):
    """Une ligne de grille : ce qu'elle fait au prix, et sur quoi.

    Trois manières de fixer un prix, parce que les trois se rencontrent en
    pratique et qu'aucune ne remplace les autres : un tarif négocié en dur, une
    remise en pourcentage sur le prix catalogue, ou une marge appliquée au coût
    d'achat (le réflexe du négoce, où le prix suit le fournisseur).
    """

    MODES = [
        ('fixed', 'Prix fixe'),
        ('discount', 'Remise sur le prix catalogue (%)'),
        ('margin', "Marge sur le coût d'achat (%)"),
    ]

    price_list = models.ForeignKey(
        PriceList, on_delete=models.CASCADE, related_name='rules')

    # Portée décroissante : un article précis, sinon toute une catégorie,
    # sinon tout le catalogue.
    article = models.ForeignKey(
        'articles.Article', on_delete=models.CASCADE, null=True, blank=True,
        related_name='price_rules', verbose_name="Article")
    category = models.ForeignKey(
        'articles.Category', on_delete=models.CASCADE, null=True, blank=True,
        related_name='price_rules', verbose_name="Catégorie d'articles")

    min_quantity = models.DecimalField(
        max_digits=10, decimal_places=3, default=0,
        verbose_name="À partir de la quantité",
        help_text="0 = quelle que soit la quantité")

    mode = models.CharField(max_length=10, choices=MODES, default='fixed')
    value = models.DecimalField(
        max_digits=12, decimal_places=3, default=0, verbose_name="Valeur",
        help_text="Prix en dinars, ou pourcentage selon le mode")

    class Meta:
        db_table = 'price_rules'
        verbose_name = 'règle de prix'
        verbose_name_plural = 'règles de prix'
        # La spécificité décroissante est encodée dans l'ordre : article précis
        # d'abord, puis catégorie, puis règle générale ; à égalité, la tranche
        # de quantité la plus haute l'emporte.
        ordering = ['-min_quantity', 'id']
        indexes = [
            models.Index(fields=['price_list', 'article']),
            models.Index(fields=['price_list', 'category']),
        ]

    def __str__(self):
        cible = self.article_id or self.category_id or 'tout le catalogue'
        return f'{cible} — {self.get_mode_display()} {self.value}'

    def clean(self):
        if self.article_id and self.category_id:
            raise ValidationError(
                {'category': "Une règle vise un article ou une catégorie, pas les deux."})
        if self.mode in ('discount', 'margin') and not (0 <= self.value <= 100):
            raise ValidationError(
                {'value': "Un pourcentage se situe entre 0 et 100."})
        if self.mode == 'fixed' and self.value < 0:
            raise ValidationError({'value': "Un prix ne peut pas être négatif."})

    @property
    def specificity(self):
        """Plus le nombre est haut, plus la règle est précise.

        Sert à départager deux règles d'une même grille : « cet article pour ce
        client » doit toujours battre « toute la catégorie ».
        """
        if self.article_id:
            return 3
        if self.category_id:
            return 2
        return 1
