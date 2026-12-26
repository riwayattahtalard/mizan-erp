# backend/apps/hr/models.py
"""Ressources humaines : employés, temps de travail, congés, paie.

Deux principes structurent ce module.

**Un passage n'est pas du temps de travail.** Un agent qui réalise deux
interventions de 45 minutes a travaillé sa journée : déplacements, attente,
préparation. Le temps de travail vient donc du POINTAGE (``AttendancePunch``),
jamais de ``apps.scheduling``. Les passages restent une notion commerciale, pour
la facturation ; les confondre produirait des paies fausses et illégales.

**Un employé n'est pas forcément un utilisateur.** Une femme de ménage ou un
gardien doit pouvoir être payé sans jamais ouvrir l'application. Le lien vers
``User`` est donc optionnel : il ne sert qu'à rattacher un pointage mobile ou un
accès en libre-service.

Rien n'est codé en dur côté légal : taux de cotisation, barème IRPP et régime
horaire sont des données, versionnées par date d'effet — ils changent à chaque
loi de finances.
"""
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import models

from apps.core.models import TimeStampedModel
from apps.customfields.mixins import CustomDataModel


# --------------------------------------------------------------------------- #
# Régime de travail
# --------------------------------------------------------------------------- #
class WorkSchedule(TimeStampedModel):
    """Régime horaire d'une société (40 h ou 48 h) ou d'un employé.

    La base mensuelle en découle : elle sert de dénominateur à tout calcul au
    prorata (absence non payée, entrée en cours de mois, heure supplémentaire).
    """

    company = models.ForeignKey(
        'companies.Company', on_delete=models.CASCADE, related_name='work_schedules',
    )
    name = models.CharField(max_length=100, help_text="Ex. « Bureau 40 h », « Terrain 48 h »")
    is_default = models.BooleanField(
        default=False, help_text="Régime appliqué aux employés sans régime propre",
    )

    weekly_hours = models.DecimalField(
        max_digits=5, decimal_places=2, default=Decimal('48.00'),
        help_text="Durée hebdomadaire légale du régime (40 ou 48 en Tunisie)",
    )
    days_per_week = models.PositiveSmallIntegerField(default=6)

    # Horaires théoriques : servent à mesurer retards et départs anticipés.
    start_time = models.TimeField(default='08:00')
    end_time = models.TimeField(default='17:00')
    break_minutes = models.PositiveSmallIntegerField(
        default=60, help_text="Pause déduite du temps de présence",
    )

    # Tolérance avant de compter un retard : sans elle, deux minutes de trafic
    # deviennent une retenue, ce qu'aucun employeur ne veut gérer.
    late_tolerance_minutes = models.PositiveSmallIntegerField(default=10)

    class Meta:
        db_table = 'hr_work_schedules'
        verbose_name = 'régime de travail'
        verbose_name_plural = 'régimes de travail'
        constraints = [
            models.UniqueConstraint(
                fields=['company'], condition=models.Q(is_default=True),
                name='unique_default_schedule_per_company',
            ),
        ]
        ordering = ['company', 'name']

    def __str__(self):
        return f'{self.name} ({self.weekly_hours} h)'

    @property
    def monthly_hours(self):
        """Base mensuelle : hebdomadaire × 52 / 12 (173,33 h en 40 h ; 208 h en 48 h)."""
        return (self.weekly_hours * Decimal('52') / Decimal('12')).quantize(Decimal('0.01'))

    @property
    def daily_hours(self):
        if not self.days_per_week:
            return Decimal('0')
        return (self.weekly_hours / Decimal(self.days_per_week)).quantize(Decimal('0.01'))


# --------------------------------------------------------------------------- #
# Employé
# --------------------------------------------------------------------------- #
class Employee(CustomDataModel, TimeStampedModel):
    """Fiche employé. Indépendante du compte applicatif."""

    CONTRACT_TYPES = [
        ('cdi', 'CDI — contrat à durée indéterminée'),
        ('cdd', 'CDD — contrat à durée déterminée'),
        ('sivp', "SIVP — stage d'initiation à la vie professionnelle"),
        ('karama', 'Contrat Karama'),
        ('stage', 'Stage'),
        ('interim', 'Intérim / occasionnel'),
    ]

    # Situation de famille : elle ne sert qu'au calcul de l'IRPP (chef de
    # famille et enfants à charge ouvrent droit à des déductions).
    MARITAL_STATUS = [
        ('single', 'Célibataire'),
        ('married', 'Marié(e)'),
        ('divorced', 'Divorcé(e)'),
        ('widowed', 'Veuf(ve)'),
    ]

    PAY_MODES = [
        ('monthly', 'Mensuel'),
        ('daily', 'Journalier'),
        ('hourly', 'Horaire'),
    ]

    company = models.ForeignKey(
        'companies.Company', on_delete=models.CASCADE, related_name='employees',
    )
    # Optionnel : beaucoup d'employés n'ouvriront jamais l'application. Le lien
    # sert au pointage mobile et au libre-service (congés, bulletins).
    user = models.OneToOneField(
        'users.User', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='employee_record',
        help_text="Compte applicatif, si l'employé utilise l'app",
    )

    matricule = models.CharField(max_length=20, help_text="Numéro d'employé interne")

    # --- Identité ---
    first_name = models.CharField(max_length=100)
    last_name = models.CharField(max_length=100)
    cin = models.CharField(max_length=20, blank=True, help_text="Carte d'identité nationale")
    birth_date = models.DateField(null=True, blank=True)
    gender = models.CharField(
        max_length=10, blank=True,
        choices=[('male', 'Homme'), ('female', 'Femme')],
    )
    address = models.TextField(blank=True)
    phone = models.CharField(max_length=30, blank=True)
    email = models.EmailField(blank=True)

    # --- Social ---
    cnss_number = models.CharField(
        max_length=30, blank=True, help_text="Numéro d'affiliation CNSS",
    )

    # --- Contrat ---
    contract_type = models.CharField(max_length=20, choices=CONTRACT_TYPES, default='cdi')
    job_title = models.CharField(max_length=120, blank=True, help_text="Poste occupé")
    category = models.CharField(
        max_length=60, blank=True,
        help_text="Catégorie / échelon de la convention collective, le cas échéant",
    )
    hire_date = models.DateField(help_text="Date d'embauche — base du calcul d'ancienneté")
    contract_end_date = models.DateField(
        null=True, blank=True, help_text="Fin prévue (CDD, SIVP, stage)",
    )
    trial_end_date = models.DateField(null=True, blank=True, help_text="Fin de période d'essai")

    work_schedule = models.ForeignKey(
        WorkSchedule, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='employees',
        help_text="Régime propre à cet employé ; sinon celui par défaut de la société",
    )

    # Rattachement hiérarchique. Facultatif : une structure de cinq personnes
    # n'a pas d'organigramme, et l'exiger rendrait la fiche employé pénible
    # pour ceux qui n'en ont pas l'usage. Il devient nécessaire dès qu'un
    # circuit de validation désigne « le responsable du demandeur »
    # (apps.approvals) — c'est là, et seulement là, qu'on le réclame.
    manager = models.ForeignKey(
        'self', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='subordinates', verbose_name="Responsable hiérarchique",
        help_text="Employé à qui celui-ci rend compte",
    )

    # --- Rémunération ---
    pay_mode = models.CharField(max_length=10, choices=PAY_MODES, default='monthly')
    base_salary = models.DecimalField(
        max_digits=12, decimal_places=3, default=0,
        help_text="Salaire de base brut, selon le mode de paie",
    )
    bank_rib = models.CharField(max_length=40, blank=True, help_text='RIB pour le virement')

    # --- Situation de famille (IRPP) ---
    marital_status = models.CharField(max_length=10, choices=MARITAL_STATUS, default='single')
    is_head_of_family = models.BooleanField(
        default=False, help_text="Ouvre droit à la déduction « chef de famille »",
    )
    dependent_children = models.PositiveSmallIntegerField(
        default=0, help_text="Enfants à charge — déduction IRPP dégressive",
    )
    dependent_parents = models.PositiveSmallIntegerField(
        default=0, help_text="Parents à charge",
    )

    # --- Statut ---
    is_active = models.BooleanField(default=True)
    departure_date = models.DateField(null=True, blank=True)
    departure_reason = models.CharField(max_length=200, blank=True)

    notes = models.TextField(blank=True)

    class Meta:
        db_table = 'hr_employees'
        verbose_name = 'employé'
        verbose_name_plural = 'employés'
        constraints = [
            models.UniqueConstraint(
                fields=['company', 'matricule'], name='unique_matricule_per_company',
            ),
        ]
        indexes = [
            models.Index(fields=['company', 'is_active']),
            models.Index(fields=['company', 'last_name', 'first_name']),
        ]
        ordering = ['last_name', 'first_name']

    def __str__(self):
        return f'{self.matricule} — {self.full_name}'

    def clean(self):
        if self.departure_date and self.departure_date < self.hire_date:
            raise ValidationError({'departure_date': "La sortie précède l'embauche."})
        if self.contract_end_date and self.contract_end_date < self.hire_date:
            raise ValidationError({'contract_end_date': "La fin de contrat précède l'embauche."})
        self._check_hierarchy()

    def _check_hierarchy(self):
        """Refuse les rattachements impossibles.

        Une boucle dans l'organigramme (A rend compte à B qui rend compte à A)
        ferait tourner indéfiniment la résolution du responsable dans les
        circuits de validation. On la refuse à la saisie plutôt que de s'en
        protéger à chaque parcours.
        """
        if not self.manager_id:
            return
        if self.pk and self.manager_id == self.pk:
            raise ValidationError(
                {'manager': "Un employé ne peut pas être son propre responsable."})
        if self.manager.company_id != self.company_id:
            raise ValidationError(
                {'manager': "Le responsable doit appartenir à la même société."})

        vus = {self.pk} if self.pk else set()
        courant = self.manager
        while courant is not None:
            if courant.pk in vus:
                raise ValidationError(
                    {'manager': "Ce rattachement crée une boucle dans l'organigramme."})
            vus.add(courant.pk)
            courant = courant.manager

    def chain_of_command(self, depth=10):
        """Responsables successifs, du plus proche au plus éloigné.

        Bornée en profondeur : une donnée héritée d'un import peut porter une
        boucle que ``clean`` n'a jamais eu l'occasion de refuser.
        """
        chaine, vus, courant = [], set(), self.manager
        while courant is not None and len(chaine) < depth and courant.pk not in vus:
            chaine.append(courant)
            vus.add(courant.pk)
            courant = courant.manager
        return chaine

    @property
    def full_name(self):
        return f'{self.first_name} {self.last_name}'.strip()

    @property
    def schedule(self):
        """Régime applicable : celui de l'employé, sinon le défaut de la société."""
        return self.work_schedule or WorkSchedule.objects.filter(
            company_id=self.company_id, is_default=True,
        ).first()

    def seniority_months(self, as_of=None):
        """Ancienneté en mois révolus — base de la prime d'ancienneté."""
        from datetime import date

        as_of = as_of or date.today()
        fin = min(as_of, self.departure_date) if self.departure_date else as_of
        if fin < self.hire_date:
            return 0
        mois = (fin.year - self.hire_date.year) * 12 + (fin.month - self.hire_date.month)
        if fin.day < self.hire_date.day:
            mois -= 1
        return max(mois, 0)

    def is_employed_on(self, jour):
        """L'employé est-il sous contrat à cette date ?"""
        if jour < self.hire_date:
            return False
        if self.departure_date and jour > self.departure_date:
            return False
        return True


# --------------------------------------------------------------------------- #
# Pointage
# --------------------------------------------------------------------------- #
class AttendancePunch(TimeStampedModel):
    """
    Pointage GPS d'un salarié — **le temps payé**.

    Une des trois mesures du temps, à ne jamais confondre :
      - ``hr.AttendancePunch`` (ici) : temps payé, base du bulletin de paie ;
      - ``projects.TimeEntry`` : temps affecté à un chantier, base de la
        rentabilité et de la facturation au temps ;
      - ``scheduling.Appointment`` : présence chez le client, base de la
        facturation au passage.

    Elles ne se déduisent pas l'une de l'autre et ne doivent pas s'alimenter
    entre elles. ``projects.time_consistency`` les rapproche pour signaler les
    journées contradictoires.
    """

    DIRECTIONS = [('in', 'Entrée'), ('out', 'Sortie')]
    SOURCES = [
        ('mobile', 'Application mobile'),
        ('web', 'Navigateur'),
        ('manual', 'Saisie manuelle (responsable)'),
        ('import', 'Import'),
    ]

    company = models.ForeignKey(
        'companies.Company', on_delete=models.CASCADE, related_name='attendance_punches',
    )
    employee = models.ForeignKey(
        Employee, on_delete=models.CASCADE, related_name='punches',
    )

    punched_at = models.DateTimeField(db_index=True, help_text="Horodatage du pointage")
    direction = models.CharField(max_length=3, choices=DIRECTIONS)

    # --- Géolocalisation ---
    latitude = models.DecimalField(max_digits=10, decimal_places=8, null=True, blank=True)
    longitude = models.DecimalField(max_digits=11, decimal_places=8, null=True, blank=True)
    accuracy_m = models.PositiveIntegerField(
        null=True, blank=True, help_text="Précision annoncée par le téléphone, en mètres",
    )
    # Rattachement au lieu de travail attendu, quand on peut le déterminer.
    site = models.ForeignKey(
        'sites.Site', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='attendance_punches',
    )
    distance_m = models.PositiveIntegerField(
        null=True, blank=True,
        help_text="Distance au site rattaché, en mètres — sert à repérer un pointage à distance",
    )

    source = models.CharField(max_length=10, choices=SOURCES, default='mobile')
    device = models.CharField(max_length=120, blank=True)
    note = models.CharField(max_length=200, blank=True)

    # Traçabilité des corrections.
    corrected_by = models.ForeignKey(
        'users.User', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='corrected_punches',
    )

    class Meta:
        db_table = 'hr_attendance_punches'
        verbose_name = 'pointage'
        verbose_name_plural = 'pointages'
        indexes = [
            models.Index(fields=['company', 'punched_at']),
            models.Index(fields=['employee', 'punched_at']),
        ]
        ordering = ['-punched_at']

    def __str__(self):
        return f'{self.employee_id} {self.get_direction_display()} {self.punched_at:%d/%m %H:%M}'

    @property
    def has_location(self):
        return self.latitude is not None and self.longitude is not None


class AttendanceDay(TimeStampedModel):
    """Journée de travail d'un employé, consolidée depuis ses pointages.

    Cette table existe parce que les pointages bruts ne suffisent pas : il faut
    un endroit où un responsable valide, corrige et justifie — et où la paie
    vient lire un chiffre stable.

    Le point clé, et la raison d'être du module : **les heures travaillées ne
    sont pas la somme des interventions**. Un agent qui a réalisé deux passages
    de 45 minutes mais pointé de 8 h à 17 h a travaillé sa journée, avec ses
    déplacements et ses attentes. Il est payé pour cette journée.
    ``worked_minutes`` vient donc exclusivement des pointages.
    """

    STATUSES = [
        ('present', 'Présent'),
        ('absent', 'Absent'),
        ('leave', 'Congé'),
        ('sick', 'Maladie'),
        ('holiday', 'Jour férié'),
        ('rest', 'Repos hebdomadaire'),
    ]

    company = models.ForeignKey(
        'companies.Company', on_delete=models.CASCADE, related_name='attendance_days',
    )
    employee = models.ForeignKey(
        Employee, on_delete=models.CASCADE, related_name='attendance_days',
    )
    date = models.DateField(db_index=True)

    status = models.CharField(max_length=10, choices=STATUSES, default='present')

    first_in = models.DateTimeField(null=True, blank=True)
    last_out = models.DateTimeField(null=True, blank=True)

    worked_minutes = models.PositiveIntegerField(
        default=0, help_text="Temps de présence net, pauses déduites",
    )
    late_minutes = models.PositiveIntegerField(default=0)
    early_leave_minutes = models.PositiveIntegerField(default=0)
    overtime_minutes = models.PositiveIntegerField(default=0)

    # Une journée peut être payée sans présence (congé payé, jour férié) : c'est
    # ce champ, et non les heures, que lit le bulletin de paie.
    is_paid = models.BooleanField(default=True)

    validated_by = models.ForeignKey(
        'users.User', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='validated_attendance_days',
    )
    validated_at = models.DateTimeField(null=True, blank=True)
    comment = models.CharField(max_length=250, blank=True)

    class Meta:
        db_table = 'hr_attendance_days'
        verbose_name = 'journée de travail'
        verbose_name_plural = 'journées de travail'
        constraints = [
            models.UniqueConstraint(
                fields=['employee', 'date'], name='unique_attendance_day_per_employee',
            ),
        ]
        indexes = [
            models.Index(fields=['company', 'date']),
            models.Index(fields=['employee', 'date']),
        ]
        ordering = ['-date']

    def __str__(self):
        return f'{self.employee_id} — {self.date} ({self.get_status_display()})'

    @property
    def worked_hours(self):
        return (Decimal(self.worked_minutes) / Decimal('60')).quantize(Decimal('0.01'))

    @property
    def is_validated(self):
        return self.validated_at is not None


# --------------------------------------------------------------------------- #
# Jours fériés
# --------------------------------------------------------------------------- #
class PublicHoliday(TimeStampedModel):
    """Jour férié. Ni décompté d'un congé, ni traité comme une absence.

    Les fêtes religieuses suivent le calendrier hégirien : leur date grégorienne
    change chaque année et n'est fixée qu'à l'approche. On les saisit donc au
    lieu de les calculer — une date d'Aïd devinée serait fausse une année sur
    deux.
    """

    company = models.ForeignKey(
        'companies.Company', on_delete=models.CASCADE, related_name='public_holidays',
    )
    date = models.DateField(db_index=True)
    name = models.CharField(max_length=120)
    is_paid = models.BooleanField(default=True)

    class Meta:
        db_table = 'hr_public_holidays'
        verbose_name = 'jour férié'
        verbose_name_plural = 'jours fériés'
        constraints = [
            models.UniqueConstraint(
                fields=['company', 'date'], name='unique_holiday_per_company_date',
            ),
        ]
        ordering = ['-date']

    def __str__(self):
        return f'{self.date} — {self.name}'


# --------------------------------------------------------------------------- #
# Congés
# --------------------------------------------------------------------------- #
class LeaveType(TimeStampedModel):
    """Nature d'un congé : payé ou non, avec ou sans quota, justificatif requis.

    Paramétrable par société : les conventions collectives tunisiennes diffèrent
    d'un secteur à l'autre, et un congé pour mariage n'a pas la même durée
    partout.
    """

    company = models.ForeignKey(
        'companies.Company', on_delete=models.CASCADE, related_name='leave_types',
    )
    code = models.CharField(max_length=20, help_text="Ex. « CP », « MAL », « MAT »")
    name = models.CharField(max_length=100)

    is_paid = models.BooleanField(
        default=True, help_text="La journée reste payée par l'employeur",
    )
    # Congé annuel : 1 jour ouvrable par mois travaillé (Code du travail, art. 113).
    # 0 = pas de quota (maladie, sans solde…).
    annual_quota_days = models.DecimalField(
        max_digits=5, decimal_places=1, default=0,
        help_text="Droit annuel en jours ; 0 si le congé n'est pas contingenté",
    )
    monthly_accrual_days = models.DecimalField(
        max_digits=4, decimal_places=2, default=0,
        help_text="Acquisition par mois travaillé (1,00 pour le congé annuel)",
    )

    requires_certificate = models.BooleanField(
        default=False, help_text="Certificat médical ou justificatif obligatoire",
    )
    # La CNSS verse des indemnités journalières après un délai de carence. Le
    # montant est réglé par la caisse, pas par l'employeur : la paie doit donc
    # distinguer ces journées des congés payés ordinaires.
    cnss_covered = models.BooleanField(
        default=False, help_text="Indemnisé par la CNSS (maladie, maternité)",
    )
    waiting_days = models.PositiveSmallIntegerField(
        default=0, help_text="Délai de carence avant prise en charge CNSS",
    )

    carry_over_allowed = models.BooleanField(
        default=True, help_text="Le reliquat est reportable sur l'année suivante",
    )
    counts_rest_days = models.BooleanField(
        default=False,
        help_text="Décompter aussi les repos et fériés inclus dans la période",
    )
    color = models.CharField(max_length=7, blank=True, help_text='Couleur du calendrier')
    is_active = models.BooleanField(default=True)

    class Meta:
        db_table = 'hr_leave_types'
        verbose_name = 'type de congé'
        verbose_name_plural = 'types de congé'
        constraints = [
            models.UniqueConstraint(
                fields=['company', 'code'], name='unique_leave_type_per_company',
            ),
        ]
        ordering = ['company', 'code']

    def __str__(self):
        return f'{self.code} — {self.name}'


class LeaveRequest(TimeStampedModel):
    """Demande de congé, de sa saisie à sa décision.

    Une demande approuvée écrit les journées correspondantes dans
    ``AttendanceDay`` : sans quoi l'employé apparaîtrait en absence injustifiée
    et perdrait sa paie.
    """

    STATUSES = [
        ('draft', 'Brouillon'),
        ('pending', 'En attente'),
        ('approved', 'Approuvée'),
        ('rejected', 'Refusée'),
        ('cancelled', 'Annulée'),
    ]

    company = models.ForeignKey(
        'companies.Company', on_delete=models.CASCADE, related_name='leave_requests',
    )
    employee = models.ForeignKey(
        Employee, on_delete=models.CASCADE, related_name='leave_requests',
    )
    leave_type = models.ForeignKey(
        LeaveType, on_delete=models.PROTECT, related_name='requests',
    )

    start_date = models.DateField()
    end_date = models.DateField()
    # Jours effectivement décomptés : les repos et fériés sont exclus, sauf si
    # le type de congé demande explicitement de les compter.
    days_count = models.DecimalField(max_digits=5, decimal_places=1, default=0)
    half_day_start = models.BooleanField(default=False, help_text='Départ en demi-journée')
    half_day_end = models.BooleanField(default=False, help_text='Retour en demi-journée')

    reason = models.TextField(blank=True)
    certificate = models.FileField(
        upload_to='hr/certificates/', null=True, blank=True,
        help_text='Certificat médical ou justificatif',
    )

    status = models.CharField(max_length=10, choices=STATUSES, default='pending', db_index=True)
    requested_by = models.ForeignKey(
        'users.User', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='requested_leaves',
    )
    decided_by = models.ForeignKey(
        'users.User', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='decided_leaves',
    )
    decided_at = models.DateTimeField(null=True, blank=True)
    decision_note = models.CharField(max_length=250, blank=True)

    class Meta:
        db_table = 'hr_leave_requests'
        verbose_name = 'demande de congé'
        verbose_name_plural = 'demandes de congé'
        indexes = [
            models.Index(fields=['company', 'status']),
            models.Index(fields=['employee', 'start_date']),
        ]
        ordering = ['-start_date']

    def __str__(self):
        return f'{self.employee_id} {self.leave_type_id} {self.start_date}→{self.end_date}'

    def clean(self):
        if self.end_date < self.start_date:
            raise ValidationError({'end_date': 'La fin précède le début.'})
        if self.leave_type_id and self.leave_type.requires_certificate:
            if self.status == 'approved' and not self.certificate:
                raise ValidationError(
                    {'certificate': f'Un justificatif est requis pour {self.leave_type.name}.'})

    @property
    def is_decided(self):
        return self.status in ('approved', 'rejected', 'cancelled')


class LeaveBalance(TimeStampedModel):
    """Solde d'un employé pour un type de congé et une année.

    Le solde est stocké plutôt que recalculé : il porte des décisions humaines
    (report négocié, octroi exceptionnel) qu'aucune formule ne retrouverait.
    """

    company = models.ForeignKey(
        'companies.Company', on_delete=models.CASCADE, related_name='leave_balances',
    )
    employee = models.ForeignKey(
        Employee, on_delete=models.CASCADE, related_name='leave_balances',
    )
    leave_type = models.ForeignKey(
        LeaveType, on_delete=models.CASCADE, related_name='balances',
    )
    year = models.PositiveSmallIntegerField()

    acquired_days = models.DecimalField(
        max_digits=6, decimal_places=1, default=0,
        help_text="Droits acquis sur l'année (acquisition mensuelle)",
    )
    carried_over_days = models.DecimalField(
        max_digits=6, decimal_places=1, default=0, help_text="Reliquat de l'année précédente",
    )
    taken_days = models.DecimalField(max_digits=6, decimal_places=1, default=0)
    adjustment_days = models.DecimalField(
        max_digits=6, decimal_places=1, default=0,
        help_text='Correction manuelle, positive ou négative (motif obligatoire)',
    )
    adjustment_reason = models.CharField(max_length=200, blank=True)

    class Meta:
        db_table = 'hr_leave_balances'
        verbose_name = 'solde de congé'
        verbose_name_plural = 'soldes de congé'
        constraints = [
            models.UniqueConstraint(
                fields=['employee', 'leave_type', 'year'],
                name='unique_leave_balance_per_year',
            ),
        ]
        ordering = ['-year', 'employee']

    def __str__(self):
        return f'{self.employee_id} {self.leave_type_id} {self.year} : {self.remaining_days} j'

    @property
    def remaining_days(self):
        return (self.acquired_days + self.carried_over_days
                + self.adjustment_days - self.taken_days)


# --------------------------------------------------------------------------- #
# Paramétrage légal — versionné par date d'effet
# --------------------------------------------------------------------------- #
class SocialContribution(TimeStampedModel):
    """Cotisation sociale : CNSS, accident du travail, TFP, FOPROLOS…

    Les taux sont des DONNÉES, jamais du code : ils changent à chaque loi de
    finances, et le taux d'accident du travail varie selon l'activité de la
    société. Chaque enregistrement porte sa date d'effet — un bulletin de
    janvier doit rester calculable avec les taux de janvier, même après une
    réforme intervenue en mars.
    """

    BASES = [
        ('gross', 'Salaire brut'),
        ('taxable', 'Base imposable'),
    ]

    company = models.ForeignKey(
        'companies.Company', on_delete=models.CASCADE, related_name='social_contributions',
    )
    code = models.CharField(max_length=20, help_text="Ex. « CNSS », « AT », « TFP »")
    name = models.CharField(max_length=120)

    employee_rate = models.DecimalField(
        max_digits=6, decimal_places=4, default=0,
        help_text='Part salariale, en pourcentage (9.1800 pour 9,18 %)',
    )
    employer_rate = models.DecimalField(
        max_digits=6, decimal_places=4, default=0,
        help_text='Part patronale, en pourcentage',
    )
    base = models.CharField(max_length=10, choices=BASES, default='gross')

    effective_from = models.DateField(help_text="Premier mois d'application")
    effective_to = models.DateField(
        null=True, blank=True, help_text='Vide = toujours en vigueur',
    )
    # Apparaît sur le bulletin côté salarié ? La TFP et le FOPROLOS sont des
    # charges patronales qui n'ont rien à faire dans le décompte du salarié.
    show_on_payslip = models.BooleanField(default=True)
    notes = models.CharField(max_length=200, blank=True)

    class Meta:
        db_table = 'hr_social_contributions'
        verbose_name = 'cotisation sociale'
        verbose_name_plural = 'cotisations sociales'
        indexes = [models.Index(fields=['company', 'code', 'effective_from'])]
        ordering = ['company', 'code', '-effective_from']

    def __str__(self):
        return f'{self.code} {self.employee_rate}/{self.employer_rate} % dès {self.effective_from}'

    def applies_on(self, jour):
        if jour < self.effective_from:
            return False
        return self.effective_to is None or jour <= self.effective_to


class IncomeTaxBracket(TimeStampedModel):
    """Tranche du barème IRPP, versionnée.

    Le barème est annuel et progressif : on annualise le revenu net imposable,
    on applique les tranches, puis on ramène au mois. Le stocker en base permet
    de recalculer un ancien bulletin avec le barème de son époque.
    """

    company = models.ForeignKey(
        'companies.Company', on_delete=models.CASCADE, related_name='tax_brackets',
    )
    from_amount = models.DecimalField(max_digits=12, decimal_places=3, default=0)
    to_amount = models.DecimalField(
        max_digits=12, decimal_places=3, null=True, blank=True,
        help_text='Vide = tranche supérieure ouverte',
    )
    rate = models.DecimalField(
        max_digits=6, decimal_places=4, help_text='Taux en pourcentage (26.0000 pour 26 %)',
    )
    effective_from = models.DateField()
    effective_to = models.DateField(null=True, blank=True)

    class Meta:
        db_table = 'hr_income_tax_brackets'
        verbose_name = 'tranche IRPP'
        verbose_name_plural = 'barème IRPP'
        indexes = [models.Index(fields=['company', 'effective_from'])]
        ordering = ['effective_from', 'from_amount']

    def __str__(self):
        borne = f'{self.to_amount}' if self.to_amount is not None else '∞'
        return f'{self.from_amount} → {borne} : {self.rate} %'


class PayrollSettings(TimeStampedModel):
    """Paramètres de paie propres à une société.

    Regroupe ce qui ne relève ni d'un taux de cotisation ni du barème :
    abattement pour frais professionnels, déductions familiales, majorations
    d'heures supplémentaires.
    """

    company = models.OneToOneField(
        'companies.Company', on_delete=models.CASCADE, related_name='payroll_settings',
    )

    # Abattement forfaitaire pour frais professionnels, plafonné annuellement.
    professional_expenses_rate = models.DecimalField(
        max_digits=6, decimal_places=4, default=Decimal('10.0000'),
        help_text='Abattement pour frais professionnels, en % du net social',
    )
    professional_expenses_cap = models.DecimalField(
        max_digits=12, decimal_places=3, default=Decimal('2000.000'),
        help_text='Plafond annuel de cet abattement',
    )

    # Déductions pour charges de famille, en montant ANNUEL.
    head_of_family_deduction = models.DecimalField(
        max_digits=10, decimal_places=3, default=Decimal('300.000'),
    )
    child_deduction = models.DecimalField(
        max_digits=10, decimal_places=3, default=Decimal('100.000'),
        help_text='Par enfant à charge',
    )
    max_deductible_children = models.PositiveSmallIntegerField(default=4)
    parent_deduction = models.DecimalField(
        max_digits=10, decimal_places=3, default=Decimal('450.000'),
        help_text='Par parent à charge',
    )

    # Majorations des heures supplémentaires, en pourcentage.
    overtime_rate_normal = models.DecimalField(
        max_digits=6, decimal_places=2, default=Decimal('75.00'),
        help_text='Majoration en régime 48 h',
    )
    overtime_rate_reduced = models.DecimalField(
        max_digits=6, decimal_places=2, default=Decimal('25.00'),
        help_text='Majoration des premières heures en régime < 48 h',
    )
    overtime_rate_holiday = models.DecimalField(
        max_digits=6, decimal_places=2, default=Decimal('100.00'),
        help_text='Majoration un jour de repos ou férié',
    )

    # Le pointage pilote-t-il la paie ?
    #
    # FAUX (défaut) : le salarié mensualisé est payé son mois entier, et seules
    # les journées explicitement enregistrées comme non payées (congé sans
    # solde, absence saisie par un responsable) sont retenues. C'est le cas de
    # la plupart des PME, qui veulent la paie sans imposer un pointage.
    #
    # VRAI : l'absence de pointage vaut absence. À ne cocher que si toute
    # l'entreprise pointe réellement — sinon un oubli de badge coûte une
    # journée de salaire au salarié.
    attendance_drives_pay = models.BooleanField(
        default=False,
        help_text="Décompter comme absence les journées sans pointage",
    )

    # Prime d'ancienneté : souvent fixée par convention collective.
    seniority_bonus_enabled = models.BooleanField(default=False)
    seniority_rate_per_year = models.DecimalField(
        max_digits=5, decimal_places=2, default=Decimal('1.00'),
        help_text="% du salaire de base par année d'ancienneté",
    )
    seniority_max_rate = models.DecimalField(
        max_digits=5, decimal_places=2, default=Decimal('15.00'),
    )

    class Meta:
        db_table = 'hr_payroll_settings'
        verbose_name = 'paramètres de paie'
        verbose_name_plural = 'paramètres de paie'

    def __str__(self):
        return f'Paramètres de paie — {self.company_id}'


# --------------------------------------------------------------------------- #
# Bulletin de paie
# --------------------------------------------------------------------------- #
class PayrollPeriod(TimeStampedModel):
    """Mois de paie d'une société.

    La clôture est irréversible côté bulletins : un bulletin remis à un salarié
    et déclaré à la CNSS ne se recalcule pas en silence. Corriger passe par un
    rappel sur le mois suivant, comme en comptabilité.
    """

    STATUSES = [
        ('open', 'Ouverte'),
        ('calculated', 'Calculée'),
        ('closed', 'Clôturée'),
    ]

    company = models.ForeignKey(
        'companies.Company', on_delete=models.CASCADE, related_name='payroll_periods',
    )
    year = models.PositiveSmallIntegerField()
    month = models.PositiveSmallIntegerField()
    status = models.CharField(max_length=12, choices=STATUSES, default='open')

    payment_date = models.DateField(null=True, blank=True)
    closed_at = models.DateTimeField(null=True, blank=True)
    closed_by = models.ForeignKey(
        'users.User', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='closed_payroll_periods',
    )

    class Meta:
        db_table = 'hr_payroll_periods'
        verbose_name = 'période de paie'
        verbose_name_plural = 'périodes de paie'
        constraints = [
            models.UniqueConstraint(
                fields=['company', 'year', 'month'], name='unique_payroll_period',
            ),
        ]
        ordering = ['-year', '-month']

    def __str__(self):
        return f'{self.month:02d}/{self.year}'

    @property
    def is_closed(self):
        return self.status == 'closed'

    @property
    def start_date(self):
        from datetime import date

        return date(self.year, self.month, 1)

    @property
    def end_date(self):
        from calendar import monthrange
        from datetime import date

        return date(self.year, self.month, monthrange(self.year, self.month)[1])


class Payslip(TimeStampedModel):
    """Bulletin de paie d'un employé pour un mois.

    Les montants sont FIGÉS à l'enregistrement : ils ne sont pas recalculés à
    l'affichage. Un bulletin est un document remis au salarié — il doit dire
    demain exactement ce qu'il disait le jour de sa remise, quels que soient les
    changements de taux ou de fiche employé survenus depuis.
    """

    company = models.ForeignKey(
        'companies.Company', on_delete=models.CASCADE, related_name='payslips',
    )
    period = models.ForeignKey(
        PayrollPeriod, on_delete=models.CASCADE, related_name='payslips',
    )
    employee = models.ForeignKey(
        Employee, on_delete=models.PROTECT, related_name='payslips',
    )

    number = models.CharField(max_length=30, blank=True, help_text='Numéro du bulletin')

    # --- Temps ---
    worked_days = models.DecimalField(max_digits=5, decimal_places=1, default=0)
    paid_days = models.DecimalField(
        max_digits=5, decimal_places=1, default=0,
        help_text='Jours rémunérés : présence, congés payés, fériés',
    )
    absence_days = models.DecimalField(max_digits=5, decimal_places=1, default=0)
    overtime_hours = models.DecimalField(max_digits=7, decimal_places=2, default=0)

    # --- Rémunération ---
    base_salary = models.DecimalField(max_digits=12, decimal_places=3, default=0)
    seniority_bonus = models.DecimalField(max_digits=12, decimal_places=3, default=0)
    overtime_amount = models.DecimalField(max_digits=12, decimal_places=3, default=0)
    bonuses = models.DecimalField(max_digits=12, decimal_places=3, default=0)
    benefits_in_kind = models.DecimalField(max_digits=12, decimal_places=3, default=0)
    absence_deduction = models.DecimalField(max_digits=12, decimal_places=3, default=0)
    gross_salary = models.DecimalField(max_digits=12, decimal_places=3, default=0)

    # --- Cotisations et impôt ---
    employee_contributions = models.DecimalField(max_digits=12, decimal_places=3, default=0)
    employer_contributions = models.DecimalField(max_digits=12, decimal_places=3, default=0)
    taxable_base = models.DecimalField(max_digits=12, decimal_places=3, default=0)
    income_tax = models.DecimalField(max_digits=12, decimal_places=3, default=0)

    # --- Retenues diverses ---
    advances = models.DecimalField(
        max_digits=12, decimal_places=3, default=0, help_text='Avances et acomptes',
    )
    other_deductions = models.DecimalField(max_digits=12, decimal_places=3, default=0)

    net_salary = models.DecimalField(
        max_digits=12, decimal_places=3, default=0, help_text='Net à payer',
    )
    # Coût réel pour l'employeur : brut + charges patronales.
    total_cost = models.DecimalField(max_digits=12, decimal_places=3, default=0)

    notes = models.TextField(blank=True)
    is_locked = models.BooleanField(
        default=False, help_text='Verrouillé à la clôture de la période',
    )

    class Meta:
        db_table = 'hr_payslips'
        verbose_name = 'bulletin de paie'
        verbose_name_plural = 'bulletins de paie'
        constraints = [
            models.UniqueConstraint(
                fields=['period', 'employee'], name='unique_payslip_per_period',
            ),
        ]
        indexes = [models.Index(fields=['company', 'period'])]
        ordering = ['-period__year', '-period__month', 'employee__last_name']

    def __str__(self):
        return f'Bulletin {self.employee_id} — {self.period_id}'


class PayslipLine(TimeStampedModel):
    """Ligne détaillée d'un bulletin : c'est ce que lit le salarié.

    Le détail est stocké plutôt que reconstruit : le taux appliqué le mois
    dernier doit rester lisible même si le paramétrage a changé depuis.
    """

    KINDS = [
        ('earning', 'Gain'),
        ('deduction', 'Retenue salariale'),
        ('employer', 'Charge patronale'),
        ('info', 'Information'),
    ]

    payslip = models.ForeignKey(Payslip, on_delete=models.CASCADE, related_name='lines')
    kind = models.CharField(max_length=10, choices=KINDS)
    code = models.CharField(max_length=20, blank=True)
    label = models.CharField(max_length=150)

    base = models.DecimalField(max_digits=12, decimal_places=3, null=True, blank=True)
    rate = models.DecimalField(max_digits=8, decimal_places=4, null=True, blank=True)
    quantity = models.DecimalField(max_digits=8, decimal_places=2, null=True, blank=True)
    amount = models.DecimalField(max_digits=12, decimal_places=3, default=0)

    position = models.PositiveSmallIntegerField(default=0)

    class Meta:
        db_table = 'hr_payslip_lines'
        verbose_name = 'ligne de bulletin'
        verbose_name_plural = 'lignes de bulletin'
        ordering = ['payslip', 'position', 'id']

    def __str__(self):
        return f'{self.label} : {self.amount}'


# Demandes du salarié (attestations, avances, coordonnées) : modèle séparé pour
# ne pas alourdir ce fichier, réexporté ici pour que ``hr.models`` reste le
# point d'entrée unique du module.
from apps.hr.requests import EmployeeRequest   # noqa: E402,F401
