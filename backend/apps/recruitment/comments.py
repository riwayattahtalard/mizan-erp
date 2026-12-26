"""Candidatures ouvertes à la discussion : c'est là que se disent les entretiens."""
from apps.comments import registry

registry.register(
    key='recruitment.application', label='Candidature',
    model_label='recruitment.JobApplication', module='hr',
    describe=lambda o: f'{o.full_name} — {o.posting.title if o.posting_id else "candidature spontanée"}',
    url=lambda o: f'/recrutement/{o.pk}')
