"""
Authentification par clé d'API.

La clé n'est pas une identité nouvelle : elle emprunte celle d'un utilisateur,
dans une société. Tout ce que l'application vérifie déjà — appartenance,
sections autorisées, fonctionnalités de l'offre — continue de s'appliquer sans
qu'on ait à le réécrire. Une clé qui aurait ses propres droits serait un second
système d'autorisation à maintenir, et donc un second à oublier de corriger.
"""
import logging

from django.utils import timezone
from django.utils.crypto import constant_time_compare
from rest_framework import authentication, exceptions

from apps.publicapi.models import KEY_PREFIX, ApiKey, hash_secret
from apps.core.request_ip import client_ip

logger = logging.getLogger(__name__)

# Fenêtre d'écriture de ``last_used_at``. Sans elle, chaque appel écrirait en
# base : une intégration qui interroge toutes les secondes doublerait le
# nombre d'écritures de l'application pour une information indicative.
_TRACE_INTERVAL = 300      # secondes


class ApiKeyAuthentication(authentication.BaseAuthentication):
    """``Authorization: Bearer mzn_live_<id>.<secret>`` ou en-tête ``X-Api-Key``."""

    keyword = 'Bearer'

    def authenticate(self, request):
        brut = self._lire(request)
        if not brut:
            return None

        token_id, _, secret = brut[len(KEY_PREFIX):].partition('.')
        if not token_id or not secret:
            raise exceptions.AuthenticationFailed("Clé d'API mal formée.")

        cle = ApiKey.objects.select_related('user', 'company').filter(
            token_id=token_id,
        ).first()
        # Message identique dans tous les cas de refus : distinguer « clé
        # inconnue » de « secret faux » indiquerait à un attaquant quels
        # identifiants existent.
        if cle is None or not constant_time_compare(cle.secret_hash, hash_secret(secret)):
            raise exceptions.AuthenticationFailed("Clé d'API invalide.")

        if not cle.is_active:
            raise exceptions.AuthenticationFailed(
                "Clé d'API révoquée." if cle.revoked_at else "Clé d'API expirée.",
            )
        if not cle.user.is_active:
            raise exceptions.AuthenticationFailed("Compte associé désactivé.")

        from apps.core.tenant import user_has_company_access
        if not user_has_company_access(cle.user, cle.company_id):
            # L'utilisateur a quitté la société depuis l'émission de la clé.
            # La clé doit mourir avec son accès, pas lui survivre.
            raise exceptions.AuthenticationFailed(
                "Le compte associé n'a plus accès à cette société.",
            )

        # La société de la clé devient celle de la requête, sans passer par
        # l'en-tête : ``get_request_company_id`` revalide l'appartenance.
        cle.user.current_company_id = cle.company_id
        request.api_key = cle
        self._tracer(cle, request)
        return (cle.user, cle)

    def authenticate_header(self, request):
        return self.keyword

    def _lire(self, request):
        entete = request.META.get('HTTP_AUTHORIZATION', '')
        if entete.startswith(f'{self.keyword} '):
            valeur = entete[len(self.keyword) + 1:].strip()
            return valeur if valeur.startswith(KEY_PREFIX) else None
        valeur = request.META.get('HTTP_X_API_KEY', '').strip()
        return valeur if valeur.startswith(KEY_PREFIX) else None

    def _tracer(self, cle, request):
        maintenant = timezone.now()
        if cle.last_used_at and (maintenant - cle.last_used_at).total_seconds() < _TRACE_INTERVAL:
            return
        ip = client_ip(request)
        ApiKey.objects.filter(pk=cle.pk).update(last_used_at=maintenant, last_used_ip=ip or None)
