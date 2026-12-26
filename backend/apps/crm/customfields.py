"""Opportunités ouvertes aux champs propres à la société.

Historiquement portées par ``OpportunityField``, propre au CRM. Les définitions
ont été reprises dans le registre commun (migration ``crm.0009``) : le CRM ne
maintient plus son propre système de champs personnalisés.
"""
from apps.customfields import registry

registry.register(
    key='crm.opportunity', label='Opportunité commerciale',
    model_label='crm.Opportunity', module='crm')
