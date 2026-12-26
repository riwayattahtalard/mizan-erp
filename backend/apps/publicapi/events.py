"""
Événements publiables vers les webhooks.

Le catalogue est **explicite**. Brancher les webhooks sur tous les
enregistrements ferait sortir de l'application des champs que personne n'a
choisi d'exposer — des colonnes chiffrées, des notes internes, un salaire.
Chaque événement déclare donc son nom, son modèle déclencheur et la fonction
qui construit sa charge utile, champ par champ.
"""
import logging

from django.db.models.signals import post_save
from django.dispatch import receiver

logger = logging.getLogger(__name__)

_EVENTS = {}


class Event:
    def __init__(self, key, label, model_label, build, when=None):
        self.key = key
        self.label = label
        self.model_label = model_label
        self.build = build
        # Condition de déclenchement. Sans elle, « facture validée » partirait
        # à chaque enregistrement de la facture, y compris pour un changement
        # de note interne — et le destinataire recevrait dix fois le même
        # événement.
        self.when = when or (lambda instance, created: created)


def register(*_):
    """Déclare le catalogue et branche les signaux. Appelé depuis ``ready()``."""
    from apps.billing.models import Invoice, Payment
    from apps.contacts.models import Contact

    _declare(Event(
        'contact.created', 'Client créé', 'contacts.Contact',
        build=lambda c: {
            'id': c.id, 'name': c.name, 'is_company': c.is_company,
            'city': c.city, 'created_at': c.created_at.isoformat(),
        },
    ))
    _declare(Event(
        'invoice.validated', 'Facture validée', 'billing.Invoice',
        # Le numéro légal n'existe qu'à la validation : sa présence est le
        # signal, et il ne peut plus changer ensuite.
        when=lambda o, created: bool(o.invoice_number) and o.status == 'open',
        build=lambda i: {
            'id': i.id, 'number': i.invoice_number, 'date': str(i.invoice_date),
            'due_date': str(i.due_date), 'contact_id': i.contact_id,
            'contact_name': i.contact.name if i.contact else '',
            'total_ht': str(i.subtotal_ht), 'total_tax': str(i.total_tax),
            'total_amount': str(i.total_amount), 'status': i.status,
        },
    ))
    _declare(Event(
        'invoice.paid', 'Facture réglée', 'billing.Invoice',
        when=lambda o, created: o.status == 'paid',
        build=lambda i: {
            'id': i.id, 'number': i.invoice_number,
            'total_amount': str(i.total_amount), 'paid_amount': str(i.paid_amount),
            'contact_id': i.contact_id,
        },
    ))
    _declare(Event(
        'payment.received', 'Règlement encaissé', 'billing.Payment',
        build=lambda p: {
            'id': p.id, 'number': p.payment_number, 'amount': str(p.amount),
            'method': p.payment_method, 'date': str(p.payment_date),
            'invoice_id': p.invoice_id, 'contact_id': p.contact_id,
        },
    ))

    _brancher(Contact)
    _brancher(Invoice)
    _brancher(Payment)


def _declare(event):
    _EVENTS[event.key] = event


def catalogue():
    return sorted(
        ({'key': e.key, 'label': e.label} for e in _EVENTS.values()),
        key=lambda e: e['key'],
    )


def _brancher(model):
    label = f'{model._meta.app_label}.{model._meta.object_name}'

    @receiver(post_save, sender=model, weak=False,
              dispatch_uid=f'publicapi.{label}')
    def _publier(sender, instance, created, **kwargs):
        for event in list(_EVENTS.values()):
            if event.model_label != label:
                continue
            try:
                if not event.when(instance, created):
                    continue
                emit(instance.company_id, event.key, event.build(instance))
            except Exception:
                # Un webhook ne fait jamais échouer l'opération métier : une
                # URL cassée chez un client ne doit pas empêcher d'émettre une
                # facture.
                logger.exception("Publication de %s impossible", event.key)


def emit(company_id, event_key, payload):
    """Met l'événement en file pour tous les abonnés actifs de la société."""
    from apps.publicapi.models import WebhookDelivery, WebhookEndpoint
    from apps.publicapi.tasks import deliver_webhook

    abonnes = WebhookEndpoint.objects.filter(company_id=company_id, is_active=True)
    envois = []
    for endpoint in abonnes:
        # Appartenance exacte, en Python. Le filtre JSON ``contains`` n'existe
        # pas sur tous les moteurs, et il matche une sous-chaîne là où il
        # existe : « invoice.paid » partirait à un abonné de
        # « invoice.paid_late ». Le nombre d'abonnements par société se compte
        # sur les doigts d'une main, la boucle ne coûte rien.
        if event_key not in (endpoint.events or []):
            continue
        envois.append(WebhookDelivery.objects.create(
            endpoint=endpoint, event=event_key, payload=payload,
        ))

    for envoi in envois:
        deliver_webhook.delay(envoi.id)
    return envois
