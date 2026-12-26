# backend/apps/companies/views.py
from rest_framework import viewsets, status
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated
from django.db.models import Count, Sum
from .models import Company
from .serializers import CompanySerializer
from apps.core.permissions import BASE_PERMISSIONS, HasCompanyAccess, HasModuleAccess
from apps.core.mixins import CompanyFilterMixin
from apps.core.utils import ActivityLogger
from apps.users.models import UserCompanyRole


class CompanyViewSet(CompanyFilterMixin, viewsets.ModelViewSet):
    """
    ViewSet for managing companies.

    Provides CRUD operations for companies with filtering, searching, and ordering capabilities.

    - **list**: Get all companies with optional filtering
    - **create**: Create a new company
    - **retrieve**: Get a specific company by ID
    - **update**: Update a company
    - **partial_update**: Partially update a company
    - **destroy**: Delete a company
    """
    serializer_class = CompanySerializer
    permission_classes = BASE_PERMISSIONS

    # Routes indispensables au démarrage de l'application, quelles que soient
    # les sections accordées : le client a besoin de la liste de SES sociétés
    # et de l'abonnement de la société courante avant d'afficher quoi que ce
    # soit. Sans cette exemption, un utilisateur restreint (sections
    # « Clients » seulement, par exemple) recevait deux 403 au démarrage et se
    # retrouvait renvoyé à l'écran de connexion — la fonctionnalité de
    # permissions par section était donc inutilisable en pratique.
    #
    # Le cloisonnement des données reste entier : ``get_queryset`` ne rend que
    # les sociétés de l'utilisateur, et l'écriture (création, modification,
    # réglages) demeure soumise aux sections et à ``IsCompanyAdmin``.
    BOOTSTRAP_ACTIONS = frozenset({'list', 'retrieve', 'entitlements', 'switch'})

    @property
    def required_modules(self):
        if getattr(self, 'action', None) in self.BOOTSTRAP_ACTIONS:
            return set()
        return {'my_companies'}

    def get_queryset(self):
        if self.request.user.is_superuser:
            return Company.objects.all()
        return self.request.user.companies.all()
    
    def perform_create(self, serializer):
        """Create new company and assign creator as admin"""
        company = serializer.save(created_by=self.request.user)
        
        # Create admin role for creator
        UserCompanyRole.objects.create(
            user=self.request.user,
            company=company,
            role='company_admin',
            created_by=self.request.user
        )
        
        # Set as default company if user has no default
        if not self.request.user.default_company:
            self.request.user.default_company = company
            self.request.user.save()
        
        # Log activity
        ActivityLogger.log_activity(
            user=self.request.user,
            company=company,
            activity_type='company_created',
            description=f'Created company: {company.name}',
            request=self.request
        )
    
    @action(detail=True, methods=['post'], url_path='switch')
    def switch_company(self, request, pk=None):
        """Switch user's current company context"""
        company = self.get_object()
        
        # Verify user has access
        if not request.user.companies.filter(id=company.id).exists():
            return Response(
                {'error': 'No access to this company'}, 
                status=status.HTTP_403_FORBIDDEN
            )
        
        # Update session/user context
        request.session['current_company_id'] = company.id
        request.user.last_login_company = company
        request.user.save()
        
        # Log activity
        ActivityLogger.log_company_switched(
            user=request.user,
            company=company,
            request=request
        )
        
        return Response({
            'message': f'Switched to {company.name}',
            'company': CompanySerializer(company, context={'request': request}).data
        })
    
    @action(detail=True, methods=['get'], url_path='entitlements')
    def entitlements(self, request, pk=None):
        """
        Tout ce que la société a souscrit : applications, plan, fonctionnalités,
        quotas.

        Permet à une app mobile de revérifier l'abonnement en cours de session
        (résiliation, ajout de l'app Admin) sans forcer une reconnexion, et au
        frontend web de piloter menus et boutons sans dupliquer la grille
        tarifaire côté client.

        Les clés ``apps`` / ``labels`` / ``current_app`` / ``has_access`` sont
        conservées telles quelles : les apps mobiles déjà déployées les lisent.
        """
        from apps.companies.entitlements import CLIENT_APPS, get_company_apps, get_request_app
        from apps.companies.features import describe_company

        company = self.get_object()
        allowed = get_company_apps(company.id)
        apps = sorted(CLIENT_APPS) if allowed is None else sorted(allowed)
        current = get_request_app(request)
        payload = {
            'apps': apps,
            'labels': {key: CLIENT_APPS[key] for key in apps},
            'current_app': current,
            'has_access': current in apps,
        }
        payload.update(describe_company(company.id))
        return Response(payload)

    @action(detail=True, methods=['get'], url_path='dashboard')
    def dashboard(self, request, pk=None):
        """Get company dashboard metrics"""
        company = self.get_object()
        
        # Calculate metrics
        metrics = {
            'total_contacts': company.contacts.filter(active=True).count(),
            'total_customers': company.contacts.filter(is_customer=True, active=True).count(),
            'total_sites': company.sites.filter(status='active').count(),
            'active_contracts': company.contracts.filter(status='active').count(),
            'total_invoiced': company.contracts.aggregate(
                total=Sum('total_invoiced')
            )['total'] or 0,
            'active_users': company.get_active_users_count(),
        }
        
        # Recent activities
        recent_activities = company.activities.select_related('user').order_by('-timestamp')[:10]
        activities_data = [{
            'type': activity.activity_type,
            'description': activity.description,
            'user': activity.user.get_full_name(),
            'timestamp': activity.timestamp
        } for activity in recent_activities]
        
        return Response({
            'company': CompanySerializer(company, context={'request': request}).data,
            'metrics': metrics,
            'recent_activities': activities_data
        })
    
    @action(detail=True, methods=['post'], url_path='email-test')
    def email_test(self, request, pk=None):
        """Envoie un email de test à l'utilisateur connecté avec la config donnée.

        Le corps peut contenir ``settings`` (non sauvegardés) pour tester avant
        d'enregistrer, et ``to`` (destinataire) ; sans ``to``, l'email part vers
        l'adresse de l'utilisateur connecté.
        """
        from django.core.validators import validate_email
        from django.core.exceptions import ValidationError as DjangoValidationError
        from apps.core.emailing import send_company_email, EmailNotConfigured
        from .secrets import SECRET_KEYS, restore_blob
        from .serializers import is_company_admin

        company = self.get_object()
        # Tester une configuration SMTP arbitraire, c'est se servir du serveur
        # comme relais et sonder des hôtes : réservé à l'administrateur.
        if not is_company_admin(request, company):
            return Response({'error': 'Permission denied'}, status=status.HTTP_403_FORBIDDEN)

        to = (request.data.get('to') or request.user.email or '').strip()
        if not to:
            return Response({'error': "Aucun destinataire : saisissez une adresse email."},
                            status=status.HTTP_400_BAD_REQUEST)
        try:
            validate_email(to)
        except DjangoValidationError:
            return Response({'error': f"Adresse email invalide : {to}"},
                            status=status.HTTP_400_BAD_REQUEST)

        override = request.data.get('settings')
        if isinstance(override, dict):
            # Le formulaire renvoie le mot de passe masqué : on lui resubstitue
            # celui qui est enregistré, sinon le test échouerait toujours.
            company.email_settings = restore_blob(  # en mémoire seulement, pas de save()
                override, company.email_settings, SECRET_KEYS['email_settings'])

        try:
            send_company_email(
                company, to,
                subject=f"Email de test — {company.name}",
                body=("Ceci est un email de test envoyé depuis Mizan.\n"
                      "Si vous le recevez, la configuration d'envoi de la société "
                      f"« {company.name} » fonctionne correctement."),
            )
        except EmailNotConfigured as exc:
            return Response({'error': str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        except Exception as exc:
            return Response({'error': f"Échec de l'envoi : {exc}"},
                            status=status.HTTP_400_BAD_REQUEST)
        return Response({'message': f'Email de test envoyé à {to}.'})

    @action(detail=True, methods=['post'], url_path='pdf-preview')
    def pdf_preview(self, request, pk=None):
        """Render a sample invoice/devis PDF with the given (unsaved) pdf_settings.

        Used by the PDF customization panel for a live preview. Reuses the
        company's latest real document so the preview matches its own data.
        """
        from django.http import HttpResponse
        from apps.billing.models import Invoice, SalesOrder
        from apps.billing.services import InvoiceService, SalesOrderService

        company = self.get_object()
        doc_type = request.data.get('doc_type', 'invoice')
        override = request.data.get('settings', {})
        if not isinstance(override, dict):
            override = {}

        if doc_type == 'sales_order':
            doc = SalesOrder.objects.filter(company=company).order_by('-id').first()
            renderer = SalesOrderService.generate_pdf
        else:
            doc = Invoice.objects.filter(company=company).order_by('-id').first()
            renderer = InvoiceService.generate_pdf

        if not doc:
            return Response(
                {'error': 'no_sample',
                 'detail': "Aucun document exemple pour cette société. Créez d'abord une facture ou un devis."},
                status=status.HTTP_404_NOT_FOUND)

        pdf, _ = renderer(doc, pdf_override=override)
        if not pdf:
            return Response({'error': 'render_failed'}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)
        return HttpResponse(pdf, content_type='application/pdf')