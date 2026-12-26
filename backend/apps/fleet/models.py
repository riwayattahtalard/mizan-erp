"""
Parc automobile : ce que roule coûte, et personne ne sait combien.

Dans une entreprise de services terrain, le véhicule est le deuxième poste de
charge après les salaires — carburant, entretien, assurance, amortissement — et
c'est le seul qui n'apparaît nulle part de façon consolidée. On sait ce qu'on a
payé de carburant ce mois-ci ; on ne sait pas ce que coûte le kilomètre, ni quel
véhicule mange sa marge.

Deux échéances font perdre de l'argent quand on les oublie, et elles sont
propres au contexte tunisien : la **visite technique** et la **vignette**. La
troisième, l'assurance, est universelle mais tout aussi coûteuse à laisser
expirer — un véhicule non assuré arrêté en contrôle, c'est une journée
d'intervention perdue et une amende.

Le modèle est donc construit autour de trois choses seulement : ce que le
véhicule **est**, ce qu'il **coûte**, et ce qui **expire**.
"""
from datetime import date, timedelta
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import models

from apps.core.models import TimeStampedModel
from apps.customfields.mixins import CustomDataModel

ZERO = Decimal('0.000')

# Fenêtre d'alerte des échéances. Trente jours : assez pour prendre rendez-vous
# à la visite technique sans immobiliser le véhicule en urgence.
ALERTE_JOURS = 30


class Vehicle(CustomDataModel, TimeStampedModel):
    """Un véhicule du parc."""

    KINDS = [
        ('car', 'Voiture'),
        ('van', 'Fourgon'),
        ('truck', 'Camion'),
        ('motorcycle', 'Moto'),
        ('machine', 'Engin'),
        ('other', 'Autre'),
    ]

    STATUSES = [
        ('active', 'En service'),
        ('maintenance', 'À l\'atelier'),
        ('sold', 'Cédé'),
        ('scrapped', 'Réformé'),
    ]

    FUELS = [
        ('diesel', 'Gasoil'),
        ('petrol', 'Essence'),
        ('hybrid', 'Hybride'),
        ('electric', 'Électrique'),
        ('other', 'Autre'),
    ]

    company = models.ForeignKey(
        'companies.Company', on_delete=models.CASCADE, related_name='vehicles')

    registration = models.CharField(
        max_length=30, verbose_name="Immatriculation",
        help_text="Telle qu'elle figure sur la carte grise")
    name = models.CharField(
        max_length=100, blank=True, verbose_name="Nom d'usage",
        help_text="« Fourgon Tunis », « Camionnette 2 » — comment l'équipe l'appelle")
    kind = models.CharField(max_length=12, choices=KINDS, default='van')
    make = models.CharField(max_length=60, blank=True, verbose_name="Marque")
    model = models.CharField(max_length=60, blank=True, verbose_name="Modèle")
    year = models.PositiveSmallIntegerField(null=True, blank=True, verbose_name="Année")
    fuel = models.CharField(max_length=10, choices=FUELS, default='diesel')
    status = models.CharField(max_length=12, choices=STATUSES, default='active', db_index=True)

    # Affectation. Un véhicule sans conducteur désigné est un véhicule dont
    # personne ne signale la panne.
    assigned_to = models.ForeignKey(
        'users.User', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='vehicles', verbose_name="Affecté à")

    # Compteur courant. Mis à jour par les relevés (VehicleEvent) plutôt que
    # saisi à la main : un kilométrage qu'on corrige librement ne permet plus de
    # calculer un coût au kilomètre.
    odometer = models.PositiveIntegerField(default=0, verbose_name="Kilométrage")

    purchase_date = models.DateField(null=True, blank=True, verbose_name="Date d'achat")
    purchase_price = models.DecimalField(
        max_digits=15, decimal_places=3, null=True, blank=True,
        verbose_name="Prix d'achat")
    # Lien vers l'immobilisation : c'est elle qui porte l'amortissement, et le
    # dupliquer ici ferait diverger les deux chiffres au premier ajustement.
    fixed_asset = models.ForeignKey(
        'accounting.FixedAsset', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='vehicles', verbose_name="Immobilisation")

    # --- Les trois échéances qui coûtent cher quand on les oublie ---
    insurance_expiry = models.DateField(
        null=True, blank=True, verbose_name="Assurance jusqu'au")
    inspection_expiry = models.DateField(
        null=True, blank=True, verbose_name="Visite technique jusqu'au")
    vignette_expiry = models.DateField(
        null=True, blank=True, verbose_name="Vignette jusqu'au")

    notes = models.TextField(blank=True)

    class Meta:
        db_table = 'fleet_vehicles'
        verbose_name = 'véhicule'
        ordering = ['registration']
        constraints = [
            models.UniqueConstraint(
                fields=['company', 'registration'],
                name='fleet_unique_registration_per_company'),
        ]
        indexes = [
            models.Index(fields=['company', 'status']),
            models.Index(fields=['assigned_to']),
        ]

    def __str__(self):
        return self.name or self.registration

    @property
    def label(self):
        return f'{self.name} ({self.registration})' if self.name else self.registration

    def expiries(self, as_of=None):
        """Échéances réglementaires, avec leur état.

        Retourne toujours les trois, même vides : une échéance non renseignée
        est une information — elle veut dire « personne ne sait » et mérite
        d'apparaître, contrairement à une échéance lointaine.
        """
        jour = as_of or date.today()
        sortie = []
        for champ, libelle in (
            ('insurance_expiry', 'Assurance'),
            ('inspection_expiry', 'Visite technique'),
            ('vignette_expiry', 'Vignette'),
        ):
            echeance = getattr(self, champ)
            if echeance is None:
                etat, restant = 'unknown', None
            elif echeance < jour:
                etat, restant = 'expired', (echeance - jour).days
            elif echeance <= jour + timedelta(days=ALERTE_JOURS):
                etat, restant = 'soon', (echeance - jour).days
            else:
                etat, restant = 'ok', (echeance - jour).days
            sortie.append({
                'field': champ, 'label': libelle,
                'date': echeance, 'status': etat, 'days_left': restant,
            })
        return sortie

    @property
    def has_alert(self):
        return any(e['status'] in ('expired', 'soon') for e in self.expiries())

    def clean(self):
        if self.purchase_date and self.year and self.purchase_date.year < self.year:
            raise ValidationError(
                {'year': "L'année du modèle est postérieure à la date d'achat."})


class VehicleEvent(TimeStampedModel):
    """Tout ce qui arrive à un véhicule et qui coûte, ou qui relève le compteur.

    Un seul modèle pour le plein, la vidange, la réparation, la prime
    d'assurance et l'amende. Les séparer aurait produit cinq écrans et cinq
    façons de ne pas retrouver une dépense ; ce qui compte, c'est de pouvoir
    additionner.
    """

    KINDS = [
        ('fuel', 'Carburant'),
        ('maintenance', 'Entretien'),
        ('repair', 'Réparation'),
        ('insurance', 'Assurance'),
        ('inspection', 'Visite technique'),
        ('vignette', 'Vignette'),
        ('fine', 'Amende'),
        ('other', 'Autre'),
    ]

    # Natures qui prolongent une échéance : enregistrer la dépense doit suffire
    # à repousser la date, sinon on paie l'assurance et l'alerte reste rouge.
    RENEWALS = {
        'insurance': 'insurance_expiry',
        'inspection': 'inspection_expiry',
        'vignette': 'vignette_expiry',
    }

    company = models.ForeignKey(
        'companies.Company', on_delete=models.CASCADE, related_name='vehicle_events')
    vehicle = models.ForeignKey(
        Vehicle, on_delete=models.CASCADE, related_name='events')

    kind = models.CharField(max_length=12, choices=KINDS, default='fuel')
    date = models.DateField(default=date.today)
    amount = models.DecimalField(
        max_digits=12, decimal_places=3, default=0, verbose_name="Montant")

    # Relevé au moment de l'événement. C'est lui qui fait avancer le compteur du
    # véhicule, et c'est ce qui rend le coût kilométrique calculable.
    odometer = models.PositiveIntegerField(
        null=True, blank=True, verbose_name="Kilométrage relevé")
    # Litres, pour le carburant : sans eux, on connaît la dépense mais pas la
    # consommation, et c'est la consommation qui trahit un problème mécanique.
    liters = models.DecimalField(
        max_digits=8, decimal_places=2, null=True, blank=True, verbose_name="Litres")

    supplier = models.ForeignKey(
        'contacts.Contact', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='vehicle_events', verbose_name="Fournisseur")
    reference = models.CharField(max_length=60, blank=True, verbose_name="Référence")
    note = models.CharField(max_length=300, blank=True)

    # Le ticket de station, la facture du garage, l'avis d'amende. Une dépense
    # sans sa pièce n'est pas déductible et ne se défend pas en contrôle : la
    # photo se prend au moment du plein, pas trois mois plus tard.
    receipt = models.FileField(
        upload_to='vehicle_receipts/%Y/%m/', null=True, blank=True,
        verbose_name="Justificatif",
        help_text="Photo ou PDF du ticket, de la facture ou de l'avis",
    )

    # Nouvelle échéance, pour les natures qui en prolongent une.
    renews_until = models.DateField(
        null=True, blank=True, verbose_name="Valable jusqu'au")

    created_by = models.ForeignKey(
        'users.User', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='vehicle_events')

    class Meta:
        db_table = 'fleet_vehicle_events'
        verbose_name = 'événement véhicule'
        verbose_name_plural = 'événements véhicule'
        ordering = ['-date', '-id']
        indexes = [
            models.Index(fields=['company', 'date']),
            models.Index(fields=['vehicle', 'date']),
            models.Index(fields=['vehicle', 'kind']),
        ]

    def __str__(self):
        return f'{self.get_kind_display()} — {self.vehicle_id} — {self.amount}'

    def clean(self):
        if self.kind == 'fuel' and self.liters is not None and self.liters <= 0:
            raise ValidationError({'liters': "Un plein a un volume."})
        if self.odometer is not None and self.vehicle_id:
            # Un compteur ne recule pas. Accepter un relevé inférieur au
            # dernier connu fausserait toutes les distances calculées ensuite,
            # et l'erreur ne se verrait qu'au coût kilométrique.
            dernier = (VehicleEvent.objects
                       .filter(vehicle_id=self.vehicle_id, odometer__isnull=False)
                       .exclude(pk=self.pk)
                       .filter(date__lte=self.date)
                       .order_by('-date', '-id').first())
            if dernier and dernier.odometer and self.odometer < dernier.odometer:
                raise ValidationError({
                    'odometer': f"Relevé inférieur au dernier connu "
                                f"({dernier.odometer} km au {dernier.date})."})

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)

        maj = []
        # Le compteur du véhicule suit le relevé le plus élevé, jamais une
        # saisie isolée : un relevé antérieur ressaisi ne doit pas faire
        # reculer le kilométrage courant.
        if self.odometer and self.odometer > (self.vehicle.odometer or 0):
            self.vehicle.odometer = self.odometer
            maj.append('odometer')

        champ = self.RENEWALS.get(self.kind)
        if champ and self.renews_until:
            actuelle = getattr(self.vehicle, champ)
            if actuelle is None or self.renews_until > actuelle:
                setattr(self.vehicle, champ, self.renews_until)
                maj.append(champ)

        if maj:
            self.vehicle.save(update_fields=maj + ['updated_at'])
