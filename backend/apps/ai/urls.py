# backend/apps/ai/urls.py
from django.urls import path

from apps.ai import views

urlpatterns = [
    path('status/', views.ai_status, name='ai-status'),
    path('chat/', views.ai_chat, name='ai-chat'),
    # Briefing du matin, préparé de nuit (jamais calculé à la volée).
    path('briefing/today/', views.ai_briefing_today, name='ai-briefing-today'),
    # Actions proposées par l'assistant : rien ne s'écrit sans passer par là.
    path('actions/', views.ai_action_history, name='ai-actions'),
    # Scan d'une facture fournisseur : lecture locale, puis proposition.
    path('ocr/facture-achat/', views.ai_ocr_purchase_invoice, name='ai-ocr-purchase-invoice'),
    path('actions/<int:action_id>/confirm/', views.ai_action_confirm, name='ai-action-confirm'),
    path('actions/<int:action_id>/cancel/', views.ai_action_cancel, name='ai-action-cancel'),
]
