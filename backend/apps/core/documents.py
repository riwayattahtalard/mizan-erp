"""
GED centrale : chercher, classer et versionner les pièces de la société.

Jusqu'ici, un document ne se trouvait qu'en repassant par la fiche à laquelle
il était rattaché — ce qui suppose de se souvenir *où* il a été déposé. Cette
surface répond à l'autre question, la plus fréquente : « où est le contrat
signé avec Telecom ? », sans savoir s'il a été déposé sur le client, sur le
site ou sur le contrat.

Le rattachement d'origine ne disparaît pas : un document reste la pièce d'un
enregistrement, et le classement en dossiers est une vue supplémentaire, pas un
remplacement.
"""
from django.db.models import Q
from django_filters.rest_framework import DjangoFilterBackend
from rest_framework import filters, serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.response import Response

from apps.core.mixins import CompanyFilterMixin
from apps.core.models import Document, DocumentFolder, DocumentVersion
from apps.core.permissions import BASE_PERMISSIONS, IsCompanyAdmin
from apps.core.retention import verrou_de
from apps.core.tenant import get_request_company_id


# --------------------------------------------------------------------------
# Sérialisation
# --------------------------------------------------------------------------
class DocumentFolderSerializer(serializers.ModelSerializer):
    full_path = serializers.CharField(read_only=True)
    document_count = serializers.SerializerMethodField()

    class Meta:
        model = DocumentFolder
        fields = ['id', 'name', 'parent', 'description', 'full_path',
                  'document_count', 'created_at']
        read_only_fields = ['created_at']

    def get_document_count(self, obj):
        return obj.documents.count()

    def validate(self, attrs):
        request = self.context.get('request')
        company_id = get_request_company_id(request) if request else None
        dossier = DocumentFolder(
            pk=self.instance.pk if self.instance else None,
            company_id=company_id,
            name=attrs.get('name', getattr(self.instance, 'name', '')),
            parent=attrs.get('parent', getattr(self.instance, 'parent', None)))
        dossier.clean()
        return attrs


class DocumentVersionSerializer(serializers.ModelSerializer):
    uploaded_by_name = serializers.CharField(
        source='uploaded_by.get_full_name', read_only=True, default='')

    class Meta:
        model = DocumentVersion
        fields = ['id', 'version_number', 'file', 'file_size', 'mime_type',
                  'uploaded_by', 'uploaded_by_name', 'note', 'created_at']


class DocumentSerializer(serializers.ModelSerializer):
    uploaded_by_name = serializers.CharField(
        source='uploaded_by.get_full_name', read_only=True, default='')
    folder_path = serializers.CharField(source='folder.full_path', read_only=True, default='')
    owner_label = serializers.SerializerMethodField()
    owner_type = serializers.SerializerMethodField()
    is_expired = serializers.BooleanField(read_only=True)
    is_retained = serializers.BooleanField(read_only=True)
    version_count = serializers.SerializerMethodField()

    class Meta:
        model = Document
        fields = [
            'id', 'title', 'description', 'document_type', 'file', 'file_size',
            'mime_type', 'folder', 'folder_path', 'owner_label', 'owner_type',
            'uploaded_by', 'uploaded_by_name', 'is_confidential',
            'issue_date', 'expiry_date', 'is_expired',
            'version', 'version_number', 'version_count',
            'is_signed', 'signed_date', 'document_number', 'is_valid',
            'retention_until', 'legal_hold', 'is_retained', 'created_at',
        ]
        read_only_fields = [
            'file_size', 'mime_type', 'uploaded_by', 'version_number', 'created_at']

    def get_owner_label(self, obj):
        # Le propriétaire peut avoir disparu (fiche supprimée) : on ne casse
        # pas la liste documentaire pour autant.
        proprietaire = obj.owner
        return str(proprietaire)[:120] if proprietaire is not None else ''

    def get_owner_type(self, obj):
        return obj.content_type.model if obj.content_type_id else ''

    def get_version_count(self, obj):
        return obj.versions.count()


# --------------------------------------------------------------------------
# Vues
# --------------------------------------------------------------------------
class DocumentFolderViewSet(CompanyFilterMixin, viewsets.ModelViewSet):
    serializer_class = DocumentFolderSerializer
    permission_classes = BASE_PERMISSIONS
    queryset = DocumentFolder.objects.select_related('parent')
    filter_backends = [DjangoFilterBackend, filters.OrderingFilter]
    filterset_fields = ['parent']
    ordering = ['name']
    pagination_class = None

    def perform_destroy(self, instance):
        """Supprime le dossier, jamais les pièces qu'il contient.

        ``on_delete=SET_NULL`` sur ``Document.folder`` fait le travail : ranger
        est une opération de confort, la déranger ne doit pas détruire ce qui
        était rangé.
        """
        super().perform_destroy(instance)


class DocumentViewSet(CompanyFilterMixin, viewsets.ModelViewSet):
    serializer_class = DocumentSerializer
    permission_classes = BASE_PERMISSIONS
    # Multipart pour le dépôt de fichier, JSON pour les actions de gestion
    # (ranger, geler) : sans le second, ces actions répondent 415.
    parser_classes = [MultiPartParser, FormParser, JSONParser]
    queryset = Document.objects.select_related('uploaded_by', 'folder', 'content_type')
    filter_backends = [DjangoFilterBackend, filters.SearchFilter, filters.OrderingFilter]
    filterset_fields = ['folder', 'document_type', 'is_signed', 'is_confidential']
    search_fields = ['title', 'description', 'document_number']
    ordering = ['-created_at']

    def get_queryset(self):
        qs = super().get_queryset()

        # Les pièces confidentielles (contrats de travail, pièces d'identité)
        # ne remontent pas dans une recherche générale : la GED centrale est
        # précisément l'écran où une fuite passerait inaperçue.
        from apps.users.models import UserCompanyRole

        company_id = get_request_company_id(self.request)
        est_admin = self.request.user.is_superuser or UserCompanyRole.objects.filter(
            user=self.request.user, company_id=company_id, is_active=True,
            role__in=['super_admin', 'company_admin']).exists()
        if not est_admin:
            qs = qs.filter(Q(is_confidential=False) | Q(uploaded_by=self.request.user))

        # Pièces d'un objet précis (ex. ?owner_model=billing.invoice&owner_id=12) :
        # la fiche facture liste ainsi ses PDF d'archive Odoo.
        owner_model = self.request.query_params.get('owner_model', '')
        owner_id = self.request.query_params.get('owner_id', '')
        if '.' in owner_model and owner_id.isdigit():
            app_label, model = owner_model.lower().split('.', 1)
            qs = qs.filter(content_type__app_label=app_label, content_type__model=model,
                           object_id=int(owner_id))

        etat = self.request.query_params.get('state')
        if etat == 'expired':
            from django.utils import timezone
            qs = qs.filter(expiry_date__lt=timezone.now().date())
        elif etat == 'expiring':
            from datetime import timedelta

            from django.utils import timezone
            aujourdhui = timezone.now().date()
            qs = qs.filter(expiry_date__gte=aujourdhui,
                           expiry_date__lte=aujourdhui + timedelta(days=60))
        elif etat == 'retained':
            qs = qs.filter(Q(legal_hold=True) | Q(retention_until__isnull=False))

        return qs

    def perform_create(self, serializer):
        company_id = get_request_company_id(self.request, raise_exception=True)
        serializer.save(company_id=company_id, uploaded_by=self.request.user)

    def perform_destroy(self, instance):
        """Refuse avant d'essayer, plutôt que de rattraper après.

        Le refus vient d'un signal ``pre_delete``, donc de l'intérieur de la
        transaction de suppression : la laisser échouer marque la transaction
        comme rompue, et toute requête suivante échoue à son tour. On interroge
        donc la protection en amont.
        """
        verrou, message = verrou_de(instance)
        if verrou is not None and verrou(instance):
            raise serializers.ValidationError({'error': message})
        super().perform_destroy(instance)

    @action(detail=True, methods=['post'])
    def new_version(self, request, pk=None):
        """Dépose une nouvelle version, en archivant la précédente."""
        document = self.get_object()
        fichier = request.FILES.get('file')
        if fichier is None:
            return Response({'error': 'Aucun fichier transmis.'},
                            status=status.HTTP_400_BAD_REQUEST)

        document.push_version(fichier, user=request.user,
                              note=request.data.get('note', ''))
        return Response(self.get_serializer(document).data)

    @action(detail=True, methods=['get'])
    def versions(self, request, pk=None):
        document = self.get_object()
        return Response(DocumentVersionSerializer(
            document.versions.select_related('uploaded_by'), many=True).data)

    @action(detail=True, methods=['post'])
    def move(self, request, pk=None):
        """Range la pièce dans un dossier — ou l'en sort (``folder`` nul)."""
        document = self.get_object()
        folder_id = request.data.get('folder')
        if folder_id:
            dossier = DocumentFolder.objects.filter(
                pk=folder_id, company_id=document.company_id).first()
            if dossier is None:
                return Response({'error': 'Dossier introuvable.'},
                                status=status.HTTP_400_BAD_REQUEST)
            document.folder = dossier
        else:
            document.folder = None
        document.save(update_fields=['folder', 'updated_at'])
        return Response(self.get_serializer(document).data)

    @action(detail=True, methods=['post'], permission_classes=BASE_PERMISSIONS + [IsCompanyAdmin])
    def hold(self, request, pk=None):
        """Pose ou lève le gel probatoire.

        Réservé à l'administration : c'est une décision juridique, pas un
        réglage de classement. Tant qu'il est posé, la pièce ne peut pas être
        supprimée, même par celui qui l'a déposée.
        """
        document = self.get_object()
        document.legal_hold = bool(request.data.get('legal_hold', True))
        document.save(update_fields=['legal_hold', 'updated_at'])
        return Response(self.get_serializer(document).data)

    @action(detail=False, methods=['get'])
    def stats(self, request):
        """Compteurs de l'écran d'accueil documentaire."""
        from datetime import timedelta

        from django.utils import timezone

        qs = self.filter_queryset(self.get_queryset())
        aujourdhui = timezone.now().date()
        return Response({
            'total': qs.count(),
            'expired': qs.filter(expiry_date__lt=aujourdhui).count(),
            'expiring': qs.filter(
                expiry_date__gte=aujourdhui,
                expiry_date__lte=aujourdhui + timedelta(days=60)).count(),
            'unfiled': qs.filter(folder__isnull=True).count(),
            'retained': qs.filter(
                Q(legal_hold=True) | Q(retention_until__gte=aujourdhui)).count(),
        })
