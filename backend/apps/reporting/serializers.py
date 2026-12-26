from rest_framework import serializers

from apps.reporting import registry
from apps.reporting.models import ReportDefinition


class ReportDefinitionSerializer(serializers.ModelSerializer):
    dataset_label = serializers.SerializerMethodField()
    owner_name = serializers.CharField(
        source='owner.get_full_name', read_only=True, default='')

    class Meta:
        model = ReportDefinition
        fields = [
            'id', 'name', 'description', 'dataset', 'dataset_label',
            'columns', 'filters', 'group_by', 'aggregates',
            'sort_by', 'sort_desc', 'limit', 'owner', 'owner_name',
            'is_shared', 'created_at', 'updated_at',
        ]
        read_only_fields = ['owner', 'created_at', 'updated_at']

    def get_dataset_label(self, obj):
        dataset = registry.get(obj.dataset)
        return dataset.label if dataset else obj.dataset

    def validate_dataset(self, value):
        if registry.get(value) is None:
            connus = ', '.join(d.key for d in registry.all_datasets()) or 'aucun'
            raise serializers.ValidationError(
                f'Jeu de données inconnu. Disponibles : {connus}.')
        return value

    def validate(self, attrs):
        cle = attrs.get('dataset') or getattr(self.instance, 'dataset', None)
        dataset = registry.get(cle)
        if dataset is None:
            return attrs

        erreurs = {}

        def controler(champs, etiquette):
            inconnus = [c for c in champs if c and dataset.column(c) is None]
            if inconnus:
                erreurs[etiquette] = (
                    f"Colonnes inconnues de {dataset.label} : {', '.join(inconnus)}.")

        controler(attrs.get('columns', getattr(self.instance, 'columns', []) or []),
                  'columns')
        controler([f.get('field') for f in
                   (attrs.get('filters', getattr(self.instance, 'filters', []) or []))],
                  'filters')

        groupe = attrs.get('group_by', getattr(self.instance, 'group_by', ''))
        if groupe:
            controler([groupe], 'group_by')

        # Une agrégation sur une colonne non agrégeable produit un nombre sans
        # signification — un taux de TVA additionné, une probabilité moyennée.
        for agregat in attrs.get('aggregates',
                                 getattr(self.instance, 'aggregates', []) or []):
            colonne = dataset.column(agregat.get('field'))
            if colonne is None:
                erreurs['aggregates'] = f"Colonne inconnue : {agregat.get('field')}."
            elif not colonne.aggregatable:
                erreurs['aggregates'] = (
                    f"« {colonne.label} » ne s'agrège pas.")

        instance = ReportDefinition(
            columns=attrs.get('columns', getattr(self.instance, 'columns', []) or []),
            filters=attrs.get('filters', getattr(self.instance, 'filters', []) or []),
            limit=attrs.get('limit', getattr(self.instance, 'limit', 500)))
        try:
            instance.clean()
        except Exception as exc:   # noqa: BLE001 — ValidationError Django
            erreurs.update(getattr(exc, 'message_dict', {'limit': str(exc)}))

        if erreurs:
            raise serializers.ValidationError(erreurs)
        return attrs
