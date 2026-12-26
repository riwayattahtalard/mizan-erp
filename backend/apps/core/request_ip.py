"""
Adresse IP du client, telle qu'on peut la défendre.

Elle sert de preuve (signature électronique d'un devis, journal d'audit,
dernière utilisation d'une clé d'API) : elle ne doit pas pouvoir être choisie
par le client. Or nginx *ajoute* l'adresse réelle à la fin de
``X-Forwarded-For`` (``$proxy_add_x_forwarded_for``) : la première valeur est
celle que le client a envoyée lui-même. Les cinq copies de ce calcul la
prenaient toutes.

Règle : l'en-tête n'est cru que si la requête arrive d'un proxy interne
(adresse non publique : réseau Docker, boucle locale), et c'est alors le
dernier saut — celui posé par notre nginx — qui fait foi. Une requête qui
arrive directement d'Internet est jugée sur ``REMOTE_ADDR``.
"""
import ipaddress


def _is_internal(address):
    try:
        return not ipaddress.ip_address(address).is_global
    except ValueError:
        return False


def client_ip(request):
    """IP du client (64 caractères au plus), ou chaîne vide si inconnue."""
    if request is None:
        return ''
    remote = (request.META.get('REMOTE_ADDR') or '').strip()
    forwarded = request.META.get('HTTP_X_FORWARDED_FOR', '')
    if forwarded and _is_internal(remote):
        dernier = forwarded.split(',')[-1].strip()
        if dernier:
            return dernier[:64]
    return remote[:64]
