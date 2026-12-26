"""
Circuits de validation, applicables à n'importe quel document.

Trois idées gouvernent ce modèle.

**Aucune politique = aucun frottement.** Une société qui n'a défini aucune
politique ne voit jamais rien : ``engine.submit`` renvoie ``None`` et le
document suit son cours immédiat. C'est ce qui permet à la même base de code de
servir un artisan seul et un groupe à circuits multiples, sans version allégée
ni option à décocher.

**Le circuit vit à côté du document, pas dedans.** Aucun champ n'est ajouté aux
bons de commande ou aux congés : la demande de validation les référence par clé
générique. Un document devient validable — ou cesse de l'être — sans migration
du modèle métier.

**Une décision prise reste lisible.** Montant et libellé sont figés au moment de
la demande. Un bon de commande modifié après coup ne réécrit pas ce que le
directeur a réellement approuvé.
"""
from django.contrib.contenttypes.fields import GenericForeignKey
from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import ValidationError
from django.db import models

from apps.core.models import TimeStampedModel


class ApprovalPolicy(TimeStampedModel):
    """Règle qui décide *si* un document doit être validé, et par qui.

    Plusieurs politiques peuvent viser le même type de document — typiquement
    une par tranche de montant. La première qui correspond, dans l'ordre de
    priorité décroissante, l'emporte : une politique « au-delà de 50 000 DT »
    doit pouvoir passer devant la politique générale « tout achat ».
    """

    company = models.ForeignKey(
        'companies.Company', on_delete=models.CASCADE, related_name='approval_policies')

    # Clé du registre (apps.approvals.registry). Volontairement non contrainte
    # à des choices figés : le jeu de documents validables évolue avec les
    # applications installées, pas avec une migration de ce modèle.
    document_type = models.CharField(
        max_length=60, db_index=True, verbose_name="Type de document")
    name = models.CharField(max_length=120, verbose_name="Libellé")
    is_active = models.BooleanField(default=True, verbose_name="Active")

    # Bornes de déclenchement, en dinars. Toutes deux nulles = la politique
    # s'applique quel que soit le montant.
    min_amount = models.DecimalField(
        max_digits=15, decimal_places=3, null=True, blank=True,
        verbose_name="À partir de",
        help_text="Montant à partir duquel la validation est requise (inclus)")
    max_amount = models.DecimalField(
        max_digits=15, decimal_places=3, null=True, blank=True,
        verbose_name="Jusqu'à",
        help_text="Montant au-delà duquel cette politique ne s'applique plus (exclu)")

    # Égalités simples sur les champs du document : {"supplier_id": 12}.
    # Suffisant pour « les achats de ce fournisseur » ou « les congés sans
    # solde » sans ouvrir un langage d'expressions que personne ne saura relire.
    conditions = models.JSONField(
        default=dict, blank=True, verbose_name="Conditions",
        help_text="Égalités sur les champs du document, ex. {\"leave_type_id\": 3}")

    priority = models.IntegerField(
        default=0, verbose_name="Priorité",
        help_text="La politique de plus forte priorité l'emporte en cas de recouvrement")

    class Meta:
        db_table = 'approval_policies'
        verbose_name = 'politique de validation'
        verbose_name_plural = 'politiques de validation'
        ordering = ['document_type', '-priority', 'id']
        indexes = [
            models.Index(fields=['company', 'document_type', 'is_active']),
        ]

    def __str__(self):
        return f'{self.name} ({self.document_type})'

    def clean(self):
        if (self.min_amount is not None and self.max_amount is not None
                and self.max_amount <= self.min_amount):
            raise ValidationError(
                {'max_amount': "Le plafond doit être supérieur au plancher."})

    def matches(self, obj, amount):
        """La politique s'applique-t-elle à ce document ?

        Un document sans montant (``amount`` nul) échappe aux politiques à
        seuil : appliquer « au-delà de 10 000 DT » à une demande de congé
        n'aurait pas de sens, et la traiter comme un montant zéro la ferait
        entrer dans toutes les tranches basses.
        """
        if not self.is_active:
            return False

        if self.min_amount is not None or self.max_amount is not None:
            if amount is None:
                return False
            if self.min_amount is not None and amount < self.min_amount:
                return False
            if self.max_amount is not None and amount >= self.max_amount:
                return False

        for field, expected in (self.conditions or {}).items():
            if getattr(obj, field, None) != expected:
                return False

        return True


class ApprovalStep(models.Model):
    """Une étape du circuit : qui doit se prononcer, et à quel rang.

    Trois manières de désigner l'approbateur : par rôle, nommément, ou par la
    hiérarchie du demandeur. Le mode hiérarchique s'appuie sur
    ``hr.Employee.manager`` — facultatif par nature — d'où l'approbateur de
    secours : sans lui, un employé non rattaché bloquerait sa propre demande
    sans que personne ne sache pourquoi.
    """

    APPROVER_TYPES = [
        ('role', "Tous les titulaires d'un rôle"),
        ('user', 'Une personne désignée'),
        ('manager', 'Le responsable hiérarchique du demandeur'),
    ]

    policy = models.ForeignKey(
        ApprovalPolicy, on_delete=models.CASCADE, related_name='steps')
    order = models.PositiveIntegerField(
        default=1, verbose_name="Rang",
        help_text="Les étapes se franchissent dans l'ordre croissant")
    name = models.CharField(max_length=120, blank=True, verbose_name="Libellé")

    approver_type = models.CharField(
        max_length=10, choices=APPROVER_TYPES, default='role',
        verbose_name="Approbateur")
    approver_role = models.CharField(
        max_length=20, blank=True, verbose_name="Rôle",
        help_text="Rôle dans la société, si l'approbateur est désigné par rôle")
    approver_user = models.ForeignKey(
        'users.User', on_delete=models.CASCADE, null=True, blank=True,
        related_name='approval_steps', verbose_name="Personne")

    # Mode hiérarchique : 1 = responsable direct, 2 = son propre responsable.
    # Permet le classique « au-delà de 50 000 DT, c'est le N+2 » sans créer un
    # second circuit dupliquant le premier.
    manager_level = models.PositiveSmallIntegerField(
        default=1, verbose_name="Niveau hiérarchique",
        help_text="1 = responsable direct, 2 = responsable du responsable")
    # Filet du mode hiérarchique : employé non rattaché, responsable sans compte
    # applicatif, ou parti. Vide = la demande reste en attente et le circuit
    # signale l'impasse plutôt que de la contourner en silence.
    fallback_role = models.CharField(
        max_length=20, blank=True, verbose_name="À défaut, ce rôle",
        help_text="Rôle sollicité si aucun responsable ne peut être désigné")

    # Par défaut on interdit l'auto-validation : un circuit où le demandeur
    # signe sa propre demande ne contrôle rien.
    allow_self_approval = models.BooleanField(
        default=False, verbose_name="Peut valider ses propres demandes")

    class Meta:
        db_table = 'approval_steps'
        verbose_name = 'étape de validation'
        verbose_name_plural = 'étapes de validation'
        ordering = ['policy', 'order', 'id']
        constraints = [
            models.UniqueConstraint(
                fields=['policy', 'order'], name='approval_step_unique_order'),
        ]

    def __str__(self):
        return self.name or f'Étape {self.order}'

    def clean(self):
        if self.approver_type == 'role' and not self.approver_role:
            raise ValidationError({'approver_role': "Rôle requis."})
        if self.approver_type == 'user' and not self.approver_user_id:
            raise ValidationError({'approver_user': "Personne requise."})
        if self.approver_type == 'manager' and self.manager_level < 1:
            raise ValidationError(
                {'manager_level': "Le niveau hiérarchique commence à 1."})


class ApprovalRequest(TimeStampedModel):
    """Demande de validation portant sur un document précis.

    Le document est référencé génériquement : le moteur n'a pas de clé
    étrangère vers les achats ou les congés, et n'a donc pas à les connaître.
    """

    STATES = [
        ('pending', 'En attente'),
        ('approved', 'Approuvée'),
        ('rejected', 'Refusée'),
        ('cancelled', 'Annulée'),
    ]

    company = models.ForeignKey(
        'companies.Company', on_delete=models.CASCADE, related_name='approval_requests')

    content_type = models.ForeignKey(ContentType, on_delete=models.CASCADE)
    object_id = models.PositiveIntegerField()
    target = GenericForeignKey('content_type', 'object_id')

    # Redondant avec ``content_type``, mais c'est cette clé que filtrent les
    # écrans (« mes validations d'achats ») et elle survit à la désinstallation
    # d'une application.
    document_type = models.CharField(max_length=60, db_index=True)

    # La politique peut être supprimée sans effacer l'historique des décisions.
    policy = models.ForeignKey(
        ApprovalPolicy, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='requests')

    state = models.CharField(max_length=10, choices=STATES, default='pending', db_index=True)
    current_order = models.PositiveIntegerField(
        default=0, help_text="Rang de l'étape en attente de décision")

    # Instantanés pris à la soumission : ils fixent ce qui a réellement été
    # soumis, indépendamment des modifications ultérieures du document.
    amount = models.DecimalField(max_digits=15, decimal_places=3, null=True, blank=True)
    label = models.CharField(max_length=250, blank=True)

    requested_by = models.ForeignKey(
        'users.User', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='approval_requests')
    decided_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = 'approval_requests'
        verbose_name = 'demande de validation'
        verbose_name_plural = 'demandes de validation'
        ordering = ['-created_at', '-id']
        indexes = [
            models.Index(fields=['company', 'state']),
            models.Index(fields=['company', 'document_type', 'state']),
            models.Index(fields=['content_type', 'object_id']),
        ]
        constraints = [
            # Un document ne peut avoir qu'une demande en cours : sans cette
            # contrainte, deux clics sur « soumettre » ouvrent deux circuits
            # parallèles et le document est validé deux fois.
            models.UniqueConstraint(
                fields=['content_type', 'object_id'],
                condition=models.Q(state='pending'),
                name='approval_request_one_pending_per_object'),
        ]

    def __str__(self):
        return f'{self.label or self.document_type} — {self.get_state_display()}'

    @property
    def is_open(self):
        return self.state == 'pending'

    @property
    def current_step(self):
        if not self.is_open or not self.policy_id:
            return None
        return self.policy.steps.filter(order=self.current_order).first()


class ApprovalDecision(models.Model):
    """Trace d'une prise de position sur une demande.

    Conservée étape par étape : sur un circuit à trois visas, savoir *qui* a
    approuvé au rang 2 est ce qui distingue une piste d'audit d'un simple
    statut final.
    """

    DECISIONS = [
        ('approved', 'Approuvée'),
        ('rejected', 'Refusée'),
    ]

    request = models.ForeignKey(
        ApprovalRequest, on_delete=models.CASCADE, related_name='decisions')
    step = models.ForeignKey(
        ApprovalStep, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='decisions')
    # Le rang est copié : l'étape peut être supprimée, le rang décidé ne doit
    # pas disparaître de l'historique.
    step_order = models.PositiveIntegerField(default=0)

    approver = models.ForeignKey(
        'users.User', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='approval_decisions')
    decision = models.CharField(max_length=10, choices=DECISIONS)
    comment = models.CharField(max_length=500, blank=True)
    decided_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'approval_decisions'
        verbose_name = 'décision de validation'
        verbose_name_plural = 'décisions de validation'
        ordering = ['request', 'step_order', 'id']

    def __str__(self):
        return f'{self.get_decision_display()} (rang {self.step_order})'
