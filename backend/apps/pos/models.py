"""
Point de vente : caisse de commerce et de restaurant.

Trois principes structurent ce module.

**Le ticket n'est pas une facture.** Un commerce fait deux cents tickets par
jour ; les numéroter sur la séquence légale des factures rendrait cette
séquence illisible et créerait deux cents clients « comptoir ». Les tickets
portent donc leur propre numéro, par session (``S12-0043``), et la
comptabilité reçoit **une écriture par session** — la recette du jour, comme
un journal de caisse tenu à la main. Le client qui demande une facture en
obtient une vraie, et son ticket sort alors du cumul de la session pour que
le chiffre d'affaires ne soit pas compté deux fois.

**On encaisse en TTC.** Le caissier saisit ce que le client paie, pas une base
hors taxe. Les lignes stockent donc le prix TTC et en déduisent la base et la
TVA ; l'inverse obligerait à arrondir à l'affichage et le rendu de monnaie ne
tomberait jamais juste.

**Rien ne s'efface.** Un ticket payé ne se supprime pas : il se rembourse par
un ticket inverse qui le référence, exactement comme un avoir corrige une
facture. La caisse doit pouvoir se relire le lendemain.
"""
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import models

from apps.core.models import TimeStampedModel
from apps.core.money import to_millime
from apps.customfields.mixins import CustomDataModel

ZERO = Decimal('0.000')


class Register(TimeStampedModel):
    """Une caisse physique : un comptoir, un poste, un terminal."""

    MODES = [
        ('retail', 'Commerce'),
        ('restaurant', 'Restauration'),
    ]

    company = models.ForeignKey('companies.Company', on_delete=models.CASCADE,
                                related_name='pos_registers')
    name = models.CharField(max_length=100)
    code = models.CharField(max_length=20, blank=True)
    mode = models.CharField(max_length=20, choices=MODES, default='retail')

    # Dépôt d'où sort la marchandise vendue. Vide = la vente ne touche pas au
    # stock : c'est le cas d'un restaurant qui vend des plats et non des
    # articles stockés, ou d'un point de vente de services.
    warehouse = models.ForeignKey('inventory.Warehouse', on_delete=models.PROTECT,
                                  null=True, blank=True, related_name='pos_registers')

    # Comptes de contrepartie de la recette. Vides = comptes par défaut du plan
    # (54 caisse, 532 banque) ; renseignés quand une enseigne tient une caisse
    # par magasin et veut les distinguer au grand livre.
    cash_account = models.ForeignKey('accounting.LedgerAccount', on_delete=models.SET_NULL,
                                     null=True, blank=True, related_name='pos_cash_registers')
    bank_account = models.ForeignKey('accounting.LedgerAccount', on_delete=models.SET_NULL,
                                     null=True, blank=True, related_name='pos_bank_registers')

    # Client par défaut des tickets non nominatifs. Sert quand un ticket doit
    # être transformé en facture sans que le client ait été identifié.
    default_contact = models.ForeignKey('contacts.Contact', on_delete=models.SET_NULL,
                                        null=True, blank=True, related_name='pos_registers')

    is_active = models.BooleanField(default=True)

    class Meta:
        db_table = 'pos_registers'
        ordering = ['name']
        unique_together = [('company', 'name')]

    def __str__(self):
        return self.name


class RegisterSession(TimeStampedModel):
    """
    Une journée de caisse : ouverture avec un fond, clôture avec un comptage.

    L'écart entre le compté et l'attendu n'est jamais corrigé en silence — il
    est enregistré tel quel. Une caisse qui « tombe juste » tous les jours est
    une caisse que personne ne compte.
    """

    STATUS = [
        ('open', 'Ouverte'),
        ('closed', 'Clôturée'),
    ]

    company = models.ForeignKey('companies.Company', on_delete=models.CASCADE,
                                related_name='pos_sessions')
    register = models.ForeignKey(Register, on_delete=models.PROTECT, related_name='sessions')
    number = models.PositiveIntegerField(help_text="Numéro de session (Z) de cette caisse")
    status = models.CharField(max_length=10, choices=STATUS, default='open', db_index=True)

    opened_at = models.DateTimeField(auto_now_add=True)
    opened_by = models.ForeignKey('users.User', on_delete=models.SET_NULL, null=True,
                                  related_name='pos_sessions_opened')
    opening_float = models.DecimalField(max_digits=15, decimal_places=3, default=0,
                                        help_text="Fond de caisse à l'ouverture")

    closed_at = models.DateTimeField(null=True, blank=True)
    closed_by = models.ForeignKey('users.User', on_delete=models.SET_NULL, null=True, blank=True,
                                  related_name='pos_sessions_closed')
    counted_cash = models.DecimalField(max_digits=15, decimal_places=3, null=True, blank=True,
                                       help_text="Espèces comptées à la clôture")
    # Figés à la clôture : recalculer l'attendu plus tard donnerait un autre
    # chiffre si un ticket ancien était modifié, et l'écart constaté ce soir-là
    # ne serait plus relisible.
    expected_cash = models.DecimalField(max_digits=15, decimal_places=3, null=True, blank=True)
    cash_difference = models.DecimalField(max_digits=15, decimal_places=3, null=True, blank=True)
    closing_note = models.CharField(max_length=500, blank=True)

    class Meta:
        db_table = 'pos_sessions'
        ordering = ['-opened_at']
        unique_together = [('register', 'number')]
        indexes = [models.Index(fields=['company', 'status'])]

    def __str__(self):
        return f"{self.register.name} — session {self.number}"

    @property
    def label(self):
        return f"S{self.number}"


class CashMovement(TimeStampedModel):
    """
    Entrée ou sortie d'espèces sans vente : appoint de monnaie, prélèvement,
    achat réglé du tiroir.

    Sans ce modèle, tout écart de comptage se lirait comme une erreur de
    caissier alors qu'il s'agit le plus souvent d'un retrait légitime que
    personne n'a noté.
    """

    KINDS = [
        ('in', 'Apport'),
        ('out', 'Retrait'),
    ]

    session = models.ForeignKey(RegisterSession, on_delete=models.CASCADE,
                                related_name='cash_movements')
    kind = models.CharField(max_length=5, choices=KINDS)
    amount = models.DecimalField(max_digits=15, decimal_places=3)
    reason = models.CharField(max_length=255)
    # Contrepartie comptable du mouvement. Vide, le mouvement compte dans
    # l'attendu du tiroir mais n'est pas comptabilisé : sa contrepartie — un
    # dépôt en banque, un achat réglé du tiroir — est une décision humaine que
    # la caisse ne peut pas deviner. Renseignée, l'écriture se fait au Z.
    counterpart_account = models.ForeignKey(
        'accounting.LedgerAccount', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='pos_cash_movements',
    )
    created_by = models.ForeignKey('users.User', on_delete=models.SET_NULL, null=True)

    class Meta:
        db_table = 'pos_cash_movements'
        ordering = ['created_at']

    @property
    def signed_amount(self):
        montant = to_millime(self.amount)
        return montant if self.kind == 'in' else -montant


class Floor(TimeStampedModel):
    """Salle ou zone d'un restaurant (salle, terrasse, étage)."""

    company = models.ForeignKey('companies.Company', on_delete=models.CASCADE,
                                related_name='pos_floors')
    register = models.ForeignKey(Register, on_delete=models.CASCADE, related_name='floors')
    name = models.CharField(max_length=100)
    position = models.PositiveSmallIntegerField(default=0)

    class Meta:
        db_table = 'pos_floors'
        ordering = ['position', 'name']

    def __str__(self):
        return self.name


class Table(TimeStampedModel):
    """Une table de restaurant. Son état se déduit des tickets ouverts."""

    company = models.ForeignKey('companies.Company', on_delete=models.CASCADE,
                                related_name='pos_tables')
    floor = models.ForeignKey(Floor, on_delete=models.CASCADE, related_name='tables')
    name = models.CharField(max_length=50)
    seats = models.PositiveSmallIntegerField(default=4)
    position = models.PositiveSmallIntegerField(default=0)
    is_active = models.BooleanField(default=True)

    class Meta:
        db_table = 'pos_tables'
        ordering = ['floor', 'position', 'name']
        unique_together = [('floor', 'name')]

    def __str__(self):
        return f"{self.floor.name} · {self.name}"


class Order(CustomDataModel, TimeStampedModel):
    """
    Un ticket. Ouvert, puis payé — ou remboursé par un ticket inverse.

    Le numéro est propre à la session : il se lit sur le ticket papier et se
    retrouve au Z du soir. Il ne consomme pas la séquence légale des factures,
    qui reste réservée aux vraies factures (voir l'en-tête du module).
    """

    STATUS = [
        ('open', 'En cours'),
        ('paid', 'Payé'),
        ('cancelled', 'Annulé'),
    ]

    company = models.ForeignKey('companies.Company', on_delete=models.CASCADE,
                                related_name='pos_orders')
    session = models.ForeignKey(RegisterSession, on_delete=models.PROTECT, related_name='orders')
    number = models.CharField(max_length=30, db_index=True)
    status = models.CharField(max_length=10, choices=STATUS, default='open', db_index=True)

    # Client identifié : facultatif au comptoir, utile pour une carte de
    # fidélité, une vente à crédit ou une facture demandée après coup.
    contact = models.ForeignKey('contacts.Contact', on_delete=models.SET_NULL, null=True,
                                blank=True, related_name='pos_orders')

    # Restauration
    table = models.ForeignKey(Table, on_delete=models.SET_NULL, null=True, blank=True,
                              related_name='orders')
    covers = models.PositiveSmallIntegerField(default=0, help_text="Nombre de couverts")

    # Remboursement : ticket inverse rattaché à son ticket d'origine.
    is_refund = models.BooleanField(default=False)
    refund_of = models.ForeignKey('self', on_delete=models.PROTECT, null=True, blank=True,
                                  related_name='refunds')

    # Facture émise pour ce ticket. Sa présence retire le ticket du cumul de
    # la session : la vente est déjà comptabilisée par la facture.
    invoice = models.ForeignKey('billing.Invoice', on_delete=models.SET_NULL, null=True,
                                blank=True, related_name='pos_orders')

    # Empreinte fournie par le poste de caisse. Deux envois de la même vente —
    # double appui, reprise après coupure réseau — retombent sur le même
    # ticket au lieu d'en créer deux. Un doublon de caisse est invisible à
    # l'écran et ne se découvre qu'au comptage du soir.
    client_uid = models.CharField(max_length=64, blank=True)

    total_ttc = models.DecimalField(max_digits=15, decimal_places=3, default=0)
    total_ht = models.DecimalField(max_digits=15, decimal_places=3, default=0)
    total_tax = models.DecimalField(max_digits=15, decimal_places=3, default=0)
    total_discount = models.DecimalField(max_digits=15, decimal_places=3, default=0)

    note = models.CharField(max_length=500, blank=True)
    created_by = models.ForeignKey('users.User', on_delete=models.SET_NULL, null=True,
                                   related_name='pos_orders_created')
    paid_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = 'pos_orders'
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['company', 'status']),
            models.Index(fields=['session', 'status']),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=['session', 'client_uid'], name='pos_order_uid_unique',
                condition=~models.Q(client_uid=''),
            ),
        ]

    def __str__(self):
        return self.number

    @property
    def paid_amount(self):
        return to_millime(sum((p.amount for p in self.payments.all()), ZERO))

    @property
    def due_amount(self):
        return to_millime(self.total_ttc) - self.paid_amount

    def recompute(self):
        """
        Recalcule les totaux depuis les lignes. Le TTC fait foi.

        La requête est explicite plutôt que ``self.lines.all()`` : sur un
        ticket chargé avec ``prefetch_related`` — ce que fait l'API — le cache
        renverrait les lignes d'avant l'ajout, et le ticket totaliserait zéro
        à l'écran alors que la ligne est bien en base.
        """
        lignes = list(OrderLine.objects.filter(order=self)) if self.pk else []
        self.total_ttc = to_millime(sum((l.line_ttc for l in lignes), ZERO))
        self.total_ht = to_millime(sum((l.line_ht for l in lignes), ZERO))
        self.total_tax = to_millime(sum((l.tax_amount for l in lignes), ZERO))
        self.total_discount = to_millime(sum((l.discount_amount for l in lignes), ZERO))
        return self


class OrderLine(TimeStampedModel):
    """
    Une ligne de ticket, saisie en TTC.

    Le libellé et le taux sont recopiés à la vente : changer le prix d'un
    article demain ne doit pas réécrire les tickets d'hier.
    """

    COURSES = [
        ('', '—'),
        ('starter', 'Entrée'),
        ('main', 'Plat'),
        ('dessert', 'Dessert'),
        ('drink', 'Boisson'),
    ]

    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name='lines')
    article = models.ForeignKey('articles.Article', on_delete=models.PROTECT,
                                null=True, blank=True, related_name='pos_lines')
    label = models.CharField(max_length=255)
    quantity = models.DecimalField(max_digits=15, decimal_places=3, default=1)
    unit_price_ttc = models.DecimalField(max_digits=15, decimal_places=3, default=0)
    discount_percent = models.DecimalField(max_digits=5, decimal_places=2, default=0)
    tax_rate = models.DecimalField(max_digits=5, decimal_places=4, default=0,
                                   help_text="Taux de TVA en décimal (0.19)")

    line_ttc = models.DecimalField(max_digits=15, decimal_places=3, default=0)
    line_ht = models.DecimalField(max_digits=15, decimal_places=3, default=0)
    tax_amount = models.DecimalField(max_digits=15, decimal_places=3, default=0)
    discount_amount = models.DecimalField(max_digits=15, decimal_places=3, default=0)

    # Restauration : service et envoi en cuisine.
    course = models.CharField(max_length=10, choices=COURSES, blank=True, default='')
    note = models.CharField(max_length=255, blank=True, help_text="Sans oignons, cuisson…")
    sent_at = models.DateTimeField(null=True, blank=True, help_text="Envoi en cuisine")

    class Meta:
        db_table = 'pos_order_lines'
        ordering = ['id']

    def __str__(self):
        return f"{self.quantity} × {self.label}"

    def compute(self):
        """Répartit le TTC en base et taxe. Le TTC saisi reste intact."""
        brut = to_millime(Decimal(self.quantity or 0) * Decimal(self.unit_price_ttc or 0))
        remise = to_millime(brut * Decimal(self.discount_percent or 0) / Decimal('100'))
        ttc = brut - remise
        taux = Decimal(self.tax_rate or 0)
        ht = to_millime(ttc / (Decimal('1') + taux)) if taux else ttc
        self.discount_amount = remise
        self.line_ttc = ttc
        self.line_ht = ht
        self.tax_amount = ttc - ht
        return self

    def save(self, *args, **kwargs):
        self.compute()
        super().save(*args, **kwargs)


class OrderPayment(TimeStampedModel):
    """
    Un règlement sur un ticket. Un ticket peut en porter plusieurs : c'est le
    cas courant du « la moitié en carte, le reste en espèces ».
    """

    METHODS = [
        ('cash', 'Espèces'),
        ('card', 'Carte bancaire'),
        ('check', 'Chèque'),
        ('transfer', 'Virement'),
        ('voucher', 'Bon / ticket restaurant'),
        ('credit', 'À crédit (compte client)'),
    ]

    # Modes qui alimentent le tiroir-caisse, et donc le comptage du soir.
    CASH_METHODS = ('cash',)

    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name='payments')
    method = models.CharField(max_length=15, choices=METHODS, default='cash')
    amount = models.DecimalField(max_digits=15, decimal_places=3)
    # Espèces uniquement : ce que le client a tendu, pour afficher le rendu.
    # Le tiroir n'encaisse que ``amount`` — la monnaie rendue en ressort.
    tendered = models.DecimalField(max_digits=15, decimal_places=3, null=True, blank=True)
    reference = models.CharField(max_length=100, blank=True)
    created_by = models.ForeignKey('users.User', on_delete=models.SET_NULL, null=True)

    class Meta:
        db_table = 'pos_order_payments'
        ordering = ['id']

    def __str__(self):
        return f"{self.get_method_display()} {self.amount}"

    @property
    def change(self):
        if self.method not in self.CASH_METHODS or self.tendered is None:
            return ZERO
        return max(to_millime(self.tendered) - to_millime(self.amount), ZERO)

    def clean(self):
        # Un remboursement sort de l'argent : son montant est négatif, comme
        # les lignes du ticket inverse. Contraindre les règlements au positif
        # obligerait à traiter les remboursements à part partout où l'on
        # additionne — au comptage du soir, au Z, au grand livre.
        if to_millime(self.amount) == ZERO:
            raise ValidationError("Le montant d'un règlement ne peut pas être nul.")
