"""
Regression tests for multi-tenant isolation.

These guard the fix that stopped trusting the ``X-Company-ID`` header without
verifying the requesting user actually belongs to the company.
"""
from django.test import TestCase
from rest_framework.test import APIRequestFactory, force_authenticate

from apps.companies.models import Company
from apps.users.models import User, UserCompanyRole
from apps.core.tenant import get_request_company_id, user_has_company_access
from apps.core.permissions import HasCompanyAccess


def _make_company(suffix):
    return Company.objects.create(
        name=f'Company {suffix}',
        legal_name=f'Company {suffix} SARL',
        registration_number=f'RC{suffix}',
        tax_id=f'TAX{suffix}',
    )


class TenantIsolationTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.company_a = _make_company('A')
        cls.company_b = _make_company('B')

        # user_a is an active member of company_a only.
        cls.user_a = User.objects.create_user(
            username='alice', email='alice@example.com', password='pw',
            default_company=cls.company_a,
        )
        UserCompanyRole.objects.create(
            user=cls.user_a, company=cls.company_a, role='company_admin', is_active=True,
        )

        cls.factory = APIRequestFactory()

    def _request(self, user, header_company_id=None):
        request = self.factory.get('/api/v1/contacts/')
        if header_company_id is not None:
            request.META['HTTP_X_COMPANY_ID'] = str(header_company_id)
        force_authenticate(request, user=user)
        request.user = user  # APIRequestFactory does not attach .user on a plain request
        return request

    def test_member_resolves_to_own_company(self):
        request = self._request(self.user_a, header_company_id=self.company_a.id)
        self.assertEqual(get_request_company_id(request), self.company_a.id)

    def test_forged_header_does_not_leak_other_tenant(self):
        # Alice forges company_b's id in the header; she must NOT get company_b.
        request = self._request(self.user_a, header_company_id=self.company_b.id)
        resolved = get_request_company_id(request)
        self.assertNotEqual(resolved, self.company_b.id)
        # Falls back to her own validated default company instead.
        self.assertEqual(resolved, self.company_a.id)

    def test_no_membership_returns_none(self):
        loner = User.objects.create_user(
            username='bob', email='bob@example.com', password='pw',
        )
        request = self._request(loner, header_company_id=self.company_b.id)
        self.assertIsNone(get_request_company_id(request))

    def test_user_has_company_access(self):
        self.assertTrue(user_has_company_access(self.user_a, self.company_a.id))
        self.assertFalse(user_has_company_access(self.user_a, self.company_b.id))

    def test_inactive_role_revokes_access(self):
        UserCompanyRole.objects.filter(user=self.user_a, company=self.company_a).update(is_active=False)
        self.assertFalse(user_has_company_access(self.user_a, self.company_a.id))

    def test_object_permission_blocks_cross_tenant(self):
        class _Obj:
            company_id = self.company_b.id

        request = self._request(self.user_a, header_company_id=self.company_a.id)
        perm = HasCompanyAccess()
        self.assertFalse(perm.has_object_permission(request, None, _Obj()))
