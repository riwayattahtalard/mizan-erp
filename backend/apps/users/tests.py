# backend/apps/users/tests.py
"""Tests de l'API auth/utilisateurs : login JWT, profil et portée des listes."""
from apps.core.tests.crud_base import CompanyAPITestCase, make_admin, make_company
from apps.users.models import User


class AuthAPITests(CompanyAPITestCase):

    def test_login_returns_jwt_pair(self):
        response = self.client.post('/api/v1/auth/login/', {
            'username': 'admin_a', 'password': 'pw',
        }, format='json')
        self.assertEqual(response.status_code, 200, response.content)
        self.assertIn('access', response.data)
        self.assertIn('refresh', response.data)

    def test_login_rejects_bad_password(self):
        response = self.client.post('/api/v1/auth/login/', {
            'username': 'admin_a', 'password': 'wrong',
        }, format='json')
        self.assertEqual(response.status_code, 401)

    def test_profile_read_and_update(self):
        response = self.client.get('/api/v1/auth/users/profile/')
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.data['username'], 'admin_a')

        response = self.client.patch('/api/v1/auth/users/profile/', {
            'first_name': 'Oussema',
        }, format='json')
        self.assertEqual(response.status_code, 200, response.content)
        self.user.refresh_from_db()
        self.assertEqual(self.user.first_name, 'Oussema')


class UserListScopeTests(CompanyAPITestCase):

    def test_user_list_excludes_other_companies(self):
        response = self.client.get('/api/v1/auth/users/')
        self.assertEqual(response.status_code, 200, response.content)
        usernames = {row['username'] for row in self._results(response.data)}
        self.assertIn('admin_a', usernames)
        self.assertNotIn('admin_b', usernames)


class CompanyScopeTests(CompanyAPITestCase):
    BASE = '/api/v1/companies/'

    def test_company_list_scoped_to_memberships(self):
        response = self.client.get(self.BASE)
        self.assertEqual(response.status_code, 200, response.content)
        ids = {row['id'] for row in self._results(response.data)}
        self.assertIn(self.company.id, ids)
        self.assertNotIn(self.other_company.id, ids)

    def test_company_update(self):
        response = self.client.patch(f'{self.BASE}{self.company.id}/', {
            'name': 'Company A Renommée',
        }, format='json')
        self.assertEqual(response.status_code, 200, response.content)
        self.company.refresh_from_db()
        self.assertEqual(self.company.name, 'Company A Renommée')
