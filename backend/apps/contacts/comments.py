"""Fiche client : le fil le plus consulté, parce qu'il porte l'historique de la relation."""
from apps.comments import registry

registry.register(
    key='contacts.contact', label='Fiche client / fournisseur',
    model_label='contacts.Contact', module='contacts',
    extra_modules=('companies',),
    extra_scope=lambda qs: qs.filter(is_company=True),
    describe=lambda o: o.name,
    url=lambda o: f'/contacts/{o.pk}')
