# backend/apps/accounting/tests/test_assets.py
"""
Immobilisations : plan d'amortissement linéaire, dotation annuelle, cession.

Le piège d'un plan d'amortissement, ce sont les bords : le prorata de la
première année, l'arrondi de la dernière, et le fait qu'une dotation déjà
comptabilisée ne doit jamais être recalculée.
"""
from datetime import date
from decimal import Decimal

from django.test import TestCase

from apps.companies.models import Company
from apps.core.tests.crud_base import CompanyAPITestCase
from apps.accounting.models import FixedAsset, JournalEntry, LedgerAccount
from apps.accounting.services import assets as asset_services
from apps.accounting.tests.test_posting_extended import seed_accounts, entry_codes


class DepreciationScheduleTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.company = Company.objects.create(
            name='IMMO', legal_name='IMMO SARL',
            registration_number='RC-IM', tax_id='TAX-IM',
        )
        seed_accounts(cls.company)
        cls.accounts = asset_services.default_accounts(cls.company)

    def _asset(self, cost='12000.000', duration=5, in_service=date(2026, 1, 1), salvage='0.000'):
        return FixedAsset.objects.create(
            company=self.company, name='Camionnette', reference='VEH-01',
            acquisition_date=in_service, in_service_date=in_service,
            acquisition_cost=Decimal(cost), salvage_value=Decimal(salvage),
            duration_years=duration, **self.accounts,
        )

    def test_full_year_schedule_is_evenly_split(self):
        asset = self._asset()
        lines, _ = asset_services.build_schedule(asset)

        self.assertEqual(len(lines), 5)
        self.assertEqual([l.year for l in lines], [2026, 2027, 2028, 2029, 2030])
        for line in lines:
            self.assertEqual(line.amount, Decimal('2400.000'))
        self.assertEqual(lines[-1].accumulated, Decimal('12000.000'))
        self.assertEqual(lines[-1].net_book_value, Decimal('0.000'))

    def test_prorata_temporis_on_the_first_year(self):
        """Mise en service au 1er juillet : la première annuité est réduite."""
        asset = self._asset(in_service=date(2026, 7, 1))
        lines, _ = asset_services.build_schedule(asset)

        # 184 jours sur 365 d'une annuité de 2 400.
        self.assertEqual(lines[0].year, 2026)
        self.assertEqual(lines[0].amount, Decimal('1209.863'))
        self.assertEqual(lines[1].amount, Decimal('2400.000'))
        # Le plan déborde sur une sixième année pour absorber le reliquat.
        self.assertEqual(len(lines), 6)
        self.assertEqual(lines[-1].accumulated, Decimal('12000.000'))

    def test_the_plan_never_exceeds_the_depreciable_base(self):
        asset = self._asset(in_service=date(2026, 9, 15))
        lines, _ = asset_services.build_schedule(asset)
        total = sum(line.amount for line in lines)
        self.assertEqual(total, Decimal('12000.000'))
        self.assertTrue(all(line.amount > 0 for line in lines))

    def test_salvage_value_is_excluded_from_the_base(self):
        asset = self._asset(cost='10000.000', duration=4, salvage='2000.000')
        lines, _ = asset_services.build_schedule(asset)
        self.assertEqual(sum(line.amount for line in lines), Decimal('8000.000'))
        self.assertEqual(lines[-1].net_book_value, Decimal('2000.000'))

    def test_zero_duration_is_refused(self):
        asset = self._asset(duration=0)
        with self.assertRaises(asset_services.AssetError):
            asset_services.build_schedule(asset)

    def test_salvage_above_cost_is_refused(self):
        asset = self._asset(cost='1000.000', salvage='1000.000')
        with self.assertRaises(asset_services.AssetError):
            asset_services.build_schedule(asset)

    def test_building_the_schedule_activates_the_asset(self):
        asset = self._asset()
        self.assertEqual(asset.status, 'draft')
        asset_services.build_schedule(asset)
        asset.refresh_from_db()
        self.assertEqual(asset.status, 'running')


class DepreciationPostingTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.company = Company.objects.create(
            name='DOTATION', legal_name='DOTATION SARL',
            registration_number='RC-DO', tax_id='TAX-DO',
        )
        seed_accounts(cls.company)
        cls.accounts = asset_services.default_accounts(cls.company)

    def _asset(self, name='Matériel', cost='12000.000'):
        asset = FixedAsset.objects.create(
            company=self.company, name=name,
            acquisition_date=date(2026, 1, 1), in_service_date=date(2026, 1, 1),
            acquisition_cost=Decimal(cost), duration_years=5, **self.accounts,
        )
        asset_services.build_schedule(asset)
        return asset

    def test_annual_depreciation_is_one_entry_for_all_assets(self):
        self._asset('Matériel A')
        self._asset('Matériel B', cost='6000.000')

        entry, total = asset_services.post_depreciation(self.company, 2026)
        self.assertTrue(entry.is_balanced)
        self.assertEqual(total, Decimal('3600.000'))       # 2400 + 1200
        self.assertEqual(entry.date, date(2026, 12, 31))

        codes = entry_codes(entry)
        self.assertEqual(codes['68'][0], Decimal('3600.000'))   # dotation en charge
        self.assertEqual(codes['28'][1], Decimal('3600.000'))   # amortissements au bilan

    def test_posting_twice_is_refused(self):
        self._asset()
        asset_services.post_depreciation(self.company, 2026)
        with self.assertRaises(asset_services.AssetError):
            asset_services.post_depreciation(self.company, 2026)

    def test_posted_lines_are_never_recomputed(self):
        """Corriger la durée ne réécrit pas une dotation déjà au grand livre."""
        asset = self._asset()
        asset_services.post_depreciation(self.company, 2026)
        posted = asset.depreciation_lines.get(year=2026)
        self.assertEqual(posted.amount, Decimal('2400.000'))

        asset.duration_years = 4
        asset.save(update_fields=['duration_years'])
        asset_services.build_schedule(asset)

        posted.refresh_from_db()
        self.assertEqual(posted.amount, Decimal('2400.000'))   # inchangée
        future = asset.depreciation_lines.filter(year__gt=2026)
        self.assertEqual(sum(l.amount for l in future), Decimal('9600.000'))

    def test_asset_becomes_fully_depreciated_at_the_end(self):
        asset = self._asset()
        for year in range(2026, 2031):
            asset_services.post_depreciation(self.company, year)
        asset.refresh_from_db()
        self.assertEqual(asset.status, 'fully_depreciated')
        self.assertEqual(asset.net_book_value(), Decimal('0.000'))

    def test_locked_period_blocks_the_posting(self):
        self._asset()
        self.company.accounting_lock_date = date(2026, 12, 31)
        self.company.save(update_fields=['accounting_lock_date'])
        with self.assertRaises(asset_services.AssetError):
            asset_services.post_depreciation(self.company, 2026)

    def test_external_ledger_blocks_the_posting(self):
        self._asset()
        self.company.external_ledger = True
        self.company.save(update_fields=['external_ledger'])
        with self.assertRaises(asset_services.AssetError):
            asset_services.post_depreciation(self.company, 2026)
        self.company.external_ledger = False
        self.company.save(update_fields=['external_ledger'])


class AssetDisposalTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.company = Company.objects.create(
            name='CESSION', legal_name='CESSION SARL',
            registration_number='RC-CE', tax_id='TAX-CE',
        )
        seed_accounts(cls.company)
        cls.accounts = asset_services.default_accounts(cls.company)

    def _asset_with_one_year_posted(self):
        asset = FixedAsset.objects.create(
            company=self.company, name='Véhicule',
            acquisition_date=date(2026, 1, 1), in_service_date=date(2026, 1, 1),
            acquisition_cost=Decimal('12000.000'), duration_years=5, **self.accounts)
        asset_services.build_schedule(asset)
        asset_services.post_depreciation(self.company, 2026)
        return asset

    def test_disposal_clears_gross_value_and_depreciation(self):
        asset = self._asset_with_one_year_posted()
        entry, gain = asset_services.dispose_asset(
            asset, date(2027, 3, 1), amount=Decimal('10000.000'))

        self.assertTrue(entry.is_balanced)
        codes = entry_codes(entry)
        self.assertEqual(codes['22'][1], Decimal('12000.000'))   # valeur brute soldée
        self.assertEqual(codes['28'][0], Decimal('2400.000'))    # amortissements soldés
        self.assertEqual(codes['675'][0], Decimal('9600.000'))   # VNC en charge
        self.assertEqual(codes['775'][1], Decimal('10000.000'))  # prix en produit
        self.assertEqual(codes['532'][0], Decimal('10000.000'))  # encaissement

        # Plus-value = prix - VNC.
        self.assertEqual(gain, Decimal('400.000'))

        asset.refresh_from_db()
        self.assertEqual(asset.status, 'disposed')
        self.assertEqual(asset.disposal_date, date(2027, 3, 1))

    def test_scrapping_without_price_is_a_loss(self):
        asset = self._asset_with_one_year_posted()
        _entry, gain = asset_services.dispose_asset(asset, date(2027, 3, 1), amount=0)
        self.assertEqual(gain, Decimal('-9600.000'))

    def test_future_schedule_lines_are_dropped(self):
        asset = self._asset_with_one_year_posted()
        self.assertTrue(asset.depreciation_lines.filter(year=2028).exists())
        asset_services.dispose_asset(asset, date(2027, 3, 1), amount=Decimal('5000.000'))
        self.assertFalse(asset.depreciation_lines.filter(journal_entry__isnull=True).exists())
        # L'annuité comptabilisée reste : elle est au grand livre.
        self.assertTrue(asset.depreciation_lines.filter(year=2026).exists())

    def test_disposing_twice_is_refused(self):
        asset = self._asset_with_one_year_posted()
        asset_services.dispose_asset(asset, date(2027, 3, 1))
        with self.assertRaises(asset_services.AssetError):
            asset_services.dispose_asset(asset, date(2027, 4, 1))


class FixedAssetApiTests(CompanyAPITestCase):
    BASE = '/api/v1/accounting/fixed-assets/'

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        seed_accounts(cls.company)

    def _payload(self, **overrides):
        accounts = asset_services.default_accounts(self.company)
        payload = {
            'name': 'Ordinateur portable',
            'reference': 'INF-01',
            'acquisition_date': '2026-01-01',
            'in_service_date': '2026-01-01',
            'acquisition_cost': '3000.000',
            'duration_years': 3,
            'asset_account': accounts['asset_account'].id,
            'depreciation_account': accounts['depreciation_account'].id,
            'expense_account': accounts['expense_account'].id,
        }
        payload.update(overrides)
        return payload

    def test_creating_an_asset_builds_its_schedule(self):
        response = self.client.post(self.BASE, self._payload(), format='json')
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(response.data['status'], 'running')

        detail = self.client.get(f'{self.BASE}{response.data["id"]}/')
        lines = detail.data['depreciation_lines']
        self.assertEqual(len(lines), 3)
        self.assertEqual(Decimal(lines[0]['amount']), Decimal('1000.000'))
        self.assertFalse(lines[0]['is_posted'])

    def test_in_service_before_acquisition_is_refused(self):
        response = self.client.post(
            self.BASE, self._payload(in_service_date='2025-12-01'), format='json')
        self.assertEqual(response.status_code, 400)

    def test_account_from_another_company_is_refused(self):
        seed_accounts(self.other_company)
        foreign = LedgerAccount.objects.get(company=self.other_company, code='22')
        response = self.client.post(self.BASE, self._payload(asset_account=foreign.id),
                                    format='json')
        self.assertEqual(response.status_code, 400)

    def test_register_reports_gross_depreciation_and_net(self):
        self.client.post(self.BASE, self._payload(), format='json')
        self.client.post(f'{self.BASE}post-depreciation/', {'year': 2026}, format='json')

        register = self.client.get(f'{self.BASE}register/', {'as_of': '2026-12-31'})
        self.assertEqual(register.status_code, 200)
        totals = register.data['totals']
        self.assertEqual(Decimal(totals['gross']), Decimal('3000.000'))
        self.assertEqual(Decimal(totals['accumulated']), Decimal('1000.000'))
        self.assertEqual(Decimal(totals['net']), Decimal('2000.000'))

    def test_posting_depreciation_from_the_api(self):
        self.client.post(self.BASE, self._payload(), format='json')
        response = self.client.post(f'{self.BASE}post-depreciation/', {'year': 2026},
                                    format='json')
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(Decimal(response.data['total']), Decimal('1000.000'))
        self.assertTrue(JournalEntry.objects.filter(reference='DOTATION-2026').exists())

    def test_disposal_from_the_api(self):
        created = self.client.post(self.BASE, self._payload(), format='json')
        self.client.post(f'{self.BASE}post-depreciation/', {'year': 2026}, format='json')

        response = self.client.post(
            f'{self.BASE}{created.data["id"]}/dispose/',
            {'date': '2027-06-30', 'amount': '2500.000'}, format='json')
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.data['gain_type'], 'Plus-value')
        self.assertEqual(Decimal(response.data['gain']), Decimal('500.000'))

    def test_asset_with_posted_depreciation_cannot_be_deleted(self):
        created = self.client.post(self.BASE, self._payload(), format='json')
        self.client.post(f'{self.BASE}post-depreciation/', {'year': 2026}, format='json')
        response = self.client.delete(f'{self.BASE}{created.data["id"]}/')
        self.assertEqual(response.status_code, 400)

    def test_untouched_asset_can_be_deleted(self):
        created = self.client.post(self.BASE, self._payload(), format='json')
        self.assertEqual(self.client.delete(f'{self.BASE}{created.data["id"]}/').status_code, 204)

    def test_tenant_isolation(self):
        seed_accounts(self.other_company)
        accounts = asset_services.default_accounts(self.other_company)
        foreign = FixedAsset.objects.create(
            company=self.other_company, name='Bien étranger',
            acquisition_date=date(2026, 1, 1), in_service_date=date(2026, 1, 1),
            acquisition_cost=Decimal('1000.000'), duration_years=5, **accounts)
        self.assertEqual(self.client.get(f'{self.BASE}{foreign.id}/').status_code, 404)
