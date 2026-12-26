"""
Seed a dedicated, 100% fictional demo tenant with realistic, interconnected
data across every module (CRM, facturation, bons de livraison, planning,
achats, stock, messagerie, comptabilité...) so it can be shown to a client
without touching any real company's data (ACME Services / BETA Négoce).

Usage:
    python manage.py seed_showcase_demo [--clear] [--attach-user email|nom-utilisateur ...]

--clear wipes only the demo company created by this command (matched by
registration_number) and recreates it from scratch. Safe to re-run.
"""
import random
from datetime import date, datetime, time, timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone
from faker import Faker

from apps.companies.models import Company
from apps.core.models import Country, Currency
from apps.core.money import to_millime
from apps.users.models import UserCompanyRole
from apps.contacts.models import Contact, Convention

# Les douze colonnes mensuelles d'une convention.
MOIS_CONVENTION = ('january', 'february', 'march', 'april', 'may', 'june',
                   'july', 'august', 'september', 'october', 'november', 'december')
from apps.sites.models import Site
from apps.articles.models import Unit, Category, Article
from apps.fiscal.models import FiscalYear, TaxRate, FiscalData
from apps.contracts.models import Contract, ContractLine
from apps.scheduling.models import Appointment, PassageRequest, AppointmentProduct
from apps.billing.models import (
    Invoice, InvoiceItem, Payment, SalesOrder, SalesOrderItem, DeliveryNote,
    DeliveryNoteItem, RecurringInvoice, RecurringInvoiceItem, InvoiceReminder,
)
from apps.accounting.services import posting
from apps.crm.models import (
    Opportunity, OpportunityTask, Activity, SalesTarget, get_company_stages,
    EmailTemplate, LeadForm, Sequence, SequenceStep,
    SequenceEnrollment,
)
from apps.purchasing.models import (
    ArticleSupplier, PurchaseOrder, PurchaseOrderItem, PurchaseInvoice,
    PurchaseInvoiceItem, SupplierPayment,
)
from apps.inventory.models import Warehouse, StockMove
from apps.messaging.models import Conversation, ConversationParticipant, Message, CallLog
from apps.notifications.models import Notification, NotificationSettings, NotificationType
from apps.customfields.models import CustomFieldDefinition

User = get_user_model()
fake = Faker('fr_FR')

REG_NUMBER = 'DEMO-SHOWCASE-001'
# Format tunisien : 7 chiffres + clé de contrôle + code TVA + catégorie +
# établissement. L'ancienne valeur « DEMO-TAX-SHOWCASE-001 » ne passait
# aucun contrôle légal — ni l'export TEJ, ni une facture conforme.
TAX_ID = '1789456/W/A/M/000'


def d(value):
    return to_millime(value)


class Command(BaseCommand):
    help = "Crée une société de démo 100% fictive avec des données réalistes dans tous les modules."

    def add_arguments(self, parser):
        parser.add_argument('--clear', action='store_true', help='Supprime la société de démo existante avant de la recréer')
        parser.add_argument('--attach-user', action='append', default=[],
                             help="Email d'un utilisateur réel à rattacher (accès complet) à la société de démo. Répétable.")

    def handle(self, *args, **options):
        if options['clear']:
            existing = Company.objects.filter(registration_number=REG_NUMBER).first()
            if existing:
                self.stdout.write(f'Suppression de la société de démo existante (id={existing.id})...')
                # PROTECT relations (JournalEntryLine.account, StockMove.article/warehouse)
                # aren't resolved by Company's own CASCADE even though their parents
                # (JournalEntry, StockMove) also cascade-delete from company — Django's
                # collector raises ProtectedError regardless. Clear those first.
                from apps.accounting.models import JournalEntry
                from apps.inventory.models import StockMove as _StockMove
                JournalEntry.objects.filter(company=existing).delete()
                _StockMove.objects.filter(company=existing).delete()

                # apps/contracts/signals.py re-saves the parent Contract on every
                # ContractLine post_delete (to recompute total_value), which fires
                # notifications/signals.py's post_save handler and inserts a fresh
                # Notification row referencing the company that's mid-cascade-delete
                # -> FK violation at commit. Harmless to skip during a full wipe.
                from django.db.models.signals import post_delete
                from apps.contracts.signals import update_contract_total
                from apps.contracts.models import ContractLine
                post_delete.disconnect(update_contract_total, sender=ContractLine)
                try:
                    self._purge_hr(existing)
                    existing.delete()
                finally:
                    post_delete.connect(update_contract_total, sender=ContractLine)

        with transaction.atomic():
            self.today = timezone.now().date()
            self.company = self.create_company()
            self.stdout.write(self.style.SUCCESS(f'Société créée : {self.company.name} (id={self.company.id})'))

            self.users = self.create_users(options['attach_user'])
            self.stdout.write(f'{len(self.users)} utilisateurs rattachés')

            # Every Contact/Site/Contract/Invoice/UserCompanyRole created from here
            # on fires a notifications/signals.py post_save handler which, without an
            # existing NotificationSettings row, sends for real (slow + pointless
            # for fake demo data). Silence it up front, for this company only:
            # the email/push channels live on User and are shared with the
            # user's real companies (--attach-user).
            for user in self.users:
                NotificationSettings.objects.update_or_create(
                    user=user, company=self.company,
                    defaults=dict(enabled=False),
                )

            call_command('seed_tunisian_accounts', company=self.company.id)
            self.stdout.write('Plan comptable tunisien initialisé')

            self.units = self.create_units()
            self.categories = self.create_article_categories()
            self.articles = self.create_articles()
            self.stdout.write(f'{len(self.articles)} articles créés')

            self.contacts = self.create_contacts()
            self.customers = [c for c in self.contacts if c.is_customer]
            self.suppliers = [c for c in self.contacts if c.is_supplier]
            self.leads = [c for c in self.contacts if not c.is_customer and not c.is_supplier]
            self.stdout.write(f'{len(self.contacts)} contacts créés '
                               f'({len(self.customers)} clients, {len(self.suppliers)} fournisseurs, {len(self.leads)} prospects/leads)')

            self.sites = self.create_sites()
            self.stdout.write(f'{len(self.sites)} sites créés')

            self.create_fiscal_data()
            self.stdout.write('Exercices fiscaux, taux de taxe et données fiscales créés')

            self.contract_products = self.create_contract_catalog()
            self.contracts = self.create_contracts()
            self.stdout.write(f'{len(self.contracts)} contrats créés')

            self.appointments = self.create_appointments()
            self.stdout.write(f'{len(self.appointments)} passages (rendez-vous) créés')

            self.sales_orders = self.create_sales_orders()
            self.stdout.write(f'{len(self.sales_orders)} devis créés')

            self.invoices = self.create_invoices()
            self.stdout.write(f'{len(self.invoices)} factures créées (dont devis convertis)')

            self.create_delivery_notes()
            self.create_recurring_invoices()
            self.create_invoice_reminders()
            self.stdout.write('Bons de livraison, factures récurrentes et relances créés')

            self.post_accounting_entries()
            self.stdout.write('Écritures comptables générées (journal ventes + trésorerie)')

            self.create_crm_data()
            self.stdout.write('Données CRM créées (pipeline, opportunités, séquences, formulaire de leads)')

            self.create_purchasing_data()
            self.stdout.write('Achats fournisseurs créés (bons de commande, factures, règlements)')

            self.create_inventory_data()
            self.stdout.write('Mouvements de stock créés')

            self.create_hr_data()
            self.stdout.write('RH créé (personnel, pointages GPS, congés, paie du mois clôturée)')

            self.create_messaging_data()
            self.stdout.write('Conversations et appels de démonstration créés')

            self.create_notifications()
            self.stdout.write('Notifications créées')

        self.stdout.write(self.style.SUCCESS(
            f"\nDémo prête : société « {self.company.name} » (id={self.company.id}).\n"
            f"Basculez sur cette société depuis le sélecteur en haut de l'app pour la présenter au client."
        ))

    # ------------------------------------------------------------------ #
    # Company & users
    # ------------------------------------------------------------------ #
    @staticmethod
    def _purge_hr(company):
        """Supprime les données RH avant la société.

        ``Payslip.employee`` et ``LeaveRequest.leave_type`` sont en PROTECT :
        c'est voulu, un bulletin remis à un salarié ne doit pas s'évaporer
        parce qu'on supprime sa fiche. La contrepartie est qu'une suppression
        de société doit purger ces tables dans l'ordre, faute de quoi Django
        refuse — et refuserait aussi une remise à zéro de la démo.
        """
        from apps.hr.models import (
            AttendanceDay, AttendancePunch, Employee, IncomeTaxBracket,
            LeaveBalance, LeaveRequest, LeaveType, PayrollPeriod, Payslip,
            PublicHoliday, SocialContribution, WorkSchedule,
        )

        Payslip.objects.filter(company=company).delete()
        PayrollPeriod.objects.filter(company=company).delete()
        LeaveRequest.objects.filter(company=company).delete()
        LeaveBalance.objects.filter(company=company).delete()
        AttendancePunch.objects.filter(company=company).delete()
        AttendanceDay.objects.filter(company=company).delete()
        Employee.objects.filter(company=company).delete()
        LeaveType.objects.filter(company=company).delete()
        WorkSchedule.objects.filter(company=company).delete()
        PublicHoliday.objects.filter(company=company).delete()
        SocialContribution.objects.filter(company=company).delete()
        IncomeTaxBracket.objects.filter(company=company).delete()

    def create_company(self):
        tunisia, _ = Country.objects.get_or_create(code='TN', defaults={'name': 'Tunisie', 'phone_code': '+216'})
        tnd, _ = Currency.objects.get_or_create(code='TND', defaults={'name': 'Tunisian Dinar', 'symbol': 'DT'})

        company = Company.objects.create(
            name='Meridian Facility Services',
            legal_name='Meridian Facility Services SARL',
            description="Société de services aux entreprises (nettoyage, sécurité, maintenance) — "
                        "jeu de données 100% fictif destiné aux démonstrations client.",
            registration_number=REG_NUMBER,
            tax_id=TAX_ID,
            street='15 Rue du Lac Windermere',
            city='Tunis',
            zip_code='1053',
            state='Tunis',
            country=tunisia,
            phone='+216 71 234 567',
            email='contact@meridian-fs-demo.tn',
            website='https://www.meridian-fs-demo.tn',
            default_currency=tnd,
            fiscal_year_start=date(self.today.year, 1, 1),
            business_sector='Services aux entreprises (nettoyage, sécurité, maintenance)',
            bank_name='Banque de Tunisie',
            bank_agency='Agence Lac 2',
            bank_rib='08 123 0000123456789 12',
            plan='professional',
            is_active=True,
            is_verified=True,
            verified_at=timezone.now(),
        )

        # Le calendrier fiscal ne réclame aucune échéance antérieure à
        # l'ouverture du dossier — sans antidater, une démo créée aujourd'hui
        # afficherait un bloc « Échéances légales » quasi vide. Meridian est
        # censée exister depuis deux ans.
        Company.objects.filter(pk=company.pk).update(
            created_at=timezone.now() - timedelta(days=730))
        company.refresh_from_db()
        return company

    def create_users(self, extra_emails):
        created = []
        demo_users_data = [
            ('demo_manager', 'manager@meridian-fs-demo.tn', 'Sana', 'Ben Romdhane', 'manager'),
            ('demo_commercial', 'commercial@meridian-fs-demo.tn', 'Karim', 'Trabelsi', 'user'),
            ('demo_commercial2', 'commercial2@meridian-fs-demo.tn', 'Amel', 'Chaabane', 'user'),
            ('demo_agent1', 'agent1@meridian-fs-demo.tn', 'Wassim', 'Gharbi', 'agent'),
            ('demo_agent2', 'agent2@meridian-fs-demo.tn', 'Nour', 'Jlassi', 'agent'),
        ]
        for username, email, first, last, role in demo_users_data:
            user, was_created = User.objects.get_or_create(
                username=username,
                defaults=dict(email=email, first_name=first, last_name=last, is_active=True),
            )
            if was_created:
                user.set_password('demo123456')
                user.save(update_fields=['password'])
            self._grant_full_access(user, role)
            created.append(user)

        for identifiant in extra_emails:
            # On accepte l'email ou le nom d'utilisateur : les deux coexistent
            # (certains comptes ont un email différent de leur identifiant), et
            # se tromper de forme coûtait un accès manquant à la démo.
            user = (User.objects.filter(email=identifiant).first()
                    or User.objects.filter(username=identifiant).first())
            if user:
                self._grant_full_access(user, 'company_admin')
                created.append(user)
            else:
                self.stdout.write(self.style.WARNING(
                    f"Utilisateur introuvable, ignoré : {identifiant} "
                    f"(cherché par email puis par nom d'utilisateur)"))

        return created

    def _grant_full_access(self, user, role):
        UserCompanyRole.objects.update_or_create(
            user=user, company=self.company,
            defaults=dict(role=role, is_active=True, activated_at=timezone.now(), allowed_modules=None),
        )

    # ------------------------------------------------------------------ #
    # Catalog: units, categories, articles
    # ------------------------------------------------------------------ #
    def create_units(self):
        names = [('Pièce', 'Unité', 'Discret'), ('Heure', 'Temps', 'Continu'),
                  ('Mois', 'Temps', 'Continu'), ('Kg', 'Poids', 'Continu'),
                  ('Forfait', 'Unité', 'Discret'), ('Litre', 'Volume', 'Continu')]
        units = []
        for name, category, type_ in names:
            unit, _ = Unit.objects.get_or_create(company=self.company, name=name,
                                                   defaults={'category': category, 'type': type_})
            units.append(unit)
        return {u.name: u for u in units}

    def create_article_categories(self):
        names = ['Services de nettoyage', 'Sécurité & gardiennage', 'Maintenance technique', 'Fournitures & consommables']
        cats = []
        for name in names:
            cat, _ = Category.objects.get_or_create(company=self.company, name=name)
            cats.append(cat)
        return {c.name: c for c in cats}

    def create_articles(self):
        u = self.units
        c = self.categories
        catalog = [
            ('Nettoyage de bureaux (mensuel)', 'service', c['Services de nettoyage'], u['Mois'], Decimal('850.000'), Decimal('450.000')),
            ('Nettoyage de vitres', 'service', c['Services de nettoyage'], u['Forfait'], Decimal('180.000'), Decimal('80.000')),
            ('Nettoyage industriel', 'service', c['Services de nettoyage'], u['Mois'], Decimal('1450.000'), Decimal('800.000')),
            ('Remise en état après travaux', 'service', c['Services de nettoyage'], u['Forfait'], Decimal('650.000'), Decimal('300.000')),
            ('Agent de sécurité — jour', 'service', c['Sécurité & gardiennage'], u['Mois'], Decimal('980.000'), Decimal('650.000')),
            ('Agent de sécurité — nuit', 'service', c['Sécurité & gardiennage'], u['Mois'], Decimal('1120.000'), Decimal('750.000')),
            ('Ronde de surveillance', 'service', c['Sécurité & gardiennage'], u['Heure'], Decimal('25.000'), Decimal('15.000')),
            ('Maintenance climatisation', 'service', c['Maintenance technique'], u['Forfait'], Decimal('320.000'), Decimal('150.000')),
            ('Maintenance espaces verts', 'service', c['Maintenance technique'], u['Mois'], Decimal('420.000'), Decimal('220.000')),
            ('Dératisation / désinsectisation', 'service', c['Maintenance technique'], u['Forfait'], Decimal('280.000'), Decimal('120.000')),
            ('Produits d\'entretien (lot)', 'consumable', c['Fournitures & consommables'], u['Pièce'], Decimal('45.000'), Decimal('28.000')),
            ('Papier hygiénique (carton)', 'consumable', c['Fournitures & consommables'], u['Pièce'], Decimal('38.000'), Decimal('22.000')),
            ('Savon mains (bidon 5L)', 'consumable', c['Fournitures & consommables'], u['Litre'], Decimal('32.000'), Decimal('18.000')),
            ('Sacs poubelle (rouleau)', 'consumable', c['Fournitures & consommables'], u['Pièce'], Decimal('18.000'), Decimal('9.000')),
            ('Uniforme agent (lot)', 'stockable_product', c['Fournitures & consommables'], u['Pièce'], Decimal('120.000'), Decimal('70.000')),
            ('Talkie-walkie', 'stockable_product', c['Fournitures & consommables'], u['Pièce'], Decimal('180.000'), Decimal('95.000')),
        ]
        articles = []
        for name, atype, cat, unit, price, cost in catalog:
            art, _ = Article.objects.get_or_create(
                company=self.company, name=name,
                defaults=dict(article_type=atype, category=cat, unit_of_measure=unit,
                              sale_price=price, cost=cost, can_be_sold=True,
                              can_be_purchased=(atype != 'service')),
            )
            articles.append(art)
        return articles

    # ------------------------------------------------------------------ #
    # Contacts & sites
    # ------------------------------------------------------------------ #
    def create_contacts(self):
        contacts = []
        company_customers = [
            'Banque Zeytouna', 'Clinique Les Oliviers', 'Groupe Tex-Nord', 'Hôtel Marina Bay',
            'Assurances Amana', 'Pharma Distrib Tunisie', 'Résidence Les Palmiers', 'Centre Commercial Carthage Mall',
            'Cabinet Juridique Ben Salem', 'Usine Agro-Plast', 'Clinique Dentaire Smile', 'École Internationale de Tunis',
        ]
        for name in company_customers:
            contact = Contact.objects.create(
                company=self.company, name=name, company_name=name, is_company=True,
                client_type='societe', status='customer', is_customer=True,
                email=f"contact@{self._slug(name)}.tn", phone=fake.phone_number(),
                street=fake.street_address(), city=random.choice(['Tunis', 'Sfax', 'Sousse', 'Nabeul', 'Ariana']),
                zip_code=fake.postcode(), industry=random.choice(['Santé', 'Finance', 'Industrie', 'Hôtellerie', 'Éducation', 'Commerce']),
                sales_team='Tunisie', active=True,
                first_contact_date=self.today - timedelta(days=random.randint(60, 900)),
                last_contact_date=self.today - timedelta(days=random.randint(1, 45)),
            )
            contacts.append(contact)

        individual_names = [fake.name() for _ in range(8)]
        for name in individual_names:
            contact = Contact.objects.create(
                company=self.company, name=name, is_company=False, client_type='particulier',
                status='customer', is_customer=True, email=fake.free_email(), phone=fake.phone_number(),
                street=fake.street_address(), city=random.choice(['Tunis', 'La Marsa', 'Sousse']),
                zip_code=fake.postcode(), active=True,
                first_contact_date=self.today - timedelta(days=random.randint(30, 600)),
                last_contact_date=self.today - timedelta(days=random.randint(1, 60)),
            )
            contacts.append(contact)

        suppliers = [
            ('Distri Hygiène SARL', 'societe'), ('Tunisie Équipement Pro', 'societe'),
            ('Uniformes du Sud', 'societe'), ('Sécurité Matériel Plus', 'societe'),
            ('Fournitures Générales Ben Ali', 'societe'),
        ]
        for name, ctype in suppliers:
            contact = Contact.objects.create(
                company=self.company, name=name, company_name=name, is_company=True,
                client_type=ctype, status='customer', is_supplier=True,
                email=f"contact@{self._slug(name)}.tn", phone=fake.phone_number(),
                street=fake.street_address(), city=random.choice(['Tunis', 'Sfax', 'Sousse']),
                zip_code=fake.postcode(), active=True,
            )
            contacts.append(contact)

        leads = [
            ('Nouveau Complexe Sportif El Menzah', 'societe'),
            ('Résidence Universitaire Manouba', 'societe'),
            ('Cabinet Comptable Ferjani', 'societe'),
            ('Show-room Auto Premium', 'societe'),
            ('Coworking Space Berges du Lac', 'societe'),
            ('Clinique Vétérinaire Amis des Animaux', 'societe'),
        ]
        for name, ctype in leads:
            contact = Contact.objects.create(
                company=self.company, name=name, company_name=name, is_company=True,
                client_type=ctype, is_customer=False,
                email=f"contact@{self._slug(name)}.tn", phone=fake.phone_number(),
                street=fake.street_address(), city=random.choice(['Tunis', 'Ariana', 'Ben Arous']),
                zip_code=fake.postcode(), active=True,
                first_contact_date=self.today - timedelta(days=random.randint(1, 40)),
            )
            contacts.append(contact)

        return contacts

    @staticmethod
    def _slug(name):
        """Nom de domaine ASCII depuis un nom de société.

        Les accents doivent DISPARAÎTRE, pas seulement passer un filtre :
        ``str.isalnum()`` est Unicode-aware et laissait « Hygiène » intact,
        produisant « contact@distri-hygiène-sarl.tn » — une adresse que tout
        validateur d'email rejette, et qui bloquait l'export TEJ.
        """
        import unicodedata

        sans_accent = unicodedata.normalize('NFKD', name)
        sans_accent = sans_accent.encode('ascii', 'ignore').decode('ascii')
        nettoye = sans_accent.lower().replace(' ', '-').replace("'", '')
        return ''.join(ch for ch in nettoye if (ch.isascii() and ch.isalnum()) or ch == '-')

    def create_sites(self):
        sites = []
        company_customers = [c for c in self.customers if c.is_company]
        for i, contact in enumerate(company_customers):
            num_sites = random.randint(1, 2)
            for j in range(num_sites):
                site = Site.objects.create(
                    company=self.company,
                    code=f'ST{i+1:02d}{j+1}',
                    designation=f"{contact.name} — Site {j+1}" if num_sites > 1 else contact.name,
                    street=fake.street_address(), city=contact.city or 'Tunis', zip_code=fake.postcode(),
                    site_type=random.choice(['office', 'shop', 'branch', 'warehouse']),
                    capacity=random.randint(15, 300), area_sqm=random.randint(150, 4000),
                    has_security=random.choice([True, False]), has_parking=random.choice([True, False]),
                    has_wifi=True, status='active', activation_date=contact.first_contact_date or self.today,
                )
                site.contacts.add(contact)
                sites.append(site)
        return sites

    # ------------------------------------------------------------------ #
    # Fiscal
    # ------------------------------------------------------------------ #
    def create_fiscal_data(self):
        year = self.today.year
        FiscalYear.objects.create(company=self.company, name=f'FY {year - 1}',
                                   start_date=date(year - 1, 1, 1), end_date=date(year - 1, 12, 31),
                                   is_current=False, is_closed=True)
        FiscalYear.objects.create(company=self.company, name=f'FY {year}',
                                   start_date=date(year, 1, 1), end_date=date(year, 12, 31),
                                   is_current=True, is_closed=False)

        rates = [
            ('vat', 'TVA Standard', Decimal('0.19')), ('vat', 'TVA Réduite', Decimal('0.13')),
            ('vat', 'TVA Produits de base', Decimal('0.07')),
            ('corporate_tax', 'IS Standard', Decimal('0.25')),
            ('withholding_tax', 'Retenue à la source (services)', Decimal('0.015')),
            ('stamp_duty', 'Droit de timbre', Decimal('1.000')),
        ]
        for tax_type, name, rate in rates:
            TaxRate.objects.get_or_create(
                company=self.company, tax_type=tax_type, name=name,
                defaults=dict(rate=rate, effective_from=date(year - 1, 1, 1)),
            )

        # Fournisseurs : le matricule fiscal est indispensable à l'export TEJ des
        # certificats de retenue à la source. Sans lui, la génération s'arrête en
        # listant les fiches à compléter — utile en production, bloquant pour une
        # démo qu'on veut pouvoir dérouler de bout en bout.
        for supplier in self.suppliers:
            FiscalData.objects.get_or_create(
                contact=supplier, company=self.company,
                defaults=dict(
                    unique_identifier=fake.numerify('######'),
                    control_key=random.choice('HJKLM'),
                    tva_code=random.choice('ABCD'), category_code='M',
                    establishment_number='000',
                    commerce_register=fake.bothify('RC-########'),
                    is_vat_registered=True,
                ),
            )

        individuals = [c for c in self.contacts if not c.is_company][:6]
        for contact in individuals:
            FiscalData.objects.create(
                contact=contact, company=self.company,
                unique_identifier=fake.numerify('######'), control_key=random.choice('HJKLM'),
                tva_code=random.choice('ABCD'), category_code=random.choice('MNP'),
                establishment_number='000', commerce_register=fake.bothify('RC-########'),
                is_vat_registered=random.choice([True, False]),
            )


    # ------------------------------------------------------------------ #
    # RH & Paie
    # ------------------------------------------------------------------ #
    def create_hr_data(self):
        """Personnel, pointages, congés et une paie complète du mois dernier.

        La paie du mois écoulé est calculée ET clôturée : c'est la seule façon
        de voir des bulletins verrouillés, une masse salariale et un montant
        CNSS renseigné sur le tableau de bord. Le mois courant reste ouvert,
        pour pouvoir dérouler soi-même le calcul et la clôture.
        """
        from apps.hr.defaults import seed_payroll_defaults
        from apps.hr.leave import approve, seed_leave_types, submit
        from apps.hr.models import (
            AttendancePunch, Employee, LeaveRequest, LeaveType, PayrollPeriod,
            PublicHoliday, WorkSchedule,
        )
        from apps.hr.payroll import close_period, compute_period
        from apps.hr.attendance import rebuild_day

        aujourdhui = timezone.now().date()

        terrain = WorkSchedule.objects.create(
            company=self.company, name='Terrain 48 h', is_default=True,
            weekly_hours=Decimal('48.00'), days_per_week=6,
            start_time=time(8, 0), end_time=time(17, 0), break_minutes=60)
        bureau = WorkSchedule.objects.create(
            company=self.company, name='Bureau 40 h',
            weekly_hours=Decimal('40.00'), days_per_week=5,
            start_time=time(8, 30), end_time=time(17, 30), break_minutes=60)

        seed_leave_types(self.company)
        seed_payroll_defaults(self.company)

        # Jours fériés : saisis, jamais calculés — les fêtes religieuses suivent
        # le calendrier hégirien et leur date grégorienne change chaque année.
        for mois, jour, nom in ((1, 14, 'Fête de la Révolution'), (3, 20, "Fête de l'Indépendance"),
                                (5, 1, 'Fête du Travail'), (7, 25, 'Fête de la République')):
            PublicHoliday.objects.get_or_create(
                company=self.company, date=date(aujourdhui.year, mois, jour),
                defaults={'name': nom})

        # Quelques salariés rattachés aux comptes de démo (ils pourront pointer
        # depuis le mobile), les autres sans compte — le cas le plus fréquent.
        profils = [
            ('E001', 'Mehdi', 'Bouzid', 'Chef d\'équipe', terrain, '1450.000', True, 2),
            ('E002', 'Sonia', 'Khelifi', 'Responsable administrative', bureau, '1850.000', False, 0),
            ('E003', 'Karim', 'Jelassi', 'Agent de propreté', terrain, '980.000', True, 3),
            ('E004', 'Amel', 'Ferchichi', 'Agent de propreté', terrain, '980.000', False, 1),
            ('E005', 'Hatem', 'Gharbi', 'Technicien de maintenance', terrain, '1250.000', True, 0),
            ('E006', 'Rania', 'Ben Amor', 'Assistante comptable', bureau, '1320.000', False, 0),
            ('E007', 'Slim', 'Trabelsi', 'Gardien', terrain, '900.000', False, 4),
        ]
        self.employees = []
        for i, (mat, prenom, nom, poste, regime, salaire, chef, enfants) in enumerate(profils):
            self.employees.append(Employee.objects.create(
                company=self.company, matricule=mat, first_name=prenom, last_name=nom,
                job_title=poste, work_schedule=regime, base_salary=Decimal(salaire),
                hire_date=aujourdhui - timedelta(days=random.randint(200, 1800)),
                cin=fake.numerify('########'), cnss_number=fake.numerify('##########'),
                phone=fake.phone_number(), is_head_of_family=chef, dependent_children=enfants,
                marital_status='married' if chef else 'single',
                bank_rib=fake.numerify('#' * 20),
                # Les trois premiers salariés utilisent l'app : ils pourront
                # pointer et demander un congé depuis le mobile.
                user=self.users[i] if i < min(3, len(self.users)) else None,
            ))

        # Pointages des 45 derniers jours : c'est ce qui alimente la paie.
        for employee in self.employees:
            regime = employee.schedule
            repos = {6} if regime.days_per_week >= 6 else {5, 6}
            for delta in range(100, 0, -1):
                jour = aujourdhui - timedelta(days=delta)
                if jour.weekday() in repos or not employee.is_employed_on(jour):
                    continue
                if random.random() < 0.04:      # absence occasionnelle
                    continue
                retard = random.choice([0, 0, 0, 5, 12, 25])
                sup = random.choice([0, 0, 0, 0, 45, 90])
                for sens, heure in (
                    ('in', datetime.combine(jour, regime.start_time) + timedelta(minutes=retard)),
                    ('out', datetime.combine(jour, regime.end_time) + timedelta(minutes=sup)),
                ):
                    AttendancePunch.objects.create(
                        company=self.company, employee=employee, direction=sens,
                        punched_at=timezone.make_aware(heure), source='mobile',
                        # Coordonnées autour de Tunis, avec la dispersion d'un
                        # relevé GPS réel.
                        latitude=Decimal('36.8065') + Decimal(str(round(random.uniform(-0.05, 0.05), 6))),
                        longitude=Decimal('10.1815') + Decimal(str(round(random.uniform(-0.05, 0.05), 6))),
                        accuracy_m=random.randint(5, 30), device='Android 14',
                    )
                rebuild_day(employee, jour)

        # Congés : un approuvé, un en attente, un arrêt maladie.
        cp = LeaveType.objects.get(company=self.company, code='CP')
        mal = LeaveType.objects.get(company=self.company, code='MAL')

        approuve = LeaveRequest(
            company=self.company, employee=self.employees[0], leave_type=cp,
            start_date=aujourdhui + timedelta(days=12),
            end_date=aujourdhui + timedelta(days=15),
            reason='Congé familial')
        submit(approuve)
        approve(approuve, user=self.users[0], note='Accordé')

        attente = LeaveRequest(
            company=self.company, employee=self.employees[3], leave_type=cp,
            start_date=aujourdhui + timedelta(days=25),
            end_date=aujourdhui + timedelta(days=27),
            reason='Événement familial')
        submit(attente)

        maladie = LeaveRequest(
            company=self.company, employee=self.employees[2], leave_type=mal,
            start_date=aujourdhui - timedelta(days=8),
            end_date=aujourdhui - timedelta(days=4),
            reason='Arrêt de travail')
        submit(maladie)

        # Trois mois de paie clôturés : un seul ne suffirait pas à donner un
        # montant à la CNSS trimestrielle du tableau de bord.
        curseur = aujourdhui.replace(day=1)
        for _ in range(3):
            mois = curseur - timedelta(days=1)          # dernier jour du mois précédent
            periode = PayrollPeriod.objects.create(
                company=self.company, year=mois.year, month=mois.month,
                payment_date=mois + timedelta(days=5))
            compute_period(periode)
            try:
                close_period(periode, user=self.users[0])
            except Exception:
                pass    # mois sans bulletin : sans gravité
            curseur = mois.replace(day=1)

        # Mois courant : laissé ouvert pour pouvoir dérouler soi-même le calcul.
        PayrollPeriod.objects.create(
            company=self.company, year=aujourdhui.year, month=aujourdhui.month)

    # ------------------------------------------------------------------ #
    # Contracts catalog
    # ------------------------------------------------------------------ #
    def create_contract_catalog(self):
        # Depuis la fusion des catalogues, les prestations vendues sous contrat
        # sont des articles comme les autres : même référentiel que les achats,
        # le stock et les passages.
        cat, _ = Category.objects.get_or_create(
            company=self.company, name='Prestations de service')
        catalog = [
            ('Nettoyage de bureaux', 'cleaning', Decimal('850.00')),
            ('Nettoyage industriel', 'cleaning', Decimal('1450.00')),
            ('Gardiennage jour', 'security', Decimal('980.00')),
            ('Gardiennage nuit', 'security', Decimal('1120.00')),
            ('Maintenance technique', 'maintenance', Decimal('420.00')),
            ('Espaces verts', 'maintenance', Decimal('380.00')),
        ]
        products = []
        for i, (name, _activite, price) in enumerate(catalog):
            product, _ = Article.objects.get_or_create(
                company=self.company, name=name,
                defaults=dict(code=f'PRD-{i+1:03d}', article_type='service',
                              category=cat, sale_price=price,
                              cost=price * Decimal('0.55'),
                              pricing_model='per_month', is_active=True,
                              can_be_sold=True, can_be_purchased=False),
            )
            products.append(product)
        return products

    def create_contracts(self):
        contracts = []
        statuses = ['active', 'active', 'active', 'active', 'pending_approval', 'suspended', 'draft', 'expired']
        company_customers = [c for c in self.customers if c.is_company]
        for i, contact in enumerate(company_customers[:len(statuses)]):
            status = statuses[i]
            start = self.today - timedelta(days=random.randint(30, 720))
            end = start + timedelta(days=random.randint(365, 1095))
            contract = Contract.objects.create(
                company=self.company, contact=contact,
                contract_number=f'CTR-{self.today.year}-{i+1:04d}',
                title=f"Contrat de services — {contact.name}",
                description=fake.sentence(nb_words=12),
                contract_type=random.choice(['cleaning', 'security', 'maintenance', 'service']),
                start_date=start, end_date=end, auto_renewal=random.choice([True, False]),
                currency=self.company.default_currency, payment_frequency='monthly',
                status=status, assigned_user=random.choice(self.users), created_by=self.users[0],
            )
            contact_sites = [s for s in self.sites if contact in s.contacts.all()]
            num_lines = random.randint(1, 2)
            for _ in range(num_lines):
                product = random.choice(self.contract_products)
                site = random.choice(contact_sites) if contact_sites else None
                ContractLine.objects.create(
                    contract=contract, article=product, site=site,
                    description=product.name, quantity=1, unit_price=product.sale_price,
                    discount_percent=Decimal('0.00'),
                )
            if status == 'active':
                # La fréquence de passage d'un client vit dans sa convention —
                # le seul modèle que le planning et la facturation lisent.
                par_mois = random.choice([1, 2, 4])
                Convention.objects.get_or_create(
                    company=self.company, contact=contact,
                    defaults=dict(date_start=start, article=product,
                                  **{mois: par_mois for mois in MOIS_CONVENTION}),
                )
            contracts.append(contract)
        return contracts

    # ------------------------------------------------------------------ #
    # Scheduling (passages)
    # ------------------------------------------------------------------ #
    def create_appointments(self):
        agents = [u for u in self.users if u.usercompanyrole_set.filter(company=self.company, role='agent').exists()]
        if not agents:
            agents = self.users[:2]
        appointments = []
        active_contracts = [c for c in self.contracts if c.status == 'active']
        for contract in active_contracts:
            contact = contract.contact
            contact_sites = [s for s in self.sites if contact in s.contacts.all()]
            site = random.choice(contact_sites) if contact_sites else None
            for day_offset in range(-45, 7):
                if random.random() > 0.35:
                    continue
                appt_date = self.today + timedelta(days=day_offset)
                is_past = appt_date < self.today
                status = 'planned'
                check_in = check_out = None
                if is_past:
                    status = random.choices(['done', 'cancelled'], weights=[9, 1])[0]
                    if status == 'done':
                        start_dt = timezone.make_aware(timezone.datetime.combine(appt_date, timezone.datetime.min.time()).replace(hour=8))
                        check_in = start_dt + timedelta(minutes=random.randint(-10, 20))
                        check_out = check_in + timedelta(hours=random.randint(2, 5))
                appt = Appointment.objects.create(
                    company=self.company, agent=random.choice(agents), client=contact, site=site,
                    date=appt_date, start_time=timezone.datetime.min.time().replace(hour=random.choice([8, 9, 14])),
                    end_time=None, check_in_at=check_in, check_out_at=check_out,
                    status=status, created_by=self.users[0],
                )
                appointments.append(appt)
                if status == 'done' and random.random() < 0.4 and self.articles:
                    consumable = random.choice([a for a in self.articles if a.article_type != 'service'])
                    AppointmentProduct.objects.create(
                        appointment=appt, article=consumable, article_name=consumable.name,
                        quantity=random.randint(1, 3),
                    )
        for _ in range(4):
            done_appts = [a for a in appointments if a.status == 'done']
            if not done_appts:
                break
            appt = random.choice(done_appts)
            PassageRequest.objects.create(
                company=self.company, appointment=appt, agent=appt.agent,
                kind=random.choice(['check_in', 'check_out']),
                status=random.choice(['pending', 'approved', 'rejected']),
                resolved_at=timezone.now() if random.random() < 0.6 else None,
            )
        return appointments

    # ------------------------------------------------------------------ #
    # Sales orders (devis)
    # ------------------------------------------------------------------ #
    def create_sales_orders(self):
        orders = []
        statuses = ['draft', 'sent', 'sent', 'confirmed', 'confirmed', 'expired', 'cancelled', 'draft', 'sent', 'confirmed']
        for i, status in enumerate(statuses):
            contact = random.choice(self.customers + self.leads)
            order_date = timezone.now() - timedelta(days=random.randint(5, 120))
            order = SalesOrder.objects.create(
                company=self.company, contact=contact, order_number='',
                order_date=order_date, validity_date=(order_date + timedelta(days=30)).date(),
                status='draft', currency=self.company.default_currency,
                vendor=random.choice(self.users), sales_team='Tunisie',
                notes=fake.sentence(nb_words=10),
            )
            num_items = random.randint(1, 3)
            for seq, article in enumerate(random.sample(self.articles, num_items), start=1):
                SalesOrderItem.objects.create(
                    sales_order=order, article=article, description=article.name,
                    quantity=random.randint(1, 4), unit_price=article.sale_price,
                    tax_rate=Decimal('0.19'), sequence=seq,
                )
            order.status = status
            order.stamp_duty = Decimal('1.000')
            if status == 'sent':
                order.sent_at = timezone.now() - timedelta(days=random.randint(1, 20))
            elif status == 'confirmed':
                order.sent_at = timezone.now() - timedelta(days=random.randint(10, 30))
                order.confirmed_at = timezone.now() - timedelta(days=random.randint(1, 9))
            order.save()
            orders.append(order)
        return orders

    # ------------------------------------------------------------------ #
    # Invoices
    # ------------------------------------------------------------------ #
    def create_invoices(self):
        invoices = []

        # Convert a few confirmed quotes into real invoices.
        for order in [o for o in self.sales_orders if o.status == 'confirmed']:
            invoice = order.convert_to_invoice(user=self.users[0])
            invoice.invoice_date = (order.confirmed_at or timezone.now()).date()
            invoice.save()
            invoices.append(invoice)

        # Direct invoices spread over the last 6 months.
        plans = []
        for _ in range(24):
            plans.append(random.choices(
                ['paid', 'partially_paid', 'overdue', 'open', 'draft'],
                weights=[40, 15, 20, 15, 10])[0])

        for outcome in plans:
            contact = random.choice(self.customers)
            days_ago = random.randint(3, 180)
            invoice_date = self.today - timedelta(days=days_ago)
            invoice = Invoice.objects.create(
                company=self.company, contact=contact, status='draft',
                invoice_date=invoice_date, due_date=invoice_date + timedelta(days=30),
                currency=self.company.default_currency, sales_team='Tunisie',
                assigned_user=random.choice(self.users),
            )
            num_items = random.randint(1, 4)
            for seq, article in enumerate(random.sample(self.articles, num_items), start=1):
                InvoiceItem.objects.create(
                    invoice=invoice, article=article, description=article.name,
                    quantity=random.randint(1, 5), unit_price=article.sale_price,
                    tax_rate=Decimal('0.19'), sequence=seq,
                )

            if outcome == 'draft':
                invoices.append(invoice)
                continue

            invoice.status = 'open'
            invoice.save()

            if outcome == 'paid':
                Payment.objects.create(
                    company=self.company, invoice=invoice, contact=contact,
                    amount=invoice.total_amount, payment_date=invoice_date + timedelta(days=random.randint(1, 25)),
                    payment_method=random.choice(['bank_transfer', 'check', 'cash']),
                    status='completed', recorded_by=self.users[0],
                )
            elif outcome == 'partially_paid':
                partial = d(invoice.total_amount * Decimal('0.5'))
                Payment.objects.create(
                    company=self.company, invoice=invoice, contact=contact,
                    amount=partial, payment_date=invoice_date + timedelta(days=random.randint(1, 20)),
                    payment_method='bank_transfer', status='completed', recorded_by=self.users[0],
                )
            elif outcome == 'overdue':
                invoice.due_date = self.today - timedelta(days=random.randint(1, 60))
                invoice.save()
            invoices.append(invoice)

        return invoices

    # ------------------------------------------------------------------ #
    # Delivery notes / recurring invoices / reminders
    # ------------------------------------------------------------------ #
    def create_delivery_notes(self):
        candidates = [inv for inv in self.invoices if inv.status != 'draft']
        for invoice in random.sample(candidates, min(10, len(candidates))):
            note = DeliveryNote.objects.create(
                company=self.company, contact=invoice.contact, invoice=invoice,
                delivery_date=invoice.invoice_date, created_by=self.users[0],
            )
            for item in invoice.line_items.all()[:3]:
                DeliveryNoteItem.objects.create(
                    delivery_note=note, description=item.description,
                    quantity=item.quantity, unit='forfait',
                )

    def create_recurring_invoices(self):
        active_contracts = [c for c in self.contracts if c.status == 'active'][:3]
        for contract in active_contracts:
            recurring = RecurringInvoice.objects.create(
                company=self.company, contact=contract.contact,
                title=f"Facturation mensuelle — {contract.title}",
                currency=self.company.default_currency, frequency='monthly',
                next_run=self.today + timedelta(days=random.randint(3, 25)),
                due_days=30, auto_send=False, is_active=True,
            )
            for line in contract.lines.all()[:2]:
                RecurringInvoiceItem.objects.create(
                    recurring=recurring, description=line.description or line.article.name,
                    quantity=line.quantity, unit_price=line.unit_price, tax_rate=Decimal('0.19'),
                )

    def create_invoice_reminders(self):
        overdue = [inv for inv in self.invoices if inv.status == 'overdue']
        for invoice in overdue[:5]:
            InvoiceReminder.objects.create(
                company=self.company, invoice=invoice, level_days=7,
                sent_to=invoice.contact.email or 'contact@example.com', success=True,
            )

    # ------------------------------------------------------------------ #
    # Accounting postings
    # ------------------------------------------------------------------ #
    def post_accounting_entries(self):
        for invoice in Invoice.objects.filter(company=self.company).exclude(status__in=['draft', 'cancelled']):
            try:
                posting.post_invoice(invoice)
            except posting.PostingError as exc:
                self.stdout.write(self.style.WARNING(f'Écriture facture ignorée ({invoice.invoice_number}) : {exc}'))
        for payment in Payment.objects.filter(company=self.company, status='completed'):
            try:
                posting.post_payment(payment)
            except posting.PostingError as exc:
                self.stdout.write(self.style.WARNING(f'Écriture règlement ignorée ({payment.payment_number}) : {exc}'))

    # ------------------------------------------------------------------ #
    # CRM
    # ------------------------------------------------------------------ #
    def create_crm_data(self):
        stages = get_company_stages(self.company.id)
        stage_keys = [s.key for s in stages]

        # Les champs personnalisés sont désormais communs à toutes les fiches
        # (apps.customfields) : la démo montre l'extension d'une opportunité.
        fields = [
            CustomFieldDefinition.objects.create(
                company=self.company, target='crm.opportunity', key='type_site',
                label='Type de site', field_type='choice',
                choices=['Bureau', 'Usine', 'Résidence', 'Commerce'], position=0),
            CustomFieldDefinition.objects.create(
                company=self.company, target='crm.opportunity', key='budget_mensuel',
                label='Budget mensuel estimé (TND)', field_type='number', position=1),
        ]

        templates = [
            EmailTemplate.objects.create(company=self.company, name='Relance devis',
                                          subject='Votre devis {titre} — toujours d\'actualité ?',
                                          body="Bonjour {client},\n\nJe reviens vers vous concernant le devis {titre} "
                                               "d'un montant de {montant}. Restons-nous disponibles pour en discuter ?\n\nCordialement,\n{utilisateur}"),
            EmailTemplate.objects.create(company=self.company, name='Bienvenue nouveau client',
                                          subject='Bienvenue chez {societe}',
                                          body="Bonjour {client},\n\nNous sommes ravis de démarrer notre collaboration. "
                                               "Votre interlocuteur dédié est {utilisateur}.\n\nCordialement."),
            EmailTemplate.objects.create(company=self.company, name='Remerciement fin de mission',
                                          subject='Merci pour votre confiance',
                                          body="Bonjour {client},\n\nMerci pour votre confiance sur {titre}. "
                                               "N'hésitez pas à nous solliciter pour tout nouveau besoin.\n\nCordialement,\n{utilisateur}"),
        ]

        commercials = [u for u in self.users if u.usercompanyrole_set.filter(company=self.company, role__in=['user', 'manager']).exists()] or self.users

        opportunities = []
        won_lost_pool = ['won'] * 5 + ['lost'] * 3
        open_pool = stage_keys * 3
        opp_contacts = list(self.leads) + list(self.customers)
        random.shuffle(opp_contacts)
        for i in range(16):
            contact = opp_contacts[i % len(opp_contacts)]
            if i < 8:
                stage = won_lost_pool[i] if i < len(won_lost_pool) else random.choice(stage_keys)
            else:
                stage = random.choice(open_pool)
            amount = Decimal(random.randint(1500, 25000))
            opp = Opportunity.objects.create(
                company=self.company, contact=contact,
                title=f"{random.choice(['Contrat', 'Prestation', 'Mission'])} {random.choice(['nettoyage', 'gardiennage', 'maintenance'])} — {contact.name}",
                stage=stage, amount=amount,
                probability=random.randint(10, 90) if stage not in ('won', 'lost') else (100 if stage == 'won' else 0),
                expected_close=self.today + timedelta(days=random.randint(-30, 60)),
                notes=fake.sentence(nb_words=15),
                assigned_to=random.choice(commercials), created_by=random.choice(commercials),
                custom_data={'type_site': random.choice(['Bureau', 'Usine', 'Résidence', 'Commerce']),
                             'budget_mensuel': random.randint(500, 3000)},
                lost_reason='Budget insuffisant' if stage == 'lost' else '',
            )
            opportunities.append(opp)

        for _ in range(10):
            opp = random.choice(opportunities)
            OpportunityTask.objects.create(
                company=self.company, opportunity=opp, contact=opp.contact,
                title=random.choice(['Relancer par téléphone', 'Envoyer le devis révisé', 'Planifier visite technique', 'Confirmer le budget']),
                due_date=self.today + timedelta(days=random.randint(-10, 20)),
                done=random.random() < 0.4, assigned_to=opp.assigned_to, created_by=opp.created_by,
            )

        kinds = ['call', 'email', 'whatsapp', 'meeting', 'note']
        for _ in range(25):
            contact = random.choice(self.contacts)
            opp = random.choice(opportunities) if random.random() < 0.6 else None
            kind = random.choice(kinds)
            activity = Activity.objects.create(
                company=self.company, contact=contact, opportunity=opp, kind=kind,
                summary=fake.sentence(nb_words=8),
                details=fake.sentence(nb_words=20) if random.random() < 0.5 else '',
                happened_at=timezone.now() - timedelta(days=random.randint(0, 60), hours=random.randint(0, 23)),
                created_by=random.choice(commercials),
            )
            if kind == 'email' and random.random() < 0.5:
                Activity.objects.filter(pk=activity.pk).update(
                    email_token=fake.uuid4()[:24], opened_at=activity.happened_at + timedelta(hours=random.randint(1, 48)),
                )

        year = self.today.year
        for user in commercials:
            for month in range(1, 7):
                SalesTarget.objects.get_or_create(
                    company=self.company, user=user, year=year, month=month,
                    defaults={'amount': Decimal(random.randint(8000, 20000))},
                )

        LeadForm.objects.create(company=self.company, name='Formulaire site web',
                                 title='Demande de devis en ligne', is_active=True,
                                 leads_count=len(self.leads))

        sequence = Sequence.objects.create(company=self.company, name='Relance devis (3 étapes)', is_active=True)
        SequenceStep.objects.create(sequence=sequence, day_offset=0, kind='email', email_template=templates[0])
        SequenceStep.objects.create(sequence=sequence, day_offset=3, kind='email', email_template=templates[0])
        SequenceStep.objects.create(sequence=sequence, day_offset=7, kind='task', task_title='Relancer par téléphone si toujours sans réponse')

        open_opportunities = [o for o in opportunities if o.is_open]
        for i, opp in enumerate(random.sample(open_opportunities, min(4, len(open_opportunities)))):
            enrollment = SequenceEnrollment.objects.create(
                company=self.company, sequence=sequence, opportunity=opp,
                last_step_done=random.choice([-1, 0, 1]), is_done=(i == 0),
            )
            SequenceEnrollment.objects.filter(pk=enrollment.pk).update(
                started_on=self.today - timedelta(days=random.randint(1, 10)))

        self.crm_opportunities = opportunities

    # ------------------------------------------------------------------ #
    # Purchasing
    # ------------------------------------------------------------------ #
    def create_purchasing_data(self):
        purchasable = [a for a in self.articles if a.can_be_purchased]
        for article in purchasable:
            for supplier in random.sample(self.suppliers, min(2, len(self.suppliers))):
                ArticleSupplier.objects.get_or_create(
                    company=self.company, article=article, supplier=supplier,
                    defaults=dict(cost=article.cost, is_preferred=random.choice([True, False])),
                )

        statuses = ['draft', 'sent', 'sent', 'received', 'received', 'cancelled']
        orders = []
        for status in statuses:
            supplier = random.choice(self.suppliers)
            order = PurchaseOrder.objects.create(
                company=self.company, supplier=supplier,
                order_date=self.today - timedelta(days=random.randint(2, 60)),
                expected_date=self.today + timedelta(days=random.randint(1, 15)),
                status='draft',
            )
            for article in random.sample(purchasable, random.randint(1, 3)):
                PurchaseOrderItem.objects.create(
                    purchase_order=order, article=article, description=article.name,
                    quantity=random.randint(5, 40), unit_cost=article.cost,
                    received_quantity=random.randint(5, 40) if status == 'received' else 0,
                )
            order.status = status
            if status == 'received':
                order.received_at = timezone.now() - timedelta(days=random.randint(1, 10))
            order.save()
            orders.append(order)

        for order in [o for o in orders if o.status == 'received'][:2]:
            invoice = order.convert_to_invoice(user=self.users[0])
            invoice.invoice_date = self.today - timedelta(days=random.randint(1, 8))
            invoice.save()
            if random.random() < 0.6:
                SupplierPayment.objects.create(
                    company=self.company, supplier=order.supplier, purchase_invoice=invoice,
                    amount=d(invoice.total_amount * Decimal('0.6')),
                    payment_date=invoice.invoice_date + timedelta(days=random.randint(1, 10)),
                    payment_method='bank_transfer', recorded_by=self.users[0],
                )

        # Règlements AVEC retenue à la source : ce sont eux qui alimentent
        # l'export TEJ, obligatoire avant la fin du mois qui suit le paiement.
        #
        # Répartis sur QUATRE mois, et non sur un seul : le dépôt étant mensuel,
        # une démo concentrée sur un mois oblige à deviner lequel choisir, et
        # l'export échoue sur tous les autres. Créés systématiquement, jamais
        # au hasard — 1,5 % sur les services, 15 % sur les honoraires.
        prestations = [
            ('Prestation de nettoyage industriel', Decimal('1.5')),
            ("Honoraires d'expertise technique", Decimal('15')),
            ('Maintenance des équipements', Decimal('1.5')),
        ]
        numero = 900
        mois_reference = self.today.replace(day=1)
        for recul in range(4):
            # Le 12 de chaque mois : une date sûre, jamais hors du mois visé.
            mois = (mois_reference - timedelta(days=recul * 28)).replace(day=1)
            jour_reglement = mois.replace(day=12)
            if jour_reglement > self.today:
                jour_reglement = self.today

            for i, (libelle, taux) in enumerate(prestations):
                fournisseur = self.suppliers[(recul + i) % len(self.suppliers)]
                facture = PurchaseInvoice.objects.create(
                    company=self.company, supplier=fournisseur,
                    invoice_number=f'FA-{mois.year}-{numero}',
                    invoice_date=jour_reglement - timedelta(days=5),
                    due_date=jour_reglement + timedelta(days=25),
                    status='open', created_by=self.users[0],
                )
                numero += 1
                montant = d(Decimal(random.randint(800, 2500)))
                PurchaseInvoiceItem.objects.create(
                    purchase_invoice=facture, description=libelle,
                    quantity=1, unit_cost=montant,
                )
                facture.refresh_from_db()
                SupplierPayment.objects.create(
                    company=self.company, supplier=fournisseur, purchase_invoice=facture,
                    amount=d(facture.total_amount or montant),
                    payment_date=jour_reglement,
                    payment_method='bank_transfer', recorded_by=self.users[0],
                    withholding_rate=taux,
                )

        for _ in range(3):
            supplier = random.choice(self.suppliers)
            invoice = PurchaseInvoice.objects.create(
                company=self.company, supplier=supplier,
                invoice_number=fake.bothify('FA-####-????').upper(),
                invoice_date=self.today - timedelta(days=random.randint(5, 90)),
                status='open', created_by=self.users[0],
            )
            for article in random.sample(purchasable, random.randint(1, 3)):
                PurchaseInvoiceItem.objects.create(
                    purchase_invoice=invoice, article=article, description=article.name,
                    quantity=random.randint(3, 25), unit_cost=article.cost,
                )
            self.purchase_invoices = getattr(self, 'purchase_invoices', []) + [invoice]

        self.purchase_orders = orders

    # ------------------------------------------------------------------ #
    # Inventory
    # ------------------------------------------------------------------ #
    def create_inventory_data(self):
        wh_main = Warehouse.objects.create(company=self.company, name='Dépôt principal — Tunis', code='WH-TUN', is_active=True)
        wh_secondary = Warehouse.objects.create(company=self.company, name='Dépôt secondaire — Sfax', code='WH-SFX', is_active=True)
        stockable = [a for a in self.articles if a.article_type in ('consumable', 'stockable_product')]

        for article in stockable:
            StockMove.objects.create(
                company=self.company, article=article, warehouse=wh_main, move_type='in',
                quantity=random.randint(30, 120), unit_cost=article.cost,
                date=self.today - timedelta(days=random.randint(20, 90)),
                reference='Réception initiale', created_by=self.users[0],
            )
        for article in random.sample(stockable, min(8, len(stockable))):
            StockMove.objects.create(
                company=self.company, article=article, warehouse=wh_main, move_type='out',
                quantity=random.randint(2, 15), date=self.today - timedelta(days=random.randint(1, 30)),
                reference='Consommation intervention', created_by=self.users[0],
            )
        if stockable:
            StockMove.objects.create(
                company=self.company, article=random.choice(stockable), warehouse=wh_main,
                warehouse_dest=wh_secondary, move_type='transfer', quantity=10,
                date=self.today - timedelta(days=5), reference='Réassort dépôt Sfax', created_by=self.users[0],
            )
            StockMove.objects.create(
                company=self.company, article=random.choice(stockable), warehouse=wh_main, move_type='adjust',
                quantity=-2, date=self.today - timedelta(days=2), reference='Inventaire annuel',
                notes='Écart constaté lors du comptage physique', created_by=self.users[0],
            )

    # ------------------------------------------------------------------ #
    # Messaging
    # ------------------------------------------------------------------ #
    def create_messaging_data(self):
        group = Conversation.objects.create(company=self.company, is_group=True, name='Équipe Meridian', created_by=self.users[0])
        for user in self.users:
            ConversationParticipant.objects.create(conversation=group, user=user)

        manager = self.users[0]
        agent = next((u for u in self.users if u.usercompanyrole_set.filter(company=self.company, role='agent').exists()), self.users[-1])
        direct = Conversation.objects.create(company=self.company, is_group=False, created_by=manager)
        ConversationParticipant.objects.create(conversation=direct, user=manager)
        ConversationParticipant.objects.create(conversation=direct, user=agent)

        group_messages = [
            (self.users[0], "Bonjour à tous, planning de la semaine mis à jour."),
            (self.users[1], "Bien reçu, je m'occupe du site Carthage Mall demain matin."),
            (self.users[3], "Client Banque Zeytouna a confirmé pour le nettoyage industriel de vendredi."),
            (self.users[4], "Il manque des produits d'entretien au dépôt Sfax, je fais la demande."),
            (self.users[0], "Merci de valider vos pointages avant 18h."),
        ]
        last_at = timezone.now() - timedelta(days=6)
        for sender, content in group_messages:
            msg = Message.objects.create(conversation=group, sender=sender, content=content)
            last_at += timedelta(hours=random.randint(3, 20))
            Message.objects.filter(pk=msg.pk).update(created_at=last_at)
        Conversation.objects.filter(pk=group.pk).update(last_message_at=last_at)

        direct_messages = [
            (manager, "Bonjour, peux-tu confirmer ton arrivée sur site pour 8h ?"),
            (agent, "Bonjour, oui je serai sur place à 8h précises."),
            (manager, "Parfait, merci."),
        ]
        last_at2 = timezone.now() - timedelta(days=2)
        for sender, content in direct_messages:
            msg = Message.objects.create(conversation=direct, sender=sender, content=content)
            last_at2 += timedelta(hours=random.randint(1, 6))
            Message.objects.filter(pk=msg.pk).update(created_at=last_at2)
        Conversation.objects.filter(pk=direct.pk).update(last_message_at=last_at2)

        CallLog.objects.create(conversation=direct, caller=manager, callee=agent,
                                call_id=fake.uuid4(), status='answered',
                                answered_at=timezone.now() - timedelta(days=1), ended_at=timezone.now() - timedelta(days=1) + timedelta(minutes=4),
                                duration_seconds=240)
        CallLog.objects.create(conversation=direct, caller=agent, callee=manager,
                                call_id=fake.uuid4(), status='missed')

    # ------------------------------------------------------------------ #
    # Notifications
    # ------------------------------------------------------------------ #
    def create_notifications(self):
        for user in self.users:
            # Disabled for this company: this is demo data, not real events,
            # so no outbound email/push should ever fire for it.
            NotificationSettings.objects.get_or_create(
                user=user, company=self.company,
                defaults=dict(enabled=False),
            )

        overdue_invoices = [inv for inv in self.invoices if inv.status == 'overdue']
        paid_invoices = [inv for inv in self.invoices if inv.status == 'paid']
        samples = []
        for invoice in overdue_invoices[:3]:
            samples.append((NotificationType.INVOICE_OVERDUE, 'high', f"Facture {invoice.invoice_number} en retard de paiement",
                             f"Le client {invoice.contact.name} n'a pas réglé la facture {invoice.invoice_number}."))
        for invoice in paid_invoices[:3]:
            samples.append((NotificationType.INVOICE_PAID, 'medium', f"Facture {invoice.invoice_number} payée",
                             f"Le règlement de {invoice.contact.name} a été enregistré."))
        for contract in [c for c in self.contracts if c.status == 'active'][:2]:
            samples.append((NotificationType.CONTRACT_CREATED, 'low', f"Nouveau contrat — {contract.contact.name}",
                             f"Le contrat {contract.contract_number} a été créé."))
        samples.append((NotificationType.APPOINTMENT_ASSIGNED, 'medium', "Nouveau passage assigné",
                         "Un passage vous a été assigné pour demain."))
        samples.append((NotificationType.SYSTEM_ALERT, 'urgent', "Stock bas — Produits d'entretien",
                         "Le stock de produits d'entretien est sous le seuil minimum au dépôt Sfax."))
        samples.append((NotificationType.PASSAGE_REQUEST, 'medium', "Demande de validation de pointage",
                         "Un agent a demandé une validation manuelle de pointage."))

        for notif_type, priority, title, message in samples:
            for user in random.sample(self.users, min(2, len(self.users))):
                Notification.objects.create(
                    title=title, message=message, notification_type=notif_type, priority=priority,
                    recipient=user, company=self.company,
                    is_read=random.random() < 0.5,
                    created_by=self.users[0],
                )
