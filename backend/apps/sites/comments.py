"""Sites : consignes d'accès, incidents, remarques du terrain."""
from apps.comments import registry

registry.register(
    key='sites.site', label='Site du client',
    model_label='sites.Site', module='sites',
    describe=lambda o: o.designation or o.code,
    url=lambda o: f'/sites/{o.pk}')
