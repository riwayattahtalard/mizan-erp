# backend/apps/companies/tests_features.py
"""
Tests du moteur d'entitlements : résolution plan + dérogations, quotas,
permission ``HasFeature`` et exposition par l'API.
"""
from datetime import date, timedelta

from django.core.exceptions import ValidationError
from rest_framework.test import APIRequestFactory, force_authenticate
from rest_framework.views import APIView

from apps.companies.features import (
    FEATURES, HIDDEN, PLAN_FEATURES, PLAN_ORDER, TEASER,
    company_has_feature, describe_company, feature_state, get_company_features,
    get_quota, normalize_overrides, quota_exceeded, required_plan, resolve_features,
)
from apps.core.permissions import HasFeature
from apps.core.tests.crud_base import CompanyAPITestCase


class PlanMatrixTests(CompanyAPITestCase):
    """La grille elle-même : cohérence interne, indépendamment des données."""

    def test_plans_are_cumulative(self):
        for lower, higher in zip(PLAN_ORDER, PLAN_ORDER[1:]):
            self.assertTrue(
                PLAN_FEATURES[lower] <= PLAN_FEATURES[higher],
                f"Le plan {higher} doit inclure tout {lower}",
            )

    def test_every_planned_feature_is_declared(self):
        """Une clé de plan absente du registre serait invisible et invérifiable."""
        for plan, keys in PLAN_FEATURES.items():
            unknown = sorted(set(keys) - set(FEATURES))
            self.assertEqual(unknown, [], f"{plan} référence des clés inconnues : {unknown}")

    def test_every_feature_is_sold_in_some_plan(self):
        """Une fonctionnalité qu'aucun plan n'inclut ne se vendrait jamais."""
        orphans = [key for key in FEATURES if required_plan(key) is None]
        self.assertEqual(orphans, [])

    def test_required_plan_is_the_lowest_one(self):
        self.assertEqual(required_plan('billing.core'), 'free')
        self.assertEqual(required_plan('billing.reminders'), 'starter')
        self.assertEqual(required_plan('projects.time'), 'professional')
        self.assertEqual(required_plan('platform.api'), 'enterprise')


class ResolutionTests(CompanyAPITestCase):

    def test_plan_defines_the_baseline(self):
        self.assertIn('billing.core', resolve_features('free'))
        self.assertNotIn('billing.reminders', resolve_features('free'))
        self.assertIn('billing.reminders', resolve_features('starter'))

    def test_override_grants_a_feature_above_the_plan(self):
        active = resolve_features('starter', {'billing.esign': {'enabled': True}})
        self.assertIn('billing.esign', active)

    def test_override_revokes_a_feature_included_in_the_plan(self):
        active = resolve_features('professional', {'stock.core': {'enabled': False}})
        self.assertNotIn('stock.core', active)

    def test_expired_override_is_ignored(self):
        yesterday = (date.today() - timedelta(days=1)).isoformat()
        active = resolve_features('starter', {
            'billing.esign': {'enabled': True, 'until': yesterday},
        })
        self.assertNotIn('billing.esign', active)

    def test_override_valid_until_today_still_applies(self):
        active = resolve_features('starter', {
            'billing.esign': {'enabled': True, 'until': date.today().isoformat()},
        })
        self.assertIn('billing.esign', active)

    def test_unknown_plan_falls_back_to_default(self):
        self.assertEqual(resolve_features('legacy-plan'), set(PLAN_FEATURES['starter']))


class CompanyResolutionTests(CompanyAPITestCase):

    def test_company_features_follow_its_plan(self):
        self.company.plan = 'free'
        self.company.save(update_fields=['plan'])
        self.assertTrue(company_has_feature(self.company.id, 'billing.core'))
        self.assertFalse(company_has_feature(self.company.id, 'billing.reminders'))

    def test_inactive_company_has_nothing(self):
        self.company.is_active = False
        self.company.save(update_fields=['is_active'])
        self.assertEqual(get_company_features(self.company.id), set())

    def test_unknown_company_has_nothing(self):
        self.assertEqual(get_company_features(999999), set())

    def test_state_reports_the_source_of_the_grant(self):
        self.company.plan = 'starter'
        self.company.feature_overrides = {'billing.esign': {'enabled': True}}
        self.company.save(update_fields=['plan', 'feature_overrides'])

        granted = feature_state(self.company.id, 'billing.esign')
        self.assertTrue(granted['enabled'])
        self.assertEqual(granted['source'], 'override')

        included = feature_state(self.company.id, 'billing.reminders')
        self.assertTrue(included['enabled'])
        self.assertEqual(included['source'], 'plan')

    def test_missing_feature_reports_how_to_get_it(self):
        self.company.plan = 'starter'
        self.company.save(update_fields=['plan'])
        state = feature_state(self.company.id, 'projects.time')
        self.assertFalse(state['enabled'])
        self.assertEqual(state['mode'], TEASER)
        self.assertEqual(state['required_plan'], 'professional')

    def test_feature_below_its_visibility_plan_is_hidden(self):
        """On ne vante pas la gestion de projet à un indépendant seul."""
        self.company.plan = 'free'
        self.company.save(update_fields=['plan'])
        self.assertEqual(feature_state(self.company.id, 'projects.time')['mode'], HIDDEN)

    def test_feature_cut_by_override_is_hidden_not_teased(self):
        """Ce que l'éditeur retire ne se remet pas en vitrine à vendre."""
        self.company.plan = 'professional'
        self.company.feature_overrides = {'pos.core': {'enabled': False}}
        self.company.save(update_fields=['plan', 'feature_overrides'])
        state = feature_state(self.company.id, 'pos.core')
        self.assertFalse(state['enabled'])
        self.assertEqual(state['mode'], HIDDEN)

    def test_unknown_key_is_denied_not_crashed(self):
        state = feature_state(self.company.id, 'billing.teleportation')
        self.assertFalse(state['enabled'])
        self.assertEqual(state['mode'], HIDDEN)


class OverrideValidationTests(CompanyAPITestCase):

    def test_boolean_shorthand_is_expanded(self):
        self.assertEqual(normalize_overrides({'billing.esign': True}),
                         {'billing.esign': {'enabled': True}})

    def test_unknown_key_is_rejected(self):
        with self.assertRaises(ValueError):
            normalize_overrides({'billing.nope': True})

    def test_bad_date_is_rejected(self):
        with self.assertRaises(ValueError):
            normalize_overrides({'billing.esign': {'enabled': True, 'until': 'bientôt'}})

    def test_model_clean_rejects_unknown_key(self):
        self.company.feature_overrides = {'inexistant': True}
        with self.assertRaises(ValidationError):
            self.company.full_clean()


class QuotaTests(CompanyAPITestCase):

    def test_quota_comes_from_the_plan(self):
        self.company.plan = 'free'
        self.company.save(update_fields=['plan'])
        self.assertEqual(get_quota(self.company.id, 'sales_documents_per_month'), 20)
        self.assertTrue(quota_exceeded(self.company.id, 'sales_documents_per_month', 20))
        self.assertFalse(quota_exceeded(self.company.id, 'sales_documents_per_month', 19))

    def test_unlimited_quota_never_blocks(self):
        self.company.plan = 'enterprise'
        self.company.save(update_fields=['plan'])
        self.assertIsNone(get_quota(self.company.id, 'users'))
        self.assertFalse(quota_exceeded(self.company.id, 'users', 10_000))

    def test_user_limit_is_enforced_from_the_grid(self):
        self.company.plan = 'free'  # 1 utilisateur, déjà consommé par l'admin
        self.company.save(update_fields=['plan'])
        self.assertFalse(self.company.can_add_users())

        self.company.plan = 'starter'
        self.company.save(update_fields=['plan'])
        self.assertTrue(self.company.can_add_users())

    def test_negotiated_limit_overrides_the_grid(self):
        from django.utils.timezone import now

        from apps.companies.models import CompanySubscription
        CompanySubscription.objects.create(
            company=self.company, plan='starter', status='active',
            started_at=now(), current_period_start=now(), current_period_end=now(),
            user_limit=50,
        )
        self.company.plan = 'starter'
        self.company.save(update_fields=['plan'])
        self.assertEqual(get_quota(self.company.id, 'users'), 50)


class HasFeaturePermissionTests(CompanyAPITestCase):

    def _view(self, permission, required=None):
        class _View(APIView):
            permission_classes = [permission]
            required_features = required

            def get(self, request):
                from rest_framework.response import Response
                return Response({'ok': True})

            post = get

        return _View.as_view()

    def _request(self, method='get'):
        factory = APIRequestFactory()
        request = getattr(factory, method)('/x/', HTTP_X_COMPANY_ID=str(self.company.id))
        force_authenticate(request, user=self.user)
        return request

    def test_granted_feature_passes(self):
        self.company.plan = 'professional'
        self.company.save(update_fields=['plan'])
        response = self._view(HasFeature('projects.time'))(self._request())
        self.assertEqual(response.status_code, 200)

    def test_missing_feature_is_refused_with_a_readable_message(self):
        self.company.plan = 'starter'
        self.company.save(update_fields=['plan'])
        response = self._view(HasFeature('projects.time'))(self._request())
        self.assertEqual(response.status_code, 403)
        self.assertIn('Suivi du temps', str(response.data['detail']))

    def test_declarative_attribute_is_honoured(self):
        from apps.core.permissions import HasFeatureAccess
        self.company.plan = 'starter'
        self.company.save(update_fields=['plan'])
        view = self._view(HasFeatureAccess, required=['projects.core'])
        self.assertEqual(view(self._request()).status_code, 403)

    def test_per_method_requirement_only_restricts_writes(self):
        from apps.core.permissions import HasFeatureAccess
        self.company.plan = 'starter'
        self.company.save(update_fields=['plan'])
        view = self._view(HasFeatureAccess, required={'POST': ['projects.core']})
        self.assertEqual(view(self._request('get')).status_code, 200)
        self.assertEqual(view(self._request('post')).status_code, 403)

    def test_view_without_requirement_is_untouched(self):
        from apps.core.permissions import HasFeatureAccess
        self.assertEqual(self._view(HasFeatureAccess)(self._request()).status_code, 200)


class EntitlementsAPITests(CompanyAPITestCase):

    def test_endpoint_exposes_plan_features_and_quotas(self):
        self.company.plan = 'professional'
        self.company.feature_overrides = {'platform.api': {'enabled': True}}
        self.company.save(update_fields=['plan', 'feature_overrides'])

        response = self.client.get(f'/api/v1/companies/{self.company.id}/entitlements/')
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.data['plan'], 'professional')
        self.assertEqual(response.data['plan_label'], 'Mizan Business')
        self.assertIn('projects.time', response.data['features'])
        self.assertIn('platform.api', response.data['features'])
        self.assertEqual(response.data['quotas']['users'], 15)
        # Rétrocompatibilité : les apps mobiles déployées lisent ces clés.
        self.assertIn('apps', response.data)
        self.assertIn('current_app', response.data)

    def test_states_carry_the_upsell_for_missing_features(self):
        self.company.plan = 'starter'
        self.company.save(update_fields=['plan'])
        response = self.client.get(f'/api/v1/companies/{self.company.id}/entitlements/')
        state = response.data['states']['projects.time']
        self.assertFalse(state['enabled'])
        self.assertEqual(state['required_plan'], 'professional')

    def test_client_cannot_grant_itself_a_plan_or_a_feature(self):
        """Le nerf de la guerre : l'abonnement ne se modifie pas depuis l'app."""
        response = self.client.patch(
            f'/api/v1/companies/{self.company.id}/',
            {'plan': 'enterprise', 'feature_overrides': {'platform.branding': True}},
            format='json',
        )
        self.assertEqual(response.status_code, 200, response.content)
        self.company.refresh_from_db()
        self.assertNotEqual(self.company.plan, 'enterprise')
        self.assertEqual(self.company.feature_overrides, {})


class DescribeTests(CompanyAPITestCase):

    def test_hidden_and_unavailable_features_stay_out_of_the_payload(self):
        self.company.plan = 'free'
        self.company.save(update_fields=['plan'])
        states = describe_company(self.company.id)['states']
        self.assertNotIn('projects.time', states)      # masquée à ce plan
        self.assertIn('billing.reminders', states)     # à vendre : on l'affiche
        self.assertIn('billing.core', states)          # acquise
