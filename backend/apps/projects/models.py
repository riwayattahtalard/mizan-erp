# backend/apps/projects/models.py
"""
Projets, tâches, temps passé et taux de main-d'œuvre.

Le projet est un **contenant de rentabilité** : il agrège ce qui a été vendu
(devis, factures), ce qui a été consommé (heures, articles posés lors des
passages) et en déduit une marge réelle. Il ne remplace ni le planning ni la
facturation — il les relie.

Deux partis pris qui structurent tout le reste :

1. **Le mode de facturation est une donnée, pas une convention.** Un forfait,
   une régie et un abonnement ne se pilotent pas de la même façon : le même
   dépassement d'heures ruine le premier et enrichit le second. ``billing_mode``
   change donc le calcul du reste à facturer et la lecture de l'avancement.

2. **Les taux sont figés à la saisie.** Une ligne de temps porte le coût horaire
   qui s'appliquait ce jour-là (``cost_rate``). Augmenter les salaires en juin
   ne doit pas réécrire la marge de janvier.
"""
from datetime import date as date_cls
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q

from apps.core.models import TimeStampedModel
from apps.core.money import to_millime


class Project(TimeStampedModel):
    """Chantier, mission ou contrat suivi en rentabilité."""

    BILLING_MODES = [
        ('fixed', 'Forfait'),
        ('time_materials', 'Régie (temps passé)'),
        ('retainer', 'Abonnement / contrat'),
        ('internal', 'Interne (non facturable)'),
    ]
    STATUS_CHOICES = [
        ('draft', 'Brouillon'),
        ('active', 'En cours'),
        ('on_hold', 'En pause'),
        ('done', 'Terminé'),
        ('cancelled', 'Annulé'),
    ]

    company = models.ForeignKey(
        'companies.Company', on_delete=models.CASCADE, related_name='projects',
    )
    code = models.CharField(
        max_length=30, blank=True,
        help_text="Référence interne. Générée si laissée vide.",
    )
    name = models.CharField(max_length=255)
    description = models.TextField(blank=True)

    # Un projet interne (formation, R&D, entretien du matériel) n'a pas de
    # client : ses heures pèsent sur les coûts sans produire de revenu.
    client = models.ForeignKey(
        'contacts.Contact', on_delete=models.PROTECT, null=True, blank=True,
        related_name='projects',
    )
    site = models.ForeignKey(
        'sites.Site', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='projects',
    )
    manager = models.ForeignKey(
        'users.User', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='managed_projects',
    )

    billing_mode = models.CharField(max_length=20, choices=BILLING_MODES, default='fixed')
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='active', db_index=True)

    start_date = models.DateField(null=True, blank=True)
    end_date = models.DateField(null=True, blank=True, help_text="Échéance prévue")
    closed_at = models.DateField(null=True, blank=True, help_text="Clôture réelle")

    # Montant vendu (forfait) ou enveloppe maximale estimée (régie), HT.
    budget_amount = models.DecimalField(max_digits=15, decimal_places=3, default=0)
    budget_hours = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    # Seuil de vigilance en % du budget. 0 = pas d'alerte.
    alert_threshold_pct = models.PositiveSmallIntegerField(default=80)

    # Taux de facturation en régie. Vide : on retombe sur le taux de l'agent.
    hourly_rate = models.DecimalField(
        max_digits=10, decimal_places=3, null=True, blank=True,
        help_text="Prix de vente horaire en régie",
    )

    color = models.CharField(max_length=20, blank=True, help_text="Couleur d'affichage (planning, carte)")
    tags = models.JSONField(default=list, blank=True)

    created_by = models.ForeignKey(
        'users.User', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='created_projects',
    )

    class Meta:
        db_table = 'projects'
        ordering = ['-start_date', '-id']
        indexes = [
            models.Index(fields=['company', 'status']),
            models.Index(fields=['company', 'client']),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=['company', 'code'], name='unique_project_code_per_company',
                condition=~Q(code=''),
            ),
        ]

    def __str__(self):
        return f"{self.code} — {self.name}" if self.code else self.name

    @property
    def is_billable(self):
        return self.billing_mode != 'internal'

    @property
    def is_open(self):
        return self.status in ('draft', 'active', 'on_hold')

    @property
    def is_overdue(self):
        return bool(self.end_date and self.is_open and self.end_date < date_cls.today())

    def clean(self):
        super().clean()
        if self.end_date and self.start_date and self.end_date < self.start_date:
            raise ValidationError({'end_date': "L'échéance précède la date de début."})
        if self.billing_mode == 'internal' and self.client_id:
            raise ValidationError({'client': "Un projet interne n'a pas de client."})

    def save(self, *args, **kwargs):
        if not self.code:
            self.code = self._next_code()
        super().save(*args, **kwargs)

    def _next_code(self):
        """Référence lisible ``PRJ-2026-007``, unique par société.

        Une collision (deux créations simultanées) est possible en théorie ;
        la contrainte d'unicité la rattrape et l'appelant peut réessayer. On
        évite volontairement une table de séquence pour une référence qui reste
        purement interne — contrairement aux numéros de facture, elle n'a
        aucune valeur légale.
        """
        year = (self.start_date or date_cls.today()).year
        prefix = f'PRJ-{year}-'
        last = (Project.objects
                .filter(company_id=self.company_id, code__startswith=prefix)
                .order_by('-code').values_list('code', flat=True).first())
        rank = 1
        if last:
            try:
                rank = int(last.rsplit('-', 1)[1]) + 1
            except (IndexError, ValueError):
                rank = Project.objects.filter(company_id=self.company_id).count() + 1
        return f'{prefix}{rank:03d}'


class ProjectTask(TimeStampedModel):
    """Tâche ou jalon d'un projet."""

    KIND_CHOICES = [
        ('task', 'Tâche'),
        ('milestone', 'Jalon'),
    ]
    STATUS_CHOICES = [
        ('todo', 'À faire'),
        ('doing', 'En cours'),
        ('blocked', 'Bloquée'),
        ('done', 'Terminée'),
    ]

    company = models.ForeignKey(
        'companies.Company', on_delete=models.CASCADE, related_name='project_tasks',
    )
    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name='tasks')
    name = models.CharField(max_length=255)
    description = models.TextField(blank=True)
    kind = models.CharField(max_length=20, choices=KIND_CHOICES, default='task')
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='todo', db_index=True)

    assignee = models.ForeignKey(
        'users.User', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='project_tasks',
    )
    due_date = models.DateField(null=True, blank=True)
    estimated_hours = models.DecimalField(max_digits=8, decimal_places=2, default=0)

    # Une tâche non facturable (reprise, garantie, déplacement offert) consomme
    # du coût sans générer de revenu : c'est souvent là que la marge part.
    is_billable = models.BooleanField(default=True)

    position = models.PositiveIntegerField(default=0)
    done_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = 'project_tasks'
        ordering = ['position', 'id']
        indexes = [
            models.Index(fields=['project', 'status']),
            models.Index(fields=['company', 'assignee', 'status']),
        ]

    def __str__(self):
        return self.name

    @property
    def is_overdue(self):
        return bool(self.due_date and self.status != 'done' and self.due_date < date_cls.today())


class LabourRate(TimeStampedModel):
    """
    Coût et prix horaires de la main-d'œuvre, historisés.

    ``user`` vide = taux par défaut de la société, utilisé pour tout agent qui
    n'a pas de taux propre. ``effective_from`` permet de changer les taux sans
    réécrire l'historique : une ligne de temps de janvier garde le coût de
    janvier.
    """

    company = models.ForeignKey(
        'companies.Company', on_delete=models.CASCADE, related_name='labour_rates',
    )
    user = models.ForeignKey(
        'users.User', on_delete=models.CASCADE, null=True, blank=True,
        related_name='labour_rates',
    )
    effective_from = models.DateField(default=date_cls.today)

    hourly_cost = models.DecimalField(
        max_digits=10, decimal_places=3, default=0,
        help_text="Ce que l'heure coûte à l'entreprise (salaire chargé)",
    )
    hourly_price = models.DecimalField(
        max_digits=10, decimal_places=3, default=0,
        help_text="Ce que l'heure est facturée au client en régie",
    )
    label = models.CharField(max_length=120, blank=True)

    class Meta:
        db_table = 'project_labour_rates'
        ordering = ['-effective_from', '-id']
        constraints = [
            models.UniqueConstraint(
                fields=['company', 'user', 'effective_from'],
                name='unique_labour_rate_per_user_date',
            ),
            models.UniqueConstraint(
                fields=['company', 'effective_from'],
                condition=Q(user__isnull=True),
                name='unique_default_labour_rate_per_date',
            ),
        ]

    def __str__(self):
        who = self.user_id or 'défaut'
        return f"{who} — {self.hourly_cost} DT/h dès le {self.effective_from}"


class TimeEntry(TimeStampedModel):
    """
    Heures imputées à un chantier — **le temps affecté**.

    Ce n'est ni le temps payé (``hr.AttendancePunch``) ni la présence chez le
    client (``scheduling.Appointment``). Un salarié peut être payé huit heures
    et n'en imputer que cinq : les trois autres sont du temps interne.
    L'inverse — imputer plus que le temps payé — est signalé par
    ``projects.time_consistency``.
    """

    SOURCE_CHOICES = [
        ('manual', 'Saisie manuelle'),
        ('timer', 'Chronomètre'),
        ('passage', 'Passage terrain'),
    ]

    company = models.ForeignKey(
        'companies.Company', on_delete=models.CASCADE, related_name='time_entries',
    )
    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name='time_entries')
    task = models.ForeignKey(
        ProjectTask, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='time_entries',
    )
    user = models.ForeignKey('users.User', on_delete=models.CASCADE, related_name='time_entries')

    date = models.DateField(db_index=True)
    minutes = models.PositiveIntegerField(default=0)
    note = models.CharField(max_length=255, blank=True)

    is_billable = models.BooleanField(default=True)
    source = models.CharField(max_length=20, choices=SOURCE_CHOICES, default='manual')

    # Chronomètre en cours : ``started_at`` posé, ``stopped_at`` vide.
    started_at = models.DateTimeField(null=True, blank=True)
    stopped_at = models.DateTimeField(null=True, blank=True)

    # Pont avec le terrain : un passage produit au plus une ligne de temps.
    appointment = models.OneToOneField(
        'scheduling.Appointment', on_delete=models.CASCADE, null=True, blank=True,
        related_name='time_entry',
    )

    # Taux figés au moment de la saisie — voir l'en-tête du module.
    cost_rate = models.DecimalField(max_digits=10, decimal_places=3, default=0)
    billing_rate = models.DecimalField(max_digits=10, decimal_places=3, default=0)

    # Facture qui a consommé ce temps (régie). Vide = reste à facturer.
    invoice = models.ForeignKey(
        'billing.Invoice', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='time_entries',
    )

    class Meta:
        db_table = 'project_time_entries'
        ordering = ['-date', '-id']
        indexes = [
            models.Index(fields=['company', 'date']),
            models.Index(fields=['project', 'date']),
            models.Index(fields=['user', 'date']),
            models.Index(fields=['project', 'is_billable', 'invoice']),
        ]
        constraints = [
            # Un seul chronomètre à la fois par personne : deux compteurs qui
            # tournent en parallèle produisent des heures qui n'existent pas.
            models.UniqueConstraint(
                fields=['user'],
                condition=Q(started_at__isnull=False, stopped_at__isnull=True),
                name='one_running_timer_per_user',
            ),
        ]

    def __str__(self):
        return f"{self.user_id} — {self.hours} h le {self.date}"

    @property
    def is_running(self):
        return bool(self.started_at and not self.stopped_at)

    @property
    def hours(self):
        return round(self.minutes / 60, 2)

    @property
    def cost(self):
        return to_millime(self.minutes * self.cost_rate / 60)

    @property
    def billable_amount(self):
        if not self.is_billable:
            return to_millime(0)
        return to_millime(self.minutes * self.billing_rate / 60)

    def clean(self):
        super().clean()
        if self.project_id and self.task_id and self.task.project_id != self.project_id:
            raise ValidationError({'task': "La tâche n'appartient pas à ce projet."})
        if self.stopped_at and self.started_at and self.stopped_at < self.started_at:
            raise ValidationError({'stopped_at': "L'arrêt précède le démarrage."})

    def save(self, *args, **kwargs):
        # Les taux ne sont résolus qu'à la première écriture : ensuite ils font
        # partie de l'historique et ne bougent plus, même si la grille change.
        if not self.pk and not (self.cost_rate or self.billing_rate):
            from .rates import resolve_rates
            cost, price = resolve_rates(self.company_id, self.user_id, self.date)
            self.cost_rate = self.cost_rate or cost
            project_rate = self.project.hourly_rate if self.project_id else None
            self.billing_rate = self.billing_rate or (
                project_rate if project_rate is not None else price
            )
        super().save(*args, **kwargs)


# --------------------------------------------------------------------------
# Notes de frais
# --------------------------------------------------------------------------
# Sans elles, la marge d'un chantier ignore le carburant, les péages et les
# repas — soit l'essentiel de ce qui sépare une intervention rentable d'une
# autre quand le client est à 200 km.

# Catégories créées à la première utilisation. Adaptées au terrain tunisien ;
# chaque société peut ensuite les renommer, en ajouter ou les désactiver.
DEFAULT_EXPENSE_CATEGORIES = [
    # code, libellé, facturable par défaut, justificatif obligatoire, DT/km
    ('fuel', 'Carburant', True, True, 0),
    ('mileage', 'Indemnité kilométrique', True, False, '0.350'),
    ('toll', 'Péage', True, True, 0),
    ('parking', 'Parking', True, True, 0),
    ('transport', 'Transport (taxi, louage)', True, True, 0),
    ('meal', 'Repas', False, True, 0),
    ('lodging', 'Hébergement', True, True, 0),
    ('supplies', 'Petites fournitures', True, True, 0),
    ('other', 'Autre', False, True, 0),
]


class ExpenseCategory(TimeStampedModel):
    """Nature d'une dépense, et les règles qui vont avec.

    C'est ici que se règlent les usages maison : ce qui se refacture au client,
    ce qui exige un justificatif, le barème kilométrique, le plafond mensuel.
    Aucune de ces règles n'est codée en dur.
    """

    company = models.ForeignKey(
        'companies.Company', on_delete=models.CASCADE, related_name='expense_categories',
    )
    code = models.CharField(max_length=30)
    name = models.CharField(max_length=120)

    is_billable_default = models.BooleanField(
        default=True, help_text="Refacturable au client par défaut",
    )
    requires_receipt = models.BooleanField(
        default=True, help_text="Justificatif obligatoire à la soumission",
    )
    default_tax_rate = models.DecimalField(max_digits=5, decimal_places=4, default=Decimal('0.19'))

    # Barème kilométrique : quand il est renseigné, le montant se calcule à
    # partir de la distance et aucun justificatif n'a de sens.
    mileage_rate = models.DecimalField(
        max_digits=8, decimal_places=3, default=0,
        help_text="DT par kilomètre. 0 = catégorie non kilométrique.",
    )
    monthly_cap = models.DecimalField(
        max_digits=12, decimal_places=3, default=0,
        help_text="Plafond mensuel par personne. 0 = pas de plafond.",
    )
    accounting_account = models.CharField(
        max_length=20, blank=True, help_text="Compte de charge (plan SCE)",
    )

    position = models.PositiveIntegerField(default=0)
    is_active = models.BooleanField(default=True)

    class Meta:
        db_table = 'project_expense_categories'
        ordering = ['position', 'name']
        constraints = [
            models.UniqueConstraint(
                fields=['company', 'code'], name='unique_expense_category_per_company',
            ),
        ]

    def __str__(self):
        return self.name

    @property
    def is_mileage(self):
        return self.mileage_rate > 0


def ensure_expense_categories(company_id):
    """Crée le jeu de catégories par défaut si la société n'en a aucune.

    Appelé à la première consultation plutôt qu'à la création de la société :
    une société qui n'utilise jamais les notes de frais n'a pas à traîner des
    lignes de configuration qu'elle n'a pas demandées.
    """
    if ExpenseCategory.objects.filter(company_id=company_id).exists():
        return ExpenseCategory.objects.filter(company_id=company_id)

    ExpenseCategory.objects.bulk_create([
        ExpenseCategory(
            company_id=company_id, code=code, name=name,
            is_billable_default=billable, requires_receipt=receipt,
            mileage_rate=Decimal(str(rate)), position=index,
        )
        for index, (code, name, billable, receipt, rate) in enumerate(DEFAULT_EXPENSE_CATEGORIES)
    ])
    return ExpenseCategory.objects.filter(company_id=company_id)


class Expense(TimeStampedModel):
    """
    Une dépense avancée par un collaborateur.

    Cycle : brouillon → soumise → validée → remboursée (ou refusée). Seules les
    dépenses **validées** entrent dans le coût d'un projet : une note en
    attente est une demande, pas encore une charge. Celles qui attendent sont
    signalées à part, pour qu'on sache que la marge affichée est provisoire.
    """

    STATUS_CHOICES = [
        ('draft', 'Brouillon'),
        ('submitted', 'À valider'),
        ('approved', 'Validée'),
        ('rejected', 'Refusée'),
        ('reimbursed', 'Remboursée'),
    ]
    PAYMENT_CHOICES = [
        ('personal', "Avance personnelle"),
        ('company_card', "Carte de l'entreprise"),
        ('cash', "Caisse"),
    ]

    # Dépenses réellement supportées par l'entreprise, donc comptées en coût.
    COUNTED_STATUSES = ('approved', 'reimbursed')

    company = models.ForeignKey(
        'companies.Company', on_delete=models.CASCADE, related_name='expenses',
    )
    user = models.ForeignKey(
        'users.User', on_delete=models.CASCADE, related_name='expenses',
        help_text="Qui a engagé la dépense",
    )
    project = models.ForeignKey(
        Project, on_delete=models.SET_NULL, null=True, blank=True, related_name='expenses',
    )
    task = models.ForeignKey(
        ProjectTask, on_delete=models.SET_NULL, null=True, blank=True, related_name='expenses',
    )
    category = models.ForeignKey(
        ExpenseCategory, on_delete=models.PROTECT, related_name='expenses',
    )

    date = models.DateField(db_index=True)
    description = models.CharField(max_length=255, blank=True)
    merchant = models.CharField(max_length=150, blank=True, help_text="Commerçant / station")

    amount_ht = models.DecimalField(max_digits=12, decimal_places=3, default=0)
    tax_amount = models.DecimalField(max_digits=12, decimal_places=3, default=0)
    amount_ttc = models.DecimalField(max_digits=12, decimal_places=3, default=0)

    distance_km = models.DecimalField(
        max_digits=8, decimal_places=2, default=0,
        help_text="Renseigné pour une catégorie kilométrique : le montant en découle.",
    )

    payment_method = models.CharField(max_length=20, choices=PAYMENT_CHOICES, default='personal')
    receipt = models.FileField(upload_to='expense_receipts/%Y/%m/', null=True, blank=True)

    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='draft', db_index=True)
    submitted_at = models.DateTimeField(null=True, blank=True)
    reviewed_by = models.ForeignKey(
        'users.User', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='reviewed_expenses',
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)
    review_note = models.CharField(max_length=255, blank=True)

    reimbursed_at = models.DateField(null=True, blank=True)
    reimbursement_reference = models.CharField(max_length=80, blank=True)

    is_billable = models.BooleanField(default=True, help_text="Refacturable au client")
    rebilled_invoice = models.ForeignKey(
        'billing.Invoice', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='rebilled_expenses',
    )

    # Lecture automatique du justificatif : ce que la machine a cru voir, avec
    # sa confiance. Jamais appliqué sans que l'utilisateur valide — un montant
    # deviné qui part en comptabilité est pire qu'une saisie manuelle.
    ocr_data = models.JSONField(default=dict, blank=True)
    ai_suggested_category = models.ForeignKey(
        ExpenseCategory, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='suggested_for_expenses',
    )
    ai_confidence = models.FloatField(null=True, blank=True)

    class Meta:
        db_table = 'project_expenses'
        ordering = ['-date', '-id']
        indexes = [
            models.Index(fields=['company', 'status', 'date']),
            models.Index(fields=['user', 'status']),
            models.Index(fields=['project', 'status']),
        ]

    def __str__(self):
        return f"{self.category_id} {self.amount_ttc} DT le {self.date}"

    @property
    def is_editable(self):
        """Une note validée ou remboursée est figée : elle a servi à un calcul."""
        return self.status in ('draft', 'rejected')

    @property
    def cost_amount(self):
        """Ce que la dépense coûte réellement à l'entreprise.

        Une société assujettie récupère la TVA : sa charge est le HT. Une
        société non assujettie supporte la taxe, donc le TTC.
        """
        if self.company_id and not self.company.is_vat_registered:
            return to_millime(self.amount_ttc)
        return to_millime(self.amount_ht)

    def compute_amounts(self):
        """Complète les montants manquants, sans jamais écraser une saisie.

        Trois entrées possibles — distance, HT, ou TTC — et l'utilisateur n'en
        fournit qu'une seule la plupart du temps.
        """
        rate = self.category.default_tax_rate if self.category_id else Decimal('0')

        if self.category_id and self.category.is_mileage and self.distance_km:
            # L'indemnité kilométrique n'est pas soumise à TVA.
            self.amount_ttc = to_millime(self.distance_km * self.category.mileage_rate)
            self.amount_ht = self.amount_ttc
            self.tax_amount = Decimal('0.000')
            return

        if self.amount_ttc and not self.amount_ht:
            self.amount_ht = to_millime(self.amount_ttc / (1 + rate))
            self.tax_amount = to_millime(self.amount_ttc - self.amount_ht)
        elif self.amount_ht and not self.amount_ttc:
            self.tax_amount = self.tax_amount or to_millime(self.amount_ht * rate)
            self.amount_ttc = to_millime(self.amount_ht + self.tax_amount)

    def clean(self):
        super().clean()
        if self.project_id and self.task_id and self.task.project_id != self.project_id:
            raise ValidationError({'task': "La tâche n'appartient pas à ce projet."})
        if self.amount_ttc < 0 or self.amount_ht < 0:
            raise ValidationError("Un montant de dépense ne peut pas être négatif.")

    def save(self, *args, **kwargs):
        self.compute_amounts()
        super().save(*args, **kwargs)
