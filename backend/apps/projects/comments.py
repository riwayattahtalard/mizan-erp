"""Projets et chantiers : le fil remplace les échanges épars sur l'avancement."""
from apps.comments import registry

registry.register(
    key='projects.project', label='Projet / chantier',
    model_label='projects.Project', module='projects',
    describe=lambda o: o.name,
    url=lambda o: f'/projects/{o.pk}')
