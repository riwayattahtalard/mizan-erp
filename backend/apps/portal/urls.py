from django.urls import path

from apps.portal import views

# Toutes les routes sont publiques et authentifiées par le jeton du contact.
urlpatterns = [
    path('<str:token>/tickets/', views.portal_tickets, name='portal-tickets'),
    path('<str:token>/tickets/<int:ticket_id>/', views.portal_ticket_detail,
         name='portal-ticket-detail'),
    path('<str:token>/tickets/<int:ticket_id>/reply/', views.portal_ticket_reply,
         name='portal-ticket-reply'),
    path('<str:token>/contracts/', views.portal_contracts, name='portal-contracts'),
    path('<str:token>/interventions/', views.portal_interventions,
         name='portal-interventions'),
    path('<str:token>/documents/', views.portal_documents, name='portal-documents'),
]
