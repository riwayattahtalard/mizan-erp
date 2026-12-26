# backend/apps/core/exceptions.py
from rest_framework.views import exception_handler
from rest_framework.response import Response
from rest_framework import status


def custom_exception_handler(exc, context):
    """Gestionnaire DRF : le format standard, plus les refus de suppression.

    Une suppression refusée n'est pas une panne : sans ce gestionnaire, une
    pièce sous conservation (``ProtectedRecord``) ou un objet encore référencé
    (``ProtectedError``, clé étrangère PROTECT) remontait en 500 et en page
    HTML. On répond 409 avec un message qui dit quel geste remplace la
    suppression — un refus sans issue pousse à contourner. Tout le reste garde
    le format DRF que l'écran et les tests lisent.
    """
    from django.db.models import ProtectedError
    from apps.core.retention import ProtectedRecord

    if isinstance(exc, ProtectedRecord):
        return Response(
            {'error': str(exc), 'code': 'protected_record'},
            status=status.HTTP_409_CONFLICT,
        )
    if isinstance(exc, ProtectedError):
        usages = sorted({obj._meta.verbose_name for obj in exc.protected_objects})
        return Response(
            {'error': "Suppression impossible : cet élément est encore utilisé ("
                      + ', '.join(str(u) for u in usages)
                      + "). Archivez-le plutôt.",
             'code': 'protected_error'},
            status=status.HTTP_409_CONFLICT,
        )
    return exception_handler(exc, context)


class CompanyAccessDenied(Exception):
    """Exception raised when user doesn't have access to company"""
    pass


class InsufficientPermissions(Exception):
    """Exception raised when user doesn't have required permissions"""
    pass


# backend/apps/core/pagination.py
from rest_framework.pagination import PageNumberPagination


class StandardPagination(PageNumberPagination):
    """Standard pagination for all API endpoints"""
    
    page_size = 25
    page_size_query_param = 'page_size'
    max_page_size = 100
    
    def get_paginated_response(self, data):
        return Response({
            'count': self.page.paginator.count,
            'next': self.get_next_link(),
            'previous': self.get_previous_link(),
            'results': data
        })


class LargePagination(PageNumberPagination):
    """Pagination for endpoints with potentially large datasets"""
    
    page_size = 50
    page_size_query_param = 'page_size'
    max_page_size = 200
    
    def get_paginated_response(self, data):
        return Response({
            'count': self.page.paginator.count,
            'next': self.get_next_link(),
            'previous': self.get_previous_link(),
            'results': data
        })


