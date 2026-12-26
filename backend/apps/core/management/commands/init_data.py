# backend/apps/core/management/commands/init_data.py
from django.core.management.base import BaseCommand
from django.contrib.auth import get_user_model
from apps.core.models import Country, Currency
from apps.companies.models import Company
from apps.users.models import UserCompanyRole

User = get_user_model()


class Command(BaseCommand):
    help = 'Initialize basic data for the platform'
    
    def add_arguments(self, parser):
        parser.add_argument(
            '--admin-email',
            type=str,
            default='admin@example.com',
            help='Email for the admin user',
        )
        parser.add_argument(
            '--admin-password',
            type=str,
            default='admin123',
            help='Password for the admin user',
        )
        parser.add_argument(
            '--company-name',
            type=str,
            default='Demo Company',
            help='Name of the demo company',
        )
    
    def handle(self, *args, **options):
        self.stdout.write(self.style.SUCCESS('Initializing platform data...'))
        
        # Create countries
        self.create_countries()
        
        # Create currencies
        self.create_currencies()
        
        # Create admin user and company
        admin_user = self.create_admin_user(
            options['admin_email'],
            options['admin_password']
        )
        
        # Create demo company
        company = self.create_demo_company(
            options['company_name'],
            admin_user
        )
        
        self.stdout.write(
            self.style.SUCCESS(
                f'Platform initialized successfully!\n'
                f'Admin user: {admin_user.email}\n'
                f'Password: {options["admin_password"]}\n'
                f'Company: {company.name}'
            )
        )
    
    def create_countries(self):
        """Create common countries"""
        countries_data = [
            {'name': 'Tunisia', 'code': 'TN', 'phone_code': '+216'},
            {'name': 'France', 'code': 'FR', 'phone_code': '+33'},
            {'name': 'Algeria', 'code': 'DZ', 'phone_code': '+213'},
            {'name': 'Morocco', 'code': 'MA', 'phone_code': '+212'},
            {'name': 'Libya', 'code': 'LY', 'phone_code': '+218'},
            {'name': 'Egypt', 'code': 'EG', 'phone_code': '+20'},
            {'name': 'United States', 'code': 'US', 'phone_code': '+1'},
            {'name': 'United Kingdom', 'code': 'GB', 'phone_code': '+44'},
            {'name': 'Germany', 'code': 'DE', 'phone_code': '+49'},
            {'name': 'Italy', 'code': 'IT', 'phone_code': '+39'},
        ]
        
        for country_data in countries_data:
            country, created = Country.objects.get_or_create(
                code=country_data['code'],
                defaults=country_data
            )
            if created:
                self.stdout.write(f'Created country: {country.name}')
    
    def create_currencies(self):
        """Create common currencies"""
        currencies_data = [
            {'name': 'Tunisian Dinar', 'code': 'TND', 'symbol': 'د.ت'},
            {'name': 'Euro', 'code': 'EUR', 'symbol': '€'},
            {'name': 'US Dollar', 'code': 'USD', 'symbol': '$'},
            {'name': 'British Pound', 'code': 'GBP', 'symbol': '£'},
        ]
        
        for currency_data in currencies_data:
            currency, created = Currency.objects.get_or_create(
                code=currency_data['code'],
                defaults=currency_data
            )
            if created:
                self.stdout.write(f'Created currency: {currency.name}')
    
    def create_admin_user(self, email, password):
        """Create admin user"""
        admin_user, created = User.objects.get_or_create(
            email=email,
            defaults={
                'username': 'admin',
                'first_name': 'Admin',
                'last_name': 'User',
                'is_staff': True,
                'is_superuser': True,
            }
        )
        
        if created:
            admin_user.set_password(password)
            admin_user.save()
            self.stdout.write(f'Created admin user: {admin_user.email}')
        else:
            self.stdout.write(f'Admin user already exists: {admin_user.email}')
        
        return admin_user
    
    def create_demo_company(self, company_name, admin_user):
        """Create demo company"""
        # Get Tunisia and TND currency
        tunisia = Country.objects.filter(code='TN').first()
        tnd_currency = Currency.objects.filter(code='TND').first()
        
        company, created = Company.objects.get_or_create(
            name=company_name,
            defaults={
                'legal_name': f'{company_name} SARL',
                'registration_number': 'B123456789',
                'tax_id': '1234567890',
                'street': '123 Avenue Habib Bourguiba',
                'city': 'Tunis',
                'zip_code': '1000',
                'country': tunisia,
                'phone': '+216 71 123 456',
                'email': 'contact@democompany.tn',
                'default_currency': tnd_currency,
                'created_by': admin_user,
                'is_active': True,
                'is_verified': True,
            }
        )
        
        if created:
            self.stdout.write(f'Created company: {company.name}')
            
            # Create admin role for the user
            UserCompanyRole.objects.get_or_create(
                user=admin_user,
                company=company,
                defaults={
                    'role': 'super_admin',
                    'created_by': admin_user,
                }
            )
            
            # Set as default company
            admin_user.default_company = company
            admin_user.save()
        else:
            self.stdout.write(f'Company already exists: {company.name}')
        
        return company

