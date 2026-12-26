"""
Inventaires physiques : confronter ce que dit la base à ce qu'il y a en rayon.

Le stock théorique dérive toujours. Casse non saisie, prélèvement d'un
technicien pressé, erreur de réception : au bout d'un an, l'écart se compte en
milliers de dinars et personne ne sait d'où il vient. L'inventaire est le seul
moment où l'on remet les deux chiffres face à face.

Trois exigences, apprises des inventaires qui se passent mal.

**Le comptage se fait à l'aveugle.** La quantité théorique n'est pas montrée à
celui qui compte : la voir, c'est la recopier. C'est l'unique raison d'être du
drapeau ``blind`` — et la différence entre un inventaire et une formalité.

**Le stock ne bouge qu'à la validation.** Tant que l'inventaire est en cours,
rien n'est écrit : un comptage abandonné en milieu de journée ne doit pas
laisser la moitié des articles ajustés.

**L'écart est une écriture, pas une correction.** Chaque ligne validée produit
un mouvement d'ajustement daté et référencé. Écraser la quantité effacerait la
trace de l'écart, c'est-à-dire l'information qu'on cherchait.
"""
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import models, transaction
from django.utils import timezone

from apps.core.models import TimeStampedModel
from apps.core.numbering import next_number

ZERO = Decimal('0')


class StockCount(TimeStampedModel):
    """Une campagne de comptage, sur tout le stock ou sur une zone."""

    STATUSES = [
        ('draft', 'En préparation'),
        ('counting', 'Comptage en cours'),
        ('validated', 'Validé'),
        ('cancelled', 'Annulé'),
    ]

    company = models.ForeignKey(
        'companies.Company', on_delete=models.CASCADE, related_name='stock_counts')
    reference = models.CharField(max_length=30, blank=True, verbose_name="Référence")
    warehouse = models.ForeignKey(
        'inventory.Warehouse', on_delete=models.PROTECT, null=True, blank=True,
        related_name='stock_counts', verbose_name="Dépôt",
        help_text="Vide = tous les dépôts")

    date = models.DateField(default=timezone.localdate, verbose_name="Date")
    status = models.CharField(max_length=10, choices=STATUSES, default='draft', db_index=True)
    notes = models.CharField(max_length=500, blank=True)

    blind = models.BooleanField(
        default=True, verbose_name="Comptage à l'aveugle",
        help_text="La quantité théorique reste masquée pendant le comptage")

    created_by = models.ForeignKey(
        'users.User', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='created_stock_counts')
    validated_by = models.ForeignKey(
        'users.User', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='validated_stock_counts')
    validated_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = 'stock_counts'
        verbose_name = 'inventaire'
        verbose_name_plural = 'inventaires'
        ordering = ['-date', '-id']
        indexes = [models.Index(fields=['company', 'status'])]

    def __str__(self):
        return self.reference or f'Inventaire #{self.pk}'

    @property
    def is_open(self):
        return self.status in ('draft', 'counting')

    def generate_reference(self):
        annee = timezone.now().year % 100
        return next_number(StockCount, 'reference', f'INV{annee:02d}/',
                           company_id=self.company_id, width=3)

    def save(self, *args, **kwargs):
        with transaction.atomic():
            if not self.reference:
                self.reference = self.generate_reference()
            super().save(*args, **kwargs)


class StockCountLine(models.Model):
    """Une ligne de comptage : un article, ce qu'on croyait, ce qu'on a trouvé."""

    count = models.ForeignKey(
        StockCount, on_delete=models.CASCADE, related_name='lines')
    article = models.ForeignKey(
        'articles.Article', on_delete=models.PROTECT, related_name='count_lines')

    # Quantité théorique figée à l'ouverture de la campagne. La recalculer à la
    # validation comparerait le comptage à un stock qui a bougé entre-temps, et
    # produirait un écart qui n'a jamais existé.
    expected_quantity = models.DecimalField(max_digits=15, decimal_places=3, default=0)
    counted_quantity = models.DecimalField(
        max_digits=15, decimal_places=3, null=True, blank=True,
        verbose_name="Quantité comptée")
    note = models.CharField(max_length=250, blank=True)

    counted_by = models.ForeignKey(
        'users.User', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='counted_lines')
    counted_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = 'stock_count_lines'
        verbose_name = "ligne d'inventaire"
        verbose_name_plural = "lignes d'inventaire"
        ordering = ['article__name', 'id']
        constraints = [
            models.UniqueConstraint(
                fields=['count', 'article'], name='stock_count_unique_article'),
        ]

    def __str__(self):
        return f'{self.article_id} — {self.counted_quantity}'

    @property
    def is_counted(self):
        return self.counted_quantity is not None

    @property
    def variance(self):
        """Écart entre le compté et le théorique. ``None`` tant qu'on n'a pas compté.

        Distinguer « pas encore compté » de « compté à zéro » est essentiel :
        un article absent du rayon et un article qu'on a oublié de compter
        appellent des gestes opposés.
        """
        if not self.is_counted:
            return None
        return self.counted_quantity - (self.expected_quantity or ZERO)


class StockCountError(Exception):
    """Opération d'inventaire irrecevable."""


def open_count(count, articles=None):
    """Fige la liste des articles et leur quantité théorique.

    Sans ce gel, la quantité de référence bougerait pendant le comptage et
    l'écart mesurerait le trafic de la journée plutôt que la réalité du rayon.
    """
    from apps.articles.models import Article
    from apps.inventory.services import stock_levels

    if count.status != 'draft':
        raise StockCountError('Cet inventaire est déjà ouvert.')

    niveaux = {
        ligne['article_id']: Decimal(str(ligne['quantity']))
        for ligne in stock_levels(count.company_id, count.warehouse_id)
    }

    if articles:
        selection = Article.objects.filter(
            company_id=count.company_id, pk__in=articles)
    else:
        # Tout le catalogue stockable, y compris les articles à zéro : un
        # article qu'on croit absent et qu'on retrouve en rayon est exactement
        # ce qu'un inventaire doit révéler.
        selection = Article.objects.filter(
            company_id=count.company_id, article_type='stockable_product')

    StockCountLine.objects.bulk_create([
        StockCountLine(count=count, article=article,
                       expected_quantity=niveaux.get(article.pk, ZERO))
        for article in selection
    ], ignore_conflicts=True)

    count.status = 'counting'
    count.save(update_fields=['status', 'updated_at'])
    return count


@transaction.atomic
def validate_count(count, user=None):
    """Écrit les ajustements et clôt la campagne.

    Seules les lignes réellement comptées produisent un mouvement. Traiter les
    lignes non comptées comme des zéros viderait le stock de tout ce que
    l'équipe n'a pas eu le temps de parcourir — la façon la plus rapide de
    détruire un inventaire.
    """
    from apps.inventory.models import StockMove

    if count.status != 'counting':
        raise StockCountError("Cet inventaire n'est pas en cours de comptage.")

    lignes = list(count.lines.select_related('article')
                  .filter(counted_quantity__isnull=False))
    if not lignes:
        raise StockCountError('Aucune ligne comptée.')

    depot = count.warehouse
    if depot is None:
        from apps.inventory.models import Warehouse

        depot = Warehouse.objects.filter(
            company_id=count.company_id, is_active=True).first()
        if depot is None:
            raise StockCountError("Aucun dépôt disponible pour écrire l'ajustement.")

    mouvements = []
    for ligne in lignes:
        ecart = ligne.variance
        if not ecart:
            continue
        mouvements.append(StockMove(
            company_id=count.company_id,
            article=ligne.article,
            warehouse=depot,
            move_type='adjust',
            # L'écart est signé : un mouvement d'ajustement négatif retire, un
            # positif ajoute. C'est la trace de la différence, pas la quantité
            # finale — écraser la quantité effacerait l'information cherchée.
            quantity=ecart,
            date=count.date,
            reference=count.reference,
            notes=(ligne.note or "Écart d'inventaire")[:500],
            created_by=user,
        ))

    StockMove.objects.bulk_create(mouvements)

    count.status = 'validated'
    count.validated_by = user
    count.validated_at = timezone.now()
    count.save(update_fields=[
        'status', 'validated_by', 'validated_at', 'updated_at'])
    return len(mouvements)
