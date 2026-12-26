from django.db import models
from django.core.validators import MinValueValidator
from decimal import Decimal
from apps.core.models import TimeStampedModel
from apps.companies.models import Company
from apps.customfields.mixins import CustomDataModel


class Unit(TimeStampedModel):
    """
    Table Unité: Unité de mesure (texte), Catégorie (texte), Type (texte)
    """
    name = models.CharField(max_length=100, verbose_name="Unité de mesure")
    category = models.CharField(max_length=100, verbose_name="Catégorie")
    type = models.CharField(max_length=100, verbose_name="Type")
    company = models.ForeignKey(Company, on_delete=models.CASCADE, related_name='units')

    class Meta:
        verbose_name = "Unité de mesure"
        verbose_name_plural = "Unités de mesure"
        unique_together = ['name', 'company']

    def __str__(self):
        return f"{self.name} ({self.category})"


class Category(TimeStampedModel):
    """
    Table Catégorie: Articles categories with parent-child relationships
    """
    REMOVAL_STRATEGIES = [
        ('FIFO', 'FIFO - Premier entré, premier sorti'),
        ('LIFO', 'LIFO - Dernier entré, premier sorti'),
    ]

    COSTING_METHODS = [
        ('standard', 'Standard'),
        ('fifo', 'FIFO'),
        ('avco', 'AVCO - Coût moyen pondéré'),
    ]

    INVENTORY_VALUATION = [
        ('manual', 'Manuel'),
        ('automated', 'Automatisé'),
    ]

    name = models.CharField(max_length=200, verbose_name="Nom de la catégorie")
    parent_category = models.ForeignKey(
        'self', 
        on_delete=models.CASCADE, 
        null=True, 
        blank=True,
        related_name='subcategories',
        verbose_name="Catégorie mère"
    )
    force_removal_strategy = models.CharField(
        max_length=4, 
        choices=REMOVAL_STRATEGIES, 
        default='FIFO',
        verbose_name="Forcer la stratégie d'enlèvement"
    )
    costing_method = models.CharField(
        max_length=10, 
        choices=COSTING_METHODS, 
        default='standard',
        verbose_name="Méthode de coût"
    )
    inventory_valuation = models.CharField(
        max_length=10, 
        choices=INVENTORY_VALUATION, 
        default='manual',
        verbose_name="Valorisation de l'inventaire"
    )
    
    # Comptes comptables
    income_account = models.ForeignKey(
        'accounting.LedgerAccount', 
        on_delete=models.SET_NULL, 
        null=True, 
        blank=True,
        related_name='income_categories',
        verbose_name="Compte de revenus"
    )
    expense_account = models.ForeignKey(
        'accounting.LedgerAccount', 
        on_delete=models.SET_NULL, 
        null=True, 
        blank=True,
        related_name='expense_categories',
        verbose_name="Compte de dépenses"
    )
    stock_input_account = models.ForeignKey(
        'accounting.LedgerAccount', 
        on_delete=models.SET_NULL, 
        null=True, 
        blank=True,
        related_name='stock_input_categories',
        verbose_name="Compte d'entrée en stock"
    )
    stock_output_account = models.ForeignKey(
        'accounting.LedgerAccount', 
        on_delete=models.SET_NULL, 
        null=True, 
        blank=True,
        related_name='stock_output_categories',
        verbose_name="Compte de sortie de stock"
    )
    stock_valuation_account = models.ForeignKey(
        'accounting.LedgerAccount', 
        on_delete=models.SET_NULL, 
        null=True, 
        blank=True,
        related_name='stock_valuation_categories',
        verbose_name="Compte de valorisation de stock"
    )
    
    company = models.ForeignKey(Company, on_delete=models.CASCADE, related_name='article_categories')

    class Meta:
        verbose_name = "Catégorie d'articles"
        verbose_name_plural = "Catégories d'articles"
        unique_together = ['name', 'company']

    def __str__(self):
        if self.parent_category:
            return f"{self.parent_category.name} / {self.name}"
        return self.name

    def get_full_path(self):
        """Return the full category path"""
        path = [self.name]
        parent = self.parent_category
        while parent:
            path.insert(0, parent.name)
            parent = parent.parent_category
        return " / ".join(path)


class Article(CustomDataModel, TimeStampedModel):
    """
    Articles model with all required fields and relationships
    """
    ARTICLE_TYPES = [
        ('consumable', 'Consommable'),
        ('stockable_product', 'Produit stockable'),
        ('service', 'Service'),
    ]

    # Modèles de tarification, repris de l'ancien catalogue « Produits » lors
    # de sa fusion dans les articles : un contrat d'entretien se facture au
    # mois, une intervention à la visite, un dépannage à l'heure.
    PRICING_MODELS = [
        ('fixed', 'Prix fixe'),
        ('per_unit', 'À l\'unité'),
        ('per_hour', 'À l\'heure'),
        ('per_visit', 'À la visite'),
        ('per_month', 'Au mois'),
        ('per_year', 'À l\'année'),
        ('tiered', 'Par paliers'),
    ]

    # Basic Information
    name = models.CharField(max_length=200, verbose_name="Nom de l'article")
    code = models.CharField(
        max_length=50, blank=True, verbose_name="Code",
        help_text="Référence interne, unique dans la société quand elle est renseignée")
    description = models.TextField(blank=True, verbose_name="Description")
    article_type = models.CharField(
        max_length=20, 
        choices=ARTICLE_TYPES,
        verbose_name="Type d'article"
    )
    category = models.ForeignKey(
        Category, 
        on_delete=models.SET_NULL, 
        null=True, 
        blank=True,
        related_name='articles',
        verbose_name="Catégorie"
    )
    
    # Sales and Purchase Options
    can_be_sold = models.BooleanField(default=True, verbose_name="Peut être vendu")
    can_be_purchased = models.BooleanField(default=True, verbose_name="Peut être acheté")
    
    # Pricing
    min_stock_level = models.DecimalField(
        max_digits=15, decimal_places=3, null=True, blank=True,
        verbose_name="Seuil de stock minimum",
        help_text="Alerte stock bas quand la quantité passe sous ce seuil")
    sale_price = models.DecimalField(
        max_digits=15,
        decimal_places=3,  # millimes : 8,122 DT ne doit pas devenir 8,12
        default=Decimal('0.000'),
        validators=[MinValueValidator(Decimal('0.00'))],
        verbose_name="Prix de vente"
    )
    cost = models.DecimalField(
        max_digits=15,
        decimal_places=3,  # millimes : 8,122 DT ne doit pas devenir 8,12
        default=Decimal('0.000'),
        validators=[MinValueValidator(Decimal('0.00'))],
        verbose_name="Coût"
    )
    
    # Product Identification
    barcode = models.CharField(max_length=100, blank=True, verbose_name="Code barre")
    
    # Units of Measure
    unit_of_measure = models.ForeignKey(
        Unit, 
        on_delete=models.SET_NULL, 
        null=True, 
        blank=True,
        related_name='articles_uom',
        verbose_name="Unité de mesure"
    )
    purchase_unit_of_measure = models.ForeignKey(
        Unit, 
        on_delete=models.SET_NULL, 
        null=True, 
        blank=True,
        related_name='articles_purchase_uom',
        verbose_name="Unité de mesure d'achat"
    )
    
    # ---- Prestation de service (ex-catalogue « Produits ») ----------------
    # Ces champs viennent de contracts.Product, fusionné ici : deux catalogues
    # décrivaient la même chose, et une ligne de facture pouvait pointer vers
    # les deux à la fois.
    pricing_model = models.CharField(
        max_length=20, choices=PRICING_MODELS, default='fixed',
        verbose_name="Modèle de tarification")
    duration_minutes = models.IntegerField(
        null=True, blank=True, verbose_name="Durée estimée (minutes)",
        help_text="Durée d'intervention prévue, pour le planning")
    tax_rate = models.DecimalField(
        max_digits=5, decimal_places=4, default=Decimal('0.19'),
        verbose_name="Taux de TVA",
        help_text="Exprimé en décimal : 0.19 pour 19 %")
    tax_inclusive = models.BooleanField(
        default=False, verbose_name="Prix TTC",
        help_text="Le prix de vente inclut déjà la TVA")
    is_billable = models.BooleanField(default=True, verbose_name="Facturable")
    requires_approval = models.BooleanField(
        default=False, verbose_name="Soumis à validation",
        help_text="Une vente de cet article doit être approuvée avant facturation")
    is_active = models.BooleanField(default=True, verbose_name="Actif")

    # Company relation
    company = models.ForeignKey(Company, on_delete=models.CASCADE, related_name='articles')

    class Meta:
        verbose_name = "Article"
        verbose_name_plural = "Articles"
        unique_together = ['name', 'company']
        ordering = ['name']
        constraints = [
            # Le code reste facultatif — 300 articles importés d'Odoo n'en ont
            # pas — mais deux articles de la même société ne peuvent pas
            # partager le même code non vide.
            models.UniqueConstraint(
                fields=['company', 'code'],
                condition=models.Q(code__gt=''),
                name='unique_article_code_per_company',
            ),
        ]

    def __str__(self):
        return f"{self.name} ({self.get_article_type_display()})"

    @property
    def profit_margin(self):
        """Calculate profit margin if both sale price and cost are set"""
        if self.cost > 0:
            return ((self.sale_price - self.cost) / self.cost) * 100
        return 0

    @property
    def profit_amount(self):
        """Calculate profit amount"""
        return self.sale_price - self.cost

    # ---- Prix et TVA (repris de contracts.Product) ------------------------
    # ``sale_price`` peut être saisi TTC ou HT selon ``tax_inclusive`` : ces
    # trois méthodes évitent que chaque appelant refasse le calcul, et se
    # trompe une fois sur deux de sens de division.

    def get_net_price(self):
        """Prix hors taxe, quel que soit le mode de saisie."""
        if self.tax_inclusive:
            return self.sale_price / (Decimal('1') + self.tax_rate)
        return self.sale_price

    def get_tax_amount(self):
        """Montant de TVA correspondant au prix de vente."""
        return self.get_net_price() * self.tax_rate

    def get_gross_price(self):
        """Prix toutes taxes comprises."""
        if self.tax_inclusive:
            return self.sale_price
        return self.sale_price * (Decimal('1') + self.tax_rate)
