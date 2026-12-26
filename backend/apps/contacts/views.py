# backend/apps/contacts/views.py
from rest_framework import viewsets, status, filters
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated
from rest_framework.exceptions import ValidationError
from django_filters.rest_framework import DjangoFilterBackend
from django.db import IntegrityError
from .models import Contact, ContactCategory, ContactTag, Convention
from .serializers import ContactSerializer, ContactCategorySerializer, ContactTagSerializer, ContactDocumentSerializer, ConventionSerializer
from apps.core.permissions import BASE_PERMISSIONS, HasCompanyAccess, CanManageContacts, HasModuleAccess, SharedReadMixin
from apps.core.mixins import CompanyFilterMixin, UserAssignmentMixin
from apps.core.filters import CompactSearchFilter, ContactFilter
from apps.core.utils import ActivityLogger
from apps.core.tenant import get_request_company_id
from apps.users.modules import get_user_modules


def entreprises_seulement(request):
    """
    L'utilisateur n'atteint le répertoire que par la section « Entreprises ».

    « Entreprises » et « Contacts » sont deux sections distinctes sur une même
    table : la première ne couvre que les personnes morales (is_company),
    la seconde tout le portefeuille, particuliers compris.
    """
    modules = get_user_modules(request.user, get_request_company_id(request))
    return modules is not None and 'contacts' not in modules and 'companies' in modules


class ContactViewSet(SharedReadMixin, CompanyFilterMixin, UserAssignmentMixin, viewsets.ModelViewSet):
    """
    ViewSet for managing contacts.

    Provides CRUD operations for contacts (customers, suppliers, partners) with advanced filtering.

    - **list**: Get all contacts with filtering by type, status, location, etc.
    - **create**: Create a new contact
    - **retrieve**: Get a specific contact by ID
    - **update**: Update a contact
    - **partial_update**: Partially update a contact
    - **destroy**: Delete a contact
    - **assign_to_me**: Assign contact to current user
    - **bulk_update**: Update multiple contacts at once
    """
    queryset = Contact.objects.all()
    serializer_class = ContactSerializer
    permission_classes = BASE_PERMISSIONS
    filter_backends = [DjangoFilterBackend, filters.OrderingFilter, CompactSearchFilter]
    filterset_class = ContactFilter
    search_fields = ['name', 'company_name', 'email', 'phone', 'mobile']
    compact_search_fields = ['name', 'company_name']
    ordering_fields = ['name', 'is_company', 'email', 'phone', 'customer_code', 'status', 'last_contact_date', 'created_at']
    ordering = ['-created_at']

    owner_modules = {'contacts', 'companies'}
    # Sections qui choisissent un client ou un fournisseur dans une liste :
    # facture, commande d'achat, affectation, projet, ticket, opportunité,
    # site. Elles lisent la liste et la fiche, sans gérer le répertoire.
    reader_modules = {
        'billing', 'purchasing', 'planning', 'projects', 'crm', 'helpdesk',
        'sites', 'my_companies',
    }

    def _restreint_aux_entreprises(self):
        if not entreprises_seulement(self.request):
            return False
        # Lecture pour une autre section (le client d'une facture) : un
        # particulier y est un client comme un autre.
        modules = get_user_modules(self.request.user, get_request_company_id(self.request))
        return not (self.is_shared_read() and modules & self.reader_modules)

    def _verifier_portee(self, serializer):
        if self._restreint_aux_entreprises() and not serializer.validated_data.get(
                'is_company', getattr(serializer.instance, 'is_company', False)):
            raise ValidationError({
                'is_company': ["La section « Entreprises » ne gère que les personnes morales."]
            })

    def get_queryset(self):
        queryset = super().get_queryset()
        if self._restreint_aux_entreprises():
            queryset = queryset.filter(is_company=True)
        return queryset.select_related(
            'country', 'category', 'assigned_user', 'fiscal_data', 'linked_company'
        ).prefetch_related('tags', 'sites', 'contracts', 'conventions__article')
    
    def _handle_conventions(self, contact, conventions_data):
        """Handle creation/update of conventions for a contact"""
        if conventions_data is not None:
            # Clear existing conventions
            contact.conventions.all().delete()
            
            # Create new conventions
            for convention_data in conventions_data:
                # Remove any id from the data for creation
                convention_data.pop('id', None)
                convention_data.pop('article_name', None)  # Remove read-only field
                convention_data.pop('monthly_values', None)  # Remove computed field
                
                # Handle article assignment
                article_id = convention_data.pop('article', None)
                article = None
                if article_id:
                    from apps.articles.models import Article
                    try:
                        article = Article.objects.get(id=article_id, company=contact.company)
                    except Article.DoesNotExist:
                        article = None
                
                Convention.objects.create(
                    contact=contact,
                    company=contact.company,
                    article=article,
                    **convention_data
                )
    
    @staticmethod
    def _integrity_to_validation_error(exc):
        """Turn a DB IntegrityError into a readable DRF ValidationError.

        Avoids a raw 500 so the frontend toaster explains what actually went wrong
        (e.g. a duplicate email) instead of looking like a system bug.
        """
        message = str(exc)
        if 'unique_email_per_company' in message:
            return ValidationError({
                'email': ["Un contact avec cette adresse email existe déjà pour cette société."]
            })
        return ValidationError({
            'detail': ["Impossible d'enregistrer le contact : une contrainte de données a été violée."]
        })

    def perform_create(self, serializer):
        # Get company ID from various sources
        company_id = get_request_company_id(self.request, raise_exception=True)

        # Extract conventions data from request data
        conventions_data = self.request.data.get('conventions')
        self._verifier_portee(serializer)

        try:
            contact = serializer.save(
                company_id=company_id,
                created_by=self.request.user
            )
        except IntegrityError as exc:
            raise self._integrity_to_validation_error(exc)

        # Handle conventions
        self._handle_conventions(contact, conventions_data)

        # Log activity
        ActivityLogger.log_contact_created(
            user=self.request.user,
            company=contact.company,
            contact=contact,
            request=self.request
        )
    
    def perform_update(self, serializer):
        # Extract conventions data from request data
        conventions_data = self.request.data.get('conventions')
        self._verifier_portee(serializer)

        try:
            contact = serializer.save()
        except IntegrityError as exc:
            raise self._integrity_to_validation_error(exc)

        # Handle conventions
        self._handle_conventions(contact, conventions_data)

        # Log activity
        ActivityLogger.log_contact_updated(
            user=self.request.user,
            company=contact.company,
            contact=contact,
            request=self.request
        )

    def perform_destroy(self, instance):
        company = instance.company
        name = instance.get_display_name()
        super().perform_destroy(instance)
        ActivityLogger.log_contact_deleted(
            user=self.request.user, company=company, name=name, request=self.request,
        )

    @action(detail=True, methods=['post'], url_path='assign')
    def assign_contact(self, request, pk=None):
        """Assign contact to a user"""
        contact = self.get_object()
        user_id = request.data.get('user_id')
        
        if not user_id:
            return Response(
                {'error': 'user_id is required'},
                status=status.HTTP_400_BAD_REQUEST
            )
        
        # Verify target user has access to this company
        from apps.users.models import User
        target_user = User.objects.filter(
            id=user_id,
            companies=contact.company
        ).first()
        
        if not target_user:
            return Response(
                {'error': 'User does not have access to this company'},
                status=status.HTTP_400_BAD_REQUEST
            )
        
        contact.assigned_user = target_user
        contact.save()
        
        # Log activity
        ActivityLogger.log_activity(
            user=request.user,
            company=contact.company,
            activity_type='contact_updated',
            description=f'Assigned contact {contact.get_display_name()} to {target_user.get_full_name()}',
            related_object=contact,
            request=request
        )
        
        return Response({
            'message': f'Contact assigned to {target_user.get_full_name()}',
            'contact': ContactSerializer(contact).data
        })
    
    @staticmethod
    def _contact_identifier(contact):
        """Resolve the client's unique identifier for the QR code.

        Priority: matricule fiscal (identifiant unique / matricule complet),
        then customer code, and finally a guaranteed ``CLI-<id>`` fallback so
        every client — existing or new — always has a usable identifier.
        """
        fiscal = getattr(contact, 'fiscal_data', None)
        if fiscal:
            for value in (fiscal.unique_identifier, fiscal.vat_number, fiscal.fiscal_registration):
                if value:
                    return value
        return contact.customer_code or f'CLI-{contact.id}'

    @action(detail=True, methods=['get'], url_path='qrcode')
    def qr_code(self, request, pk=None):
        """Return a PNG QR code containing the client's unique identifier."""
        import io
        import qrcode
        from qrcode.image.pil import PilImage
        from django.http import HttpResponse

        contact = self.get_object()
        identifier = self._contact_identifier(contact)

        img = qrcode.make(identifier, box_size=8, border=2, image_factory=PilImage)
        buffer = io.BytesIO()
        img.save(buffer, format='PNG')

        resp = HttpResponse(buffer.getvalue(), content_type='image/png')
        resp['Content-Disposition'] = f'inline; filename="qrcode_{contact.id}.png"'
        resp['X-Client-Identifier'] = identifier
        return resp


    @action(detail=True, methods=['post'], url_path='anonymize')
    def anonymize(self, request, pk=None):
        """
        Efface les données personnelles du contact, sur demande (RGPD).

        La fiche survit — ses factures en dépendent et une pièce comptable ne
        se réécrit pas — mais elle ne désigne plus personne. Réservé aux rôles
        d'administration : l'opération est irréversible.
        """
        from apps.contacts.gdpr import anonymiser_contact
        from apps.core.permissions import IsCompanyAdmin

        if not IsCompanyAdmin().has_permission(request, self):
            return Response(
                {'error': "Seul un administrateur de la société peut effacer "
                          "les données personnelles d'un contact."},
                status=status.HTTP_403_FORBIDDEN,
            )

        contact = self.get_object()
        if contact.is_anonymized:
            return Response(
                {'error': 'Ce contact a déjà été anonymisé.'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        compte_rendu = anonymiser_contact(
            contact, demande_par=request.user,
            motif=(request.data.get('motif') or '')[:200],
        )
        return Response(compte_rendu, status=status.HTTP_200_OK)


class ContactCategoryViewSet(CompanyFilterMixin, viewsets.ModelViewSet):
    queryset = ContactCategory.objects.all()
    serializer_class = ContactCategorySerializer
    permission_classes = BASE_PERMISSIONS
    ordering = ['sort_order', 'name']


class ContactTagViewSet(CompanyFilterMixin, viewsets.ModelViewSet):
    queryset = ContactTag.objects.all()
    serializer_class = ContactTagSerializer
    permission_classes = BASE_PERMISSIONS
    ordering = ['name']


class ContactDocumentViewSet(CompanyFilterMixin, viewsets.ModelViewSet):
    """
    Documents (contrats, etc.) attached to a contact.

    - **list** (filter by ``?contact=<id>``): documents of the current company.
    - **create** (multipart): upload a file for a contact.
    - **destroy**: delete a document.
    - **download** (``GET .../{id}/download/``): stream the file (inline preview
      or, with ``?download=1``, as an attachment).
    """
    serializer_class = ContactDocumentSerializer
    permission_classes = BASE_PERMISSIONS

    def get_queryset(self):
        # Les documents vivent dans core.Document, rattachés par clé générique.
        # Le filtre par type d'objet est ce qui remplace l'ancienne colonne
        # ``contact_id`` : sans lui, on verrait aussi les documents des sites.
        from django.contrib.contenttypes.models import ContentType
        from apps.core.models import Document

        qs = Document.objects.select_related('uploaded_by').filter(
            content_type=ContentType.objects.get_for_model(Contact))
        company_id = get_request_company_id(self.request)
        if not company_id:
            return qs.none()
        qs = qs.filter(company_id=company_id)
        contact_id = self.request.query_params.get('contact')
        if contact_id:
            qs = qs.filter(object_id=contact_id)
        if entreprises_seulement(self.request):
            qs = qs.filter(object_id__in=Contact.objects.filter(
                company_id=company_id, is_company=True).values('id'))
        return qs.order_by('-created_at', '-id')

    def perform_create(self, serializer):
        company_id = get_request_company_id(self.request, raise_exception=True)
        contact_id = self.request.data.get('contact')
        contacts = Contact.objects.filter(company_id=company_id)
        if entreprises_seulement(self.request):
            contacts = contacts.filter(is_company=True)
        contact = contacts.filter(id=contact_id).first()
        if not contact:
            from rest_framework.exceptions import ValidationError
            raise ValidationError({'contact': "Contact introuvable pour cette société."})
        from django.contrib.contenttypes.models import ContentType

        upload = serializer.validated_data.get('file')
        titre = serializer.validated_data.get('title') or (
            getattr(upload, 'name', '') or 'Document')
        serializer.save(
            company_id=company_id,
            content_type=ContentType.objects.get_for_model(Contact),
            object_id=contact.id,
            uploaded_by=self.request.user,
            title=titre,
            file_size=getattr(upload, 'size', 0) or 0,
            mime_type=getattr(upload, 'content_type', '') or '',
        )

    @action(detail=True, methods=['get'])
    def download(self, request, pk=None):
        import mimetypes
        from django.http import FileResponse, Http404

        document = self.get_object()
        if not document.file:
            raise Http404("Fichier introuvable.")
        as_attachment = request.query_params.get('download') in ('1', 'true', 'yes')
        content_type = mimetypes.guess_type(document.file.name)[0] or 'application/octet-stream'
        import os
        filename = document.title or document.file.name.split('/')[-1]
        ext = os.path.splitext(document.file.name)[1].lower()
        if ext and not filename.lower().endswith(ext.lower()):
            filename = f"{filename}{ext}"
        resp = FileResponse(document.file.open('rb'), content_type=content_type)
        disposition = 'attachment' if as_attachment else 'inline'
        resp['Content-Disposition'] = f'{disposition}; filename="{filename}"'
        return resp
