from django.db import models


class CustomDataModel(models.Model):
    """Fiche pouvant porter les champs propres à la société.

    Les valeurs vivent **dans l'enregistrement**, pas dans une table de valeurs
    séparée. Une table à part aurait paru plus « propre », mais elle impose une
    jointure par champ à chaque lecture, casse les exports d'un seul tenant, et
    laisse des valeurs orphelines derrière chaque suppression. Ici, une fiche
    exportée ou archivée emporte ses champs personnalisés avec elle.

    Le contenu est validé à l'écriture contre les définitions de la société
    (voir ``apps.customfields.values.clean``) : ce n'est pas un fourre-tout.
    """

    custom_data = models.JSONField(
        default=dict, blank=True, verbose_name="Champs personnalisés")

    class Meta:
        abstract = True
