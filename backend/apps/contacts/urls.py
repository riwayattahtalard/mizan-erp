# backend/apps/contacts/urls.py
from django.urls import path, include
from rest_framework.routers import DefaultRouter
from .views import (
    ContactViewSet, ContactCategoryViewSet, ContactTagViewSet, ContactDocumentViewSet,
)

router = DefaultRouter()
# Specific prefixes must be registered before the catch-all '' (ContactViewSet),
# otherwise '/contacts/documents/' would be matched as a contact detail (pk='documents').
router.register(r'documents', ContactDocumentViewSet, basename='contact-document')
router.register(r'categories', ContactCategoryViewSet, basename='contact-category')
router.register(r'tags', ContactTagViewSet, basename='contact-tag')
router.register(r'', ContactViewSet, basename='contact')

urlpatterns = [
    path('', include(router.urls)),
]
