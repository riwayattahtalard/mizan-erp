"""
Authentification du portail client : un jeton, pas un compte.

Le choix d'origine tient : demander à un client de créer un compte pour
consulter sa facture, c'est s'assurer qu'il ne la consultera pas. Le jeton est
long, révocable, et n'ouvre que le dossier d'un seul contact.

Ce module centralise sa résolution parce que le portail cesse d'être en lecture
seule : dès lors qu'un client peut ouvrir un ticket et y répondre, la moindre
divergence entre deux vérifications de jeton devient une porte d'entrée.
"""
from rest_framework import status
from rest_framework.response import Response

from apps.contacts.models import Contact
from apps.core.fields import lookup

LIEN_INVALIDE = Response(
    {'error': 'Lien invalide ou révoqué.'}, status=status.HTTP_404_NOT_FOUND)


def contact_from_token(token):
    """Contact ouvert par ce jeton, ou ``None``.

    La longueur minimale évite d'interroger la base sur des valeurs qui ne
    peuvent pas être des jetons — un chiffre tapé dans l'URL, un fragment
    tronqué par un client de messagerie.
    """
    if not token or len(token) < 20:
        return None
    # Le jeton est chiffré en base : la recherche passe par son empreinte.
    return lookup(Contact.objects, 'portal_token', token).select_related('company').first()


def refus():
    """Réponse unique pour tout jeton non résolu.

    Un message unique, et le même code, pour « jeton inexistant », « jeton
    révoqué » et « contact supprimé » : les distinguer permettrait de tester la
    validité d'un jeton par différence de réponse.
    """
    return Response({'error': 'Lien invalide ou révoqué.'},
                    status=status.HTTP_404_NOT_FOUND)
