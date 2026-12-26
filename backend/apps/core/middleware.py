# backend/apps/core/middleware.py
from django.utils.deprecation import MiddlewareMixin
from apps.users.models import UserCompanyRole


class CompanyMiddleware(MiddlewareMixin):
    """
    Middleware to set current company context for the user
    """

    def process_request(self, request):
        if request.user.is_authenticated:
            # Get company from header or session
            header_company_id = request.META.get('HTTP_X_COMPANY_ID')
            session_company_id = request.session.get('current_company_id')
            company_id = header_company_id or session_company_id
            

            if company_id:
                try:
                    company_id = int(company_id)
                    # Verify user has access to this company
                    if request.user.companies.filter(id=company_id).exists():
                        request.user.current_company_id = company_id
                    else:
                        # User doesn't have access, use default
                        request.user.current_company_id = request.user.default_company_id
                except (ValueError, TypeError):
                    request.user.current_company_id = request.user.default_company_id
            else:
                request.user.current_company_id = request.user.default_company_id


        return None

class ApiSecurityHeadersMiddleware:
    """En-têtes de sécurité des réponses non HTML (JSON, XML, PDF, fichiers).

    Une réponse d'API n'a jamais à exécuter quoi que ce soit : CSP fermée, pas
    d'intégration en cadre. Si un fichier téléversé contenant du HTML ou du SVG
    est un jour servi avec un mauvais type, le navigateur n'y exécutera rien.
    Les pages HTML (admin, documentation) gardent leur propre politique.
    """

    # Pas de « sandbox » : Chrome refuse alors d'afficher un PDF ouvert directement.
    POLICY = "default-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        content_type = response.get('Content-Type', '')
        if not content_type.startswith('text/html'):
            response.headers.setdefault('Content-Security-Policy', self.POLICY)
            response.headers.setdefault('Cross-Origin-Resource-Policy', 'same-site')
        response.headers.setdefault('Permissions-Policy', 'camera=(), microphone=(), geolocation=(), payment=()')
        return response
