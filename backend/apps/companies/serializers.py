from rest_framework import serializers
from .models import Company
from .secrets import SECRET_KEYS, mask_blob, restore_blob
from apps.users.models import UserCompanyRole


def is_company_admin(request, company):
    """L'appelant administre-t-il CETTE société ?

    Volontairement distinct de ``IsCompanyAdmin`` : cette permission juge la
    société active de la requête, alors qu'ici on masque les secrets objet par
    objet (une liste peut mélanger plusieurs sociétés).
    """
    user = getattr(request, 'user', None)
    if user is None or not user.is_authenticated:
        return False
    if user.is_superuser:
        return True
    company_id = getattr(company, 'id', company)
    if company_id is None:
        return False
    return UserCompanyRole.objects.filter(
        user=user, company_id=company_id, is_active=True,
        role__in=['super_admin', 'company_admin'],
    ).exists()


class CompanySerializer(serializers.ModelSerializer):
    user_count = serializers.SerializerMethodField()
    storage_usage = serializers.SerializerMethodField()

    class Meta:
        model = Company
        fields = [
            'id', 'name', 'legal_name', 'description', 'logo',
            'registration_number', 'tax_id', 'street', 'street2',
            'city', 'zip_code', 'state', 'country', 'phone', 'mobile',
            'email', 'website', 'default_currency', 'fiscal_year_start',
            'business_sector', 'bank_name', 'bank_agency', 'bank_rib',
            'pdf_settings', 'email_settings', 'reminder_settings', 'payment_settings', 'sms_settings', 'plan', 'plan_expires_at', 'is_active',
            'is_verified', 'verified_at', 'created_at', 'updated_at',
            'user_count', 'storage_usage', 'enabled_apps', 'feature_overrides',
            # Profil fiscal : pilote le calendrier des échéances légales.
            'taxpayer_type', 'is_vat_registered', 'has_employees',
        ]
        # Tout ce qui décrit l'abonnement vendu est consultable mais jamais
        # modifiable par le client lui-même : sans cela un administrateur de
        # société s'offrirait l'app Direction ou le plan Entreprise d'un PATCH.
        # Ces champs se pilotent depuis l'admin Django ou la facturation.
        read_only_fields = [
            'created_at', 'updated_at', 'verified_at', 'user_count', 'storage_usage',
            'enabled_apps', 'feature_overrides', 'plan', 'plan_expires_at',
        ]

    def get_user_count(self, obj):
        return obj.get_active_users_count()

    def get_storage_usage(self, obj):
        return obj.get_storage_usage()

    def _is_admin_of(self, company):
        """Mémoïsé : une liste de sociétés ne doit pas rejouer la requête de rôle."""
        company_id = getattr(company, 'id', None)
        cache = self.context.setdefault('_admin_of', {}) if isinstance(self.context, dict) else {}
        if company_id not in cache:
            cache[company_id] = is_company_admin(self.context.get('request'), company)
        return cache[company_id]

    def to_representation(self, instance):
        """Les identifiants de passerelles ne sortent jamais en clair.

        L'administrateur de la société voit un masque (assez pour savoir que
        c'est configuré) ; les autres utilisateurs ne voient pas du tout ces
        réglages, qui ne les concernent pas.
        """
        data = super().to_representation(instance)
        if self._is_admin_of(instance):
            for field, keys in SECRET_KEYS.items():
                if field in data:
                    data[field] = mask_blob(data[field], keys)
        else:
            for field in SECRET_KEYS:
                data.pop(field, None)
        return data

    def _clean_secrets(self, validated_data, instance):
        """Restaure les secrets masqués ; ignore ces blobs pour un non-admin.

        Sans le second point, un utilisateur ordinaire qui enregistre le
        formulaire société renverrait des blobs vides (il ne les a jamais reçus)
        et effacerait la configuration d'envoi et de paiement.
        """
        is_admin = self._is_admin_of(instance) if instance is not None else \
            bool(getattr(self.context.get('request'), 'user', None))
        for field, keys in SECRET_KEYS.items():
            if field not in validated_data:
                continue
            if not is_admin:
                validated_data.pop(field)
                continue
            stored = getattr(instance, field, None) if instance is not None else None
            validated_data[field] = restore_blob(validated_data[field], stored, keys)
        return validated_data

    def create(self, validated_data):
        # Pas d'instance existante : on se contente de retirer les drapeaux
        # d'affichage et un éventuel masque recopié tel quel.
        return super().create(self._clean_secrets(validated_data, None))

    def update(self, instance, validated_data):
        return super().update(instance, self._clean_secrets(validated_data, instance))
