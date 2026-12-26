from rest_framework import serializers

from apps.pricing.models import PriceList, PriceRule


class PriceRuleSerializer(serializers.ModelSerializer):
    mode_display = serializers.CharField(source='get_mode_display', read_only=True)
    article_name = serializers.CharField(source='article.name', read_only=True, default='')
    category_name = serializers.CharField(source='category.name', read_only=True, default='')

    class Meta:
        model = PriceRule
        fields = [
            'id', 'article', 'article_name', 'category', 'category_name',
            'min_quantity', 'mode', 'mode_display', 'value',
        ]

    def validate(self, attrs):
        PriceRule(
            article_id=attrs.get('article').pk if attrs.get('article') else None,
            category_id=attrs.get('category').pk if attrs.get('category') else None,
            mode=attrs.get('mode', 'fixed'),
            value=attrs.get('value', 0),
        ).clean()
        return attrs


class PriceListSerializer(serializers.ModelSerializer):
    """Grille et ses règles en une seule ressource.

    Une grille sans règle n'applique aucun tarif tout en paraissant active :
    les séparer laisserait exister cet état trompeur, qui se diagnostique en
    cherchant pourquoi « la remise revendeur ne s'applique pas ».
    """

    rules = PriceRuleSerializer(many=True)
    rule_count = serializers.SerializerMethodField()

    class Meta:
        model = PriceList
        fields = [
            'id', 'name', 'is_active', 'categories', 'contacts',
            'valid_from', 'valid_to', 'priority', 'min_margin_percent',
            'rules', 'rule_count', 'created_at', 'updated_at',
        ]
        read_only_fields = ['created_at', 'updated_at']

    def get_rule_count(self, obj):
        return obj.rules.count()

    def validate_rules(self, value):
        if not value:
            raise serializers.ValidationError(
                "Une grille sans règle n'applique aucun tarif.")
        return value

    def validate(self, attrs):
        PriceList(
            valid_from=attrs.get('valid_from', getattr(self.instance, 'valid_from', None)),
            valid_to=attrs.get('valid_to', getattr(self.instance, 'valid_to', None)),
        ).clean()
        return attrs

    def create(self, validated_data):
        rules = validated_data.pop('rules')
        categories = validated_data.pop('categories', [])
        contacts = validated_data.pop('contacts', [])
        grille = PriceList.objects.create(**validated_data)
        grille.categories.set(categories)
        grille.contacts.set(contacts)
        PriceRule.objects.bulk_create([PriceRule(price_list=grille, **r) for r in rules])
        return grille

    def update(self, instance, validated_data):
        rules = validated_data.pop('rules', None)
        categories = validated_data.pop('categories', None)
        contacts = validated_data.pop('contacts', None)
        for champ, valeur in validated_data.items():
            setattr(instance, champ, valeur)
        instance.save()
        if categories is not None:
            instance.categories.set(categories)
        if contacts is not None:
            instance.contacts.set(contacts)
        if rules is not None:
            instance.rules.all().delete()
            PriceRule.objects.bulk_create(
                [PriceRule(price_list=instance, **r) for r in rules])
        return instance
