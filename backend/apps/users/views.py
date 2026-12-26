# backend/apps/users/views.py
from rest_framework import viewsets, status
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated
from rest_framework.exceptions import PermissionDenied
from rest_framework_simplejwt.views import TokenObtainPairView
from rest_framework.throttling import ScopedRateThrottle
from django.contrib.auth import get_user_model
from .models import UserCompanyRole, UserInvitation
from .serializers import (
    UserSerializer, UserCompanyRoleSerializer, UserInvitationSerializer,
    CompanyTokenObtainPairSerializer, UserProfileSerializer, UserSettingsSerializer,
    UserDirectorySerializer,
)
from apps.core.permissions import BASE_PERMISSIONS, CanManageUsers, IsCompanyAdmin
from apps.core.utils import ActivityLogger
from apps.core.tenant import get_request_company_id

User = get_user_model()


class CompanyTokenObtainPairView(TokenObtainPairView):
    serializer_class = CompanyTokenObtainPairSerializer
    # Anti-brute-force : limite les tentatives de connexion (cf. rate 'login' = 10/min).
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = 'login'


class UserViewSet(viewsets.ModelViewSet):
    serializer_class = UserSerializer
    permission_classes = BASE_PERMISSIONS
    ordering_fields = ['first_name', 'last_name', 'email', 'last_login', 'date_joined', 'is_active']
    ordering = ['first_name', 'last_name']

    # Le préfixe /api/v1/auth/ est universel — chacun doit pouvoir se connecter
    # et modifier son propre profil, quels que soient ses droits. L'annuaire
    # des utilisateurs, lui, appartient à la section « Utilisateurs ». La
    # distinction se joue donc à l'action, pas au préfixe.
    # Noms de méthodes, car c'est eux que DRF place dans ``self.action`` —
    # et non l'``url_path`` (« settings » côté URL, ``user_settings`` ici).
    #
    # ``directory`` est l'annuaire des collègues (nom, avatar) dont ont besoin
    # la messagerie et le CRM pour désigner quelqu'un. Il ne donne ni rôle, ni
    # droits, ni date de connexion : rien de ce que gère la section.
    PERSONAL_ACTIONS = frozenset({'profile', 'user_settings', 'upload_avatar', 'directory'})

    @property
    def required_modules(self):
        if getattr(self, 'action', None) in self.PERSONAL_ACTIONS:
            return set()
        return {'users'}

    def get_queryset(self):
        # Users can only see users from their companies
        if self.request.user.is_superuser:
            return User.objects.all()

        company_ids = self.request.user.companies.values_list('id', flat=True)
        return User.objects.filter(companies__in=company_ids).distinct()

    @action(detail=False, methods=['get'], url_path='directory')
    def directory(self, request):
        """Collègues actifs de la société courante, pour les listes de choix."""
        company_id = get_request_company_id(request, raise_exception=True)
        users = User.objects.filter(
            is_active=True,
            usercompanyrole__company_id=company_id,
            usercompanyrole__is_active=True,
        ).distinct().order_by('first_name', 'last_name', 'username')
        return Response(UserDirectorySerializer(
            users, many=True, context={'request': request}).data)

    @action(detail=False, methods=['get', 'patch'], url_path='profile')
    def profile(self, request):
        """Get or update user profile"""
        if request.method == 'GET':
            serializer = UserProfileSerializer(request.user, context={'request': request})
            return Response(serializer.data)

        elif request.method == 'PATCH':
            serializer = UserProfileSerializer(
                request.user,
                data=request.data,
                partial=True,
                context={'request': request}
            )
            if serializer.is_valid():
                serializer.save()
                return Response(serializer.data)
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

    @action(detail=False, methods=['get', 'patch'], url_path='settings')
    def user_settings(self, request):
        """Get or update user settings"""
        if request.method == 'GET':
            serializer = UserSettingsSerializer(request.user)
            return Response(serializer.data)

        elif request.method == 'PATCH':
            serializer = UserSettingsSerializer(
                request.user,
                data=request.data,
                partial=True
            )
            if serializer.is_valid():
                serializer.save()
                return Response(serializer.data)
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

    @action(detail=False, methods=['post'], url_path='upload-avatar')
    def upload_avatar(self, request):
        """Upload user avatar"""
        if 'avatar' not in request.FILES:
            return Response(
                {'error': 'No avatar file provided'},
                status=status.HTTP_400_BAD_REQUEST
            )

        avatar_file = request.FILES['avatar']

        # Validate file size (max 5MB)
        if avatar_file.size > 5 * 1024 * 1024:
            return Response(
                {'error': 'File size too large. Maximum size is 5MB.'},
                status=status.HTTP_400_BAD_REQUEST
            )

        # Validate file type
        allowed_types = ['image/jpeg', 'image/png', 'image/gif', 'image/webp']
        if avatar_file.content_type not in allowed_types:
            return Response(
                {'error': 'Invalid file type. Only JPEG, PNG, GIF, and WebP are allowed.'},
                status=status.HTTP_400_BAD_REQUEST
            )

        # Save avatar
        request.user.avatar = avatar_file
        request.user.save()

        serializer = UserProfileSerializer(request.user, context={'request': request})
        return Response(serializer.data)


class UserCompanyRoleViewSet(viewsets.ModelViewSet):
    serializer_class = UserCompanyRoleSerializer
    permission_classes = BASE_PERMISSIONS + [CanManageUsers]
    required_modules = {'users'}
    
    def get_queryset(self):
        company_id = get_request_company_id(self.request)
        if not company_id:
            return UserCompanyRole.objects.none()

        return UserCompanyRole.objects.filter(
            company_id=company_id
        ).select_related('user', 'company', 'created_by')

    def perform_create(self, serializer):
        """Create user role with proper validation"""
        company_id = get_request_company_id(self.request, raise_exception=True)
        
        # Verify requesting user can manage users in this company
        requesting_role = UserCompanyRole.objects.filter(
            user=self.request.user,
            company_id=company_id,
            can_manage_users=True
        ).first()
        
        if not requesting_role:
            raise PermissionDenied("Cannot manage users in this company")
        
        # Prevent non-super-admins from creating super-admin roles
        if (serializer.validated_data['role'] == 'super_admin' and 
            requesting_role.role != 'super_admin'):
            raise PermissionDenied("Cannot create super admin role")
        
        role = serializer.save(
            company_id=company_id,
            created_by=self.request.user
        )
        
        # Log activity
        ActivityLogger.log_activity(
            user=self.request.user,
            # log_activity attend l'objet société, pas son identifiant : passer
            # company_id levait une TypeError et renvoyait 500 à chaque
            # attribution de rôle. Personne ne l'avait vu, faute de test qui
            # crée un rôle par l'API.
            company=role.company,
            activity_type='user_role_changed',
            description=f'Created role {role.get_role_display()} for {role.user.get_full_name()}',
            request=self.request
        )