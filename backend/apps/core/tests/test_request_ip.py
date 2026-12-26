"""L'IP enregistrée comme preuve ne doit pas pouvoir être choisie par le client."""
from django.test import SimpleTestCase
from rest_framework.test import APIRequestFactory

from apps.core.request_ip import client_ip


class ClientIpTests(SimpleTestCase):

    def _request(self, **meta):
        return APIRequestFactory().get('/x/', **meta)

    def test_sans_proxy_l_adresse_de_connexion_fait_foi(self):
        self.assertEqual(client_ip(self._request(REMOTE_ADDR='41.229.1.1')), '41.229.1.1')

    def test_en_tete_force_par_un_client_direct_ignore(self):
        request = self._request(REMOTE_ADDR='41.229.1.1', HTTP_X_FORWARDED_FOR='1.2.3.4')
        self.assertEqual(client_ip(request), '41.229.1.1')

    def test_derriere_nginx_le_dernier_saut_fait_foi(self):
        # nginx ajoute l'adresse réelle après celle que le client a forgée.
        request = self._request(REMOTE_ADDR='172.18.0.5',
                                HTTP_X_FORWARDED_FOR='1.2.3.4, 41.229.1.1')
        self.assertEqual(client_ip(request), '41.229.1.1')

    def test_requete_absente(self):
        self.assertEqual(client_ip(None), '')
