from rest_framework import serializers
from rest_framework_simplejwt.serializers import TokenObtainPairSerializer
from django.contrib.auth import authenticate
from .models import User, UserCompanyRole, UserInvitation


class UserSerializer(serializers.ModelSerializer):
    full_name = serializers.SerializerMethodField()
    company_roles = serializers.SerializerMethodField()
    password = serializers.CharField(write_only=True, required=False, allow_blank=True)

    class Meta:
        model = User
        fields = [
            'id', 'username', 'email', 'first_name', 'last_name', 'full_name',
            'phone', 'region', 'city', 'avatar', 'language', 'timezone', 'theme',
            'email_notifications', 'push_notifications', 'profile_visibility',
            'default_company', 'is_active', 'date_joined', 'last_login',
            'company_roles', 'password'
        ]
        read_only_fields = ['id', 'date_joined', 'last_login', 'full_name', 'company_roles']

    def get_full_name(self, obj):
        return obj.get_full_name()

    def create(self, validated_data):
        # Hache le mot de passe à la création (sinon le compte est inutilisable).
        password = validated_data.pop('password', None)
        # 'username' par défaut = email si non fourni.
        if not validated_data.get('username'):
            validated_data['username'] = validated_data.get('email') or validated_data.get('username')
        user = User(**validated_data)
        if password:
            user.set_password(password)
        else:
            user.set_unusable_password()
        user.save()
        return user

    def update(self, instance, validated_data):
        password = validated_data.pop('password', None)
        for attr, value in validated_data.items():
            setattr(instance, attr, value)
        if password:
            instance.set_password(password)
        instance.save()
        return instance

    def get_company_roles(self, obj):
        roles = UserCompanyRole.objects.filter(user=obj, is_active=True)
        return UserCompanyRoleSerializer(roles, many=True).data


class UserDirectorySerializer(serializers.ModelSerializer):
    """Fiche minimale d'un collègue : de quoi le choisir dans une liste."""
    full_name = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = ['id', 'username', 'first_name', 'last_name', 'full_name', 'avatar']

    def get_full_name(self, obj):
        return obj.get_full_name() or obj.username


class UserProfileSerializer(serializers.ModelSerializer):
    """Serializer for user profile management"""
    full_name = serializers.SerializerMethodField()
    avatar_url = serializers.SerializerMethodField()
    allowed_modules = serializers.SerializerMethodField()
    is_module_admin = serializers.SerializerMethodField()
    is_company_admin = serializers.SerializerMethodField()
    is_superuser = serializers.BooleanField(read_only=True)

    class Meta:
        model = User
        fields = [
            'id', 'username', 'email', 'first_name', 'last_name', 'full_name',
            'phone', 'avatar', 'avatar_url', 'profile_visibility',
            'is_superuser', 'allowed_modules', 'is_module_admin', 'is_company_admin'
        ]
        read_only_fields = ['id', 'username', 'full_name', 'avatar_url',
                            'is_superuser', 'allowed_modules', 'is_module_admin',
                            'is_company_admin']

    def _modules(self, obj):
        from apps.core.tenant import get_request_company_id
        from apps.users.modules import get_user_modules
        request = self.context.get('request')
        company_id = get_request_company_id(request) if request else None
        return get_user_modules(obj, company_id)

    def get_allowed_modules(self, obj):
        mods = self._modules(obj)
        return None if mods is None else sorted(mods)

    def get_is_module_admin(self, obj):
        # None = accès complet (admin ou non restreint).
        return self._modules(obj) is None

    def get_is_company_admin(self, obj):
        # Distinct de is_module_admin : un compte non restreint voit toutes
        # les sections sans pour autant passer IsCompanyAdmin, qui garde le
        # paramétrage (grilles tarifaires, champs personnalisés, automatisations).
        if obj.is_superuser:
            return True
        from apps.core.tenant import get_request_company_id
        from apps.users.modules import FULL_ACCESS_ROLES
        request = self.context.get('request')
        company_id = get_request_company_id(request) if request else None
        return UserCompanyRole.objects.filter(
            user=obj, company_id=company_id, is_active=True,
            role__in=FULL_ACCESS_ROLES,
        ).exists()

    def get_full_name(self, obj):
        return obj.get_full_name()

    def get_avatar_url(self, obj):
        if obj.avatar:
            request = self.context.get('request')
            if request:
                return request.build_absolute_uri(obj.avatar.url)
        return None

    def validate_email(self, value):
        """Ensure email is unique"""
        user = self.instance
        if User.objects.filter(email=value).exclude(pk=user.pk if user else None).exists():
            raise serializers.ValidationError("This email is already in use.")
        return value


class UserSettingsSerializer(serializers.ModelSerializer):
    """Serializer for user settings management"""

    class Meta:
        model = User
        fields = [
            'language', 'timezone', 'theme',
            'email_notifications', 'push_notifications', 'profile_visibility'
        ]

    def validate_timezone(self, value):
        """Validate timezone"""
        import pytz
        try:
            pytz.timezone(value)
        except pytz.exceptions.UnknownTimeZoneError:
            raise serializers.ValidationError("Invalid timezone.")
        return value


class UserCompanyRoleSerializer(serializers.ModelSerializer):
    user_name = serializers.SerializerMethodField()
    company_name = serializers.SerializerMethodField()
    role_display = serializers.SerializerMethodField()
    
    class Meta:
        model = UserCompanyRole
        fields = [
            'id', 'user', 'user_name', 'company', 'company_name', 'role', 'role_display',
            'can_create_contacts', 'can_edit_contacts', 'can_delete_contacts',
            'can_manage_users', 'can_view_financials', 'can_export_data',
            'can_manage_sites', 'can_manage_contracts', 'can_manage_company_settings',
            'can_see_all_contacts', 'can_assign_contacts', 'allowed_modules', 'is_active',
            'invited_at', 'activated_at'
        ]
        # ``company`` est en lecture seule : la société vient toujours du
        # contexte validé de la requête (perform_create), jamais du corps. La
        # laisser en écriture obligeait le client à envoyer une valeur que le
        # serveur ignore — et laissait croire qu'on peut créer un rôle ailleurs.
        read_only_fields = ['company', 'invited_at', 'activated_at',
                            'user_name', 'company_name', 'role_display']
    
    def get_user_name(self, obj):
        return obj.user.get_full_name()
    
    def get_company_name(self, obj):
        return obj.company.name
    
    def get_role_display(self, obj):
        return obj.get_role_display()


class UserInvitationSerializer(serializers.ModelSerializer):
    class Meta:
        model = UserInvitation
        fields = [
            'id', 'email', 'company', 'role', 'status', 'invited_by',
            'invited_at', 'expires_at', 'accepted_at', 'custom_permissions'
        ]
        read_only_fields = ['token', 'invited_at', 'accepted_at', 'status']


class CompanyTokenObtainPairSerializer(TokenObtainPairSerializer):
    company_id = serializers.IntegerField(required=False, allow_null=True)

    def validate(self, attrs):
        # Allow login with email or username (case-insensitive email).
        username = attrs.get('username')

        if username and '@' in username:
            from django.contrib.auth import get_user_model
            User = get_user_model()
            match = User.objects.filter(email__iexact=username.strip()).order_by('id').first()
            if match:
                attrs['username'] = match.username

        data = super().validate(attrs)

        # Get user's companies
        user = self.user
        companies = list(user.companies.filter(
            usercompanyrole__is_active=True
        ).values('id', 'name', 'logo', 'enabled_apps'))

        # Application cliente qui se connecte (web/agent/admin). Chaque société
        # n'est proposée que si elle a souscrit à cette app : l'app Agent ne doit
        # pas lister une société abonnée à la seule app Admin, et inversement.
        from apps.companies.entitlements import CLIENT_APPS, DEFAULT_APP, get_request_app

        request = self.context.get('request')
        client_app = get_request_app(request) if request is not None else DEFAULT_APP
        for company in companies:
            allowed = company.pop('enabled_apps', None)
            company['apps'] = sorted(CLIENT_APPS) if allowed is None else sorted(allowed)
        entitled = [c for c in companies if client_app in c['apps']]

        # If company_id provided, validate access
        if company_id := attrs.get('company_id'):
            if not user.companies.filter(id=company_id).exists():
                raise serializers.ValidationError("No access to this company")
            if not any(c['id'] == company_id for c in entitled):
                raise serializers.ValidationError(
                    f"L'abonnement de cette société n'inclut pas « {CLIENT_APPS[client_app]} »."
                )
            data['selected_company'] = company_id

        # Refus uniquement si l'utilisateur A des sociétés mais aucune abonnée à
        # cette app. Un compte sans société (superuser sans rôle, invité pas
        # encore rattaché) doit continuer à se connecter comme avant.
        if companies and not entitled:
            raise serializers.ValidationError(
                f"Aucune de vos sociétés n'est abonnée à « {CLIENT_APPS[client_app]} »."
            )

        data['user'] = UserSerializer(user).data
        data['available_companies'] = entitled
        data['client_app'] = client_app
        default_company = user.default_company_id
        # Ne pas renvoyer par défaut une société inaccessible depuis cette app.
        if default_company is not None and not any(c['id'] == default_company for c in entitled):
            default_company = entitled[0]['id'] if entitled else None
        data['default_company'] = default_company

        return data