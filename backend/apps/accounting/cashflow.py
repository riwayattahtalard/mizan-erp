"""
Trésorerie prévisionnelle : à quelle date l'argent manque.

Une prévision existait déjà — créances attendues contre dettes attendues, par
semaine. Elle avait trois manques qui l'empêchaient de répondre à la seule
question qui compte.

**Elle partait de zéro.** Une variation de trésorerie ne dit pas si l'on va
dans le mur : il faut le solde de départ. C'est l'objet de ``CashAccount``.

**Elle ignorait les salaires et les impôts.** Or ce sont les deux plus gros
décaissements du mois, et ils ne sont ni une facture fournisseur ni une créance.
Une prévision sans eux est une fiction rassurante. C'est l'objet de
``CashFlowEntry``.

**Elle ne signalait rien.** Un tableau de chiffres ne se lit pas ; une date de
rupture, si.
"""
from datetime import date, timedelta
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import models

from apps.core.models import TimeStampedModel

ZERO = Decimal('0')


class CashAccount(TimeStampedModel):
    """Un compte où l'argent se trouve, et son solde connu.

    Le solde est saisi et daté plutôt que calculé depuis le grand livre : au
    moment où l'on prépare une prévision, la comptabilité a souvent un mois de
    retard, et un solde comptable périmé se lit comme un solde réel. Mieux vaut
    un chiffre relevé hier et assumé comme tel.
    """

    KINDS = [
        ('bank', 'Compte bancaire'),
        ('cash', 'Caisse'),
        ('credit_line', 'Ligne de crédit'),
    ]

    company = models.ForeignKey(
        'companies.Company', on_delete=models.CASCADE, related_name='cash_accounts')
    name = models.CharField(max_length=120, verbose_name="Libellé")
    kind = models.CharField(max_length=12, choices=KINDS, default='bank')

    balance = models.DecimalField(
        max_digits=15, decimal_places=3, default=0, verbose_name="Solde")
    balance_date = models.DateField(
        default=date.today, verbose_name="Solde arrêté au")

    # Découvert autorisé : un solde qui passe sous zéro n'est une rupture que
    # s'il dépasse ce que la banque accepte.
    overdraft_limit = models.DecimalField(
        max_digits=15, decimal_places=3, default=0,
        verbose_name="Découvert autorisé")

    is_active = models.BooleanField(default=True)

    class Meta:
        db_table = 'cash_accounts'
        verbose_name = 'compte de trésorerie'
        verbose_name_plural = 'comptes de trésorerie'
        ordering = ['name']

    def __str__(self):
        return self.name

    @property
    def is_stale(self):
        """Solde relevé il y a plus de quinze jours.

        Signalé plutôt que corrigé : une prévision bâtie sur un solde d'il y a
        deux mois est fausse, et le savoir vaut mieux que la voir juste.
        """
        return (date.today() - self.balance_date).days > 15


class CashFlowEntry(TimeStampedModel):
    """Mouvement attendu qui n'est ni une facture client, ni une facture fournisseur.

    Salaires, TVA, échéance de crédit, loyer : ce sont eux qui creusent le mois,
    et aucun ne figure dans les créances ou les dettes fournisseurs.
    """

    DIRECTIONS = [('in', 'Encaissement'), ('out', 'Décaissement')]

    RECURRENCES = [
        ('once', 'Une seule fois'),
        ('monthly', 'Tous les mois'),
        ('quarterly', 'Tous les trimestres'),
        ('yearly', 'Tous les ans'),
    ]

    company = models.ForeignKey(
        'companies.Company', on_delete=models.CASCADE, related_name='cash_entries')
    label = models.CharField(max_length=150, verbose_name="Libellé")
    direction = models.CharField(max_length=3, choices=DIRECTIONS, default='out')
    amount = models.DecimalField(
        max_digits=15, decimal_places=3, verbose_name="Montant")

    start_date = models.DateField(verbose_name="Première échéance")
    recurrence = models.CharField(max_length=10, choices=RECURRENCES, default='monthly')
    # Fin de la série. Vide = sans fin ; l'horizon de la prévision borne alors
    # le nombre d'occurrences générées.
    end_date = models.DateField(null=True, blank=True, verbose_name="Jusqu'au")

    category = models.CharField(max_length=60, blank=True, verbose_name="Catégorie")
    is_active = models.BooleanField(default=True)

    class Meta:
        db_table = 'cash_flow_entries'
        verbose_name = 'mouvement prévu'
        verbose_name_plural = 'mouvements prévus'
        ordering = ['start_date', 'label']
        indexes = [models.Index(fields=['company', 'is_active'])]

    def __str__(self):
        return f'{self.label} — {self.amount}'

    def clean(self):
        if self.amount is not None and self.amount <= 0:
            raise ValidationError(
                {'amount': "Le montant est toujours positif ; c'est le sens "
                           "(encaissement ou décaissement) qui donne le signe."})
        if self.end_date and self.end_date < self.start_date:
            raise ValidationError(
                {'end_date': "La fin précède la première échéance."})

    def occurrences(self, until, depuis=None):
        """Dates d'échéance jusqu'à ``until``.

        Le pas mensuel se cale sur le jour du mois de la première échéance, en
        le ramenant au dernier jour quand il n'existe pas — un salaire versé le
        31 est versé le 28 en février, pas le 3 mars.
        """
        if not self.is_active:
            return []

        depuis = depuis or date.today()
        fin = min(until, self.end_date) if self.end_date else until

        if self.recurrence == 'once':
            return [self.start_date] if depuis <= self.start_date <= fin else []

        pas = {'monthly': 1, 'quarterly': 3, 'yearly': 12}[self.recurrence]
        dates, index = [], 0
        while index < 400:   # garde-fou : jamais plus de 400 occurrences
            courant = _ajouter_mois(self.start_date, pas * index)
            index += 1
            if courant > fin:
                break
            if courant >= depuis:
                dates.append(courant)
        return dates


def _ajouter_mois(origine, mois):
    """Décale une date de ``mois``, en bornant au dernier jour du mois d'arrivée."""
    total = origine.month - 1 + mois
    annee = origine.year + total // 12
    mois_final = total % 12 + 1
    # Dernier jour du mois cible.
    if mois_final == 12:
        dernier = 31
    else:
        dernier = (date(annee, mois_final + 1, 1) - timedelta(days=1)).day
    return date(annee, mois_final, min(origine.day, dernier))
