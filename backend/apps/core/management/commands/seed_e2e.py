# backend/apps/core/management/commands/seed_e2e.py
"""
Jeu de données déterministe pour la recette automatisée (Cypress).

Contrairement à ``seed_showcase_demo`` — qui remplit une société de démonstration
avec des données aléatoires pour la montrer à un client — cette commande crée le
strict nécessaire, toujours identique d'une exécution à l'autre : les tests
peuvent donc affirmer des montants et des libellés exacts.

Tout est repéré par un code stable (``E2E-…``) et créé par ``get_or_create`` :
la commande est rejouable sans dupliquer quoi que ce soit, et elle ne touche
jamais aux enregistrements qui ne portent pas ces codes.

Usage :
    python manage.py seed_e2e [--company "Rock Star Games"] [--json]

⚠ Les deux premiers clients portent de VRAIES adresses e-mail et de VRAIS
numéros de téléphone (relance de facture, notification d'automatisation). Les
scénarios qui envoient pour de bon sont désactivés par défaut côté Cypress
(cf. CYPRESS_REAL_NOTIFICATIONS) : ne les activer que ponctuellement.
"""
import json
from datetime import date
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import BaseCommand
from django.db import transaction

from apps.accounting.models import LedgerAccount
from apps.articles.models import Article, Category, Unit
from apps.companies.features import PLAN_ORDER
from apps.companies.models import Company
from apps.contacts.models import Contact
from apps.fiscal.models import FiscalYear, TaxRate
from apps.inventory.models import Warehouse
from apps.sites.models import Site
from apps.users.models import UserCompanyRole

User = get_user_model()

DEFAULT_COMPANY = "Rock Star Games"
DEFAULT_PASSWORD = "E2ePassw0rd!"

# Comptes de test. L'administrateur voit tout ; le compte restreint sert à
# vérifier le cloisonnement par section — sans lui, aucun test ne prouve qu'une
# permission refuse réellement quelque chose.
ADMIN_EMAIL = "e2e.admin@rockstar.test"
# Matricules fictifs au format TEIF (7 chiffres, clé, code TVA, catégorie, 000).
E2E_SUPPLIER_MF = '9999990ZAM000'
E2E_CUSTOMER_MF = '9999991ZAM000'
LIMITED_EMAIL = "e2e.limite@rockstar.test"
# Deux sections, pas une de plus : c'est tout l'intérêt de ce compte. Les
# routes indispensables au démarrage (/companies/ et .../entitlements/) sont
# désormais exemptées du cloisonnement côté serveur — auparavant leur refus
# renvoyait ce compte à l'écran de connexion, rendant les permissions par
# section inutilisables.
LIMITED_MODULES = ["dashboard", "contacts"]

# Clients de recette. Les deux premiers portent des coordonnées réelles pour
# tester les envois (e-mail, SMS) de bout en bout ; le troisième est fictif et
# sert aux scénarios destructifs (modification, archivage, suppression).
CONTACTS = [
    {
        "customer_code": "E2E-C1",
        "name": "Utilisateur Demo",
        "email": "client1@exemple.tn",
        "phone": "+21627435305",
        "mobile": "+21627435305",
        "client_type": "particulier",
        "is_company": False,
        "city": "Tunis",
        "zip_code": "1000",
        "street": "12 avenue Habib Bourguiba",
    },
    {
        "customer_code": "E2E-C2",
        "name": "Demo Utilisateur GTA",
        "company_name": "Demo Utilisateur GTA",
        "email": "client2@exemple.tn",
        "phone": "+21696843894",
        "mobile": "+21696843894",
        "client_type": "societe",
        "is_company": True,
        "contact_person_name": "Utilisateur Demo",
        "contact_person_email": "client2@exemple.tn",
        "city": "Ariana",
        "zip_code": "2080",
        "street": "5 rue de la Liberté",
    },
    {
        "customer_code": "E2E-C3",
        "name": "Client Recette Automatisée",
        "company_name": "Recette Automatisée SARL",
        "email": "e2e.client@rockstar.test",
        "phone": "+21620000000",
        "client_type": "societe",
        "is_company": True,
        "city": "Sousse",
        "zip_code": "4000",
        "street": "Zone industrielle",
        # Également fournisseur : sans un tiers portant ce drapeau, l'écran des
        # achats ne propose aucun choix et le bon de commande est intestable.
        "is_supplier": True,
    },
]

# Prix choisis pour tomber juste : 100,000 × 19 % = 19,000 de TVA, total 119,000.
ARTICLES = [
    {
        "code": "E2E-ART-SERV",
        "name": "Prestation de recette",
        "article_type": "service",
        "sale_price": Decimal("100.00"),
        "cost": Decimal("40.00"),
        "tax_rate": Decimal("0.19"),
    },
    {
        "code": "E2E-ART-PROD",
        "name": "Fourniture de recette",
        "article_type": "product",
        "sale_price": Decimal("25.00"),
        "cost": Decimal("10.00"),
        "tax_rate": Decimal("0.19"),
    },
]


class Command(BaseCommand):
    help = "Crée le jeu de données déterministe utilisé par la recette Cypress."

    def add_arguments(self, parser):
        parser.add_argument('--company', default=DEFAULT_COMPANY,
                            help="Nom de la société de recette.")
        parser.add_argument('--password', default=DEFAULT_PASSWORD,
                            help="Mot de passe des comptes de recette.")
        parser.add_argument('--json', action='store_true',
                            help="N'imprime que le résumé JSON (consommé par Cypress).")

    @transaction.atomic
    def handle(self, *args, **options):
        quiet = options['json']
        self._reference_data(quiet)
        company = self._company(options['company'], quiet)
        self._unlock_accounts(quiet)
        self._archive_parcours(company, quiet)
        accounts = self._accounts(company, quiet)
        fiscal = self._fiscal(company, quiet)
        users = self._users(company, options['password'], quiet)
        contacts = self._contacts(company, quiet)
        self._assign_first_contact(contacts, self._limited_user, quiet)
        catalog = self._catalog(company, quiet)
        site = self._site(company, contacts["E2E-C1"], quiet)
        warehouse = self._warehouse(company, quiet)
        self._einvoice_identifiers(company, contacts["E2E-C1"], quiet)

        summary = {
            "company": {"id": company.id, "name": company.name},
            "password": options['password'],
            "users": users,
            "contacts": {code: c.id for code, c in contacts.items()},
            "articles": {code: a.id for code, a in catalog.items()},
            "site": {"id": site.id, "code": site.code},
            "warehouse": {"id": warehouse.id, "name": warehouse.name},
            "fiscal_year": fiscal,
            "ledger_accounts": accounts,
        }

        if quiet:
            self.stdout.write(json.dumps(summary, indent=2))
        else:
            self.stdout.write(self.style.SUCCESS(
                f"\n✅ Recette prête sur « {company.name} » (id={company.id})\n"
                f"   admin    : {ADMIN_EMAIL} / {options['password']}\n"
                f"   restreint: {LIMITED_EMAIL} / {options['password']} "
                f"(sections : {', '.join(LIMITED_MODULES)})\n"
                f"   clients  : {', '.join(contacts)}   articles : {', '.join(catalog)}\n"
            ))

    # ------------------------------------------------------------------ société

    def _company(self, name, quiet):
        company, created = Company.objects.get_or_create(
            name=name,
            defaults={
                'legal_name': name,
                'email': 'contact@rockstar.test',
                'phone': '+21670000000',
                'city': 'Tunis',
                'is_active': True,
            },
        )
        # Une société inactive ne donne accès à aucune app (entitlements) : tous
        # les appels d'API répondraient 403 et la recette serait illisible. Le
        # plan le plus élevé ouvre toutes les fonctionnalités vendables — sans
        # lui, la recette ne testerait que la moitié du produit et un 403
        # d'abonnement passerait pour une régression.
        highest_plan = PLAN_ORDER[-1]
        changed = []
        if not company.is_active:
            company.is_active = True
            changed.append('is_active')
        if company.plan != highest_plan:
            company.plan = highest_plan
            changed.append('plan')
        if changed:
            company.save(update_fields=changed)
        self._say(quiet, f"société « {company.name} »", created)
        return company

    def _einvoice_identifiers(self, company, contact, quiet):
        """Matricules au format TEIF pour la recette e-facture (mode simulation).

        Sans eux, la génération TEIF refuse — à raison — la société et le client
        de recette. Valeurs fictives mais au format exigé par le schéma TTN.
        """
        from apps.billing.teif import SUPPLIER_MF_RE
        from apps.fiscal.models import FiscalData

        if not SUPPLIER_MF_RE.match(company.tax_id or '') and \
                not Company.objects.filter(tax_id=E2E_SUPPLIER_MF).exclude(pk=company.pk).exists():
            company.tax_id = E2E_SUPPLIER_MF
            company.save(update_fields=['tax_id'])
        mf = E2E_CUSTOMER_MF
        FiscalData.objects.update_or_create(contact=contact, defaults={
            'company': company, 'unique_identifier': mf[:7], 'control_key': mf[7], 'tva_code': mf[8],
            'category_code': mf[9], 'establishment_number': mf[10:], 'fiscal_registration': mf,
        })
        self._say(quiet, f"matricules TEIF ({company.tax_id} / {mf})", False)

    def _unlock_accounts(self, quiet):
        """Lève le verrou anti-force-brute sur les comptes de recette.

        La campagne essaie délibérément un mauvais mot de passe ; à raison de
        plusieurs exécutions par jour, django-axes finit par bloquer le compte
        (6 échecs, 15 minutes) et *toute* la campagne échoue en 429 sans
        qu'aucun test ne soit en cause. Le verrou reste entier pour les vrais
        comptes — on ne purge que les adresses de recette.
        """
        try:
            from axes.models import AccessAttempt, AccessFailureLog
        except ImportError:  # axes absent (configuration allégée)
            return
        emails = [ADMIN_EMAIL, LIMITED_EMAIL]
        purges = AccessAttempt.objects.filter(username__in=emails).delete()[0]
        AccessFailureLog.objects.filter(username__in=emails).delete()
        self._say(quiet, f"verrou anti-force-brute purgé ({purges} tentative(s))", False)

    def _reference_data(self, quiet):
        """Référentiels minimaux, pour qu'une base vierge suffise.

        En intégration continue, la base est créée de zéro : ni pays, ni
        devise. La commande ``init_data`` les poserait, mais elle crée aussi un
        utilisateur et une société de démonstration dont la recette n'a que
        faire. On se limite donc au strict nécessaire — la Tunisie et le dinar
        — pour que ``manage.py seed_e2e`` soit suffisant à lui seul.
        """
        from apps.core.models import Country
        from apps.core.money import get_tnd_currency

        pays, cree = Country.objects.get_or_create(
            code='TN', defaults={'name': 'Tunisie', 'phone_code': '+216'})
        get_tnd_currency()
        self._say(quiet, f"référentiels (pays {pays.code}, dinar)", cree)

    def _archive_parcours(self, company, quiet):
        """Range les traces des campagnes précédentes.

        Le parcours client crée à chaque exécution un client et une prestation.
        Le client porte ensuite une facture validée : il ne peut donc plus être
        supprimé — et le répertoire enflait d'une fiche par campagne, au point
        de repousser les clients de recette hors de l'écran. On les désactive
        plutôt : la donnée comptable reste intacte, la liste reste lisible.
        """
        anciens = Contact.objects.filter(
            company=company, name__startswith='Client Parcours ', active=True,
        ).exclude(customer_code__startswith='E2E-')
        ranges = anciens.update(active=False)

        articles = Article.objects.filter(
            company=company, name__startswith='Prestation Parcours ', is_active=True,
        ).exclude(code__startswith='E2E-')
        ranges += articles.update(is_active=False)

        if ranges:
            self._say(quiet, f"traces de campagnes précédentes archivées ({ranges})", False)
        return ranges

    def _accounts(self, company, quiet):
        """Plan comptable tunisien : indispensable dès qu'une facture se comptabilise."""
        count = LedgerAccount.objects.filter(company=company).count()
        if count == 0:
            call_command('seed_tunisian_accounts', company=company.id, verbosity=0)
            count = LedgerAccount.objects.filter(company=company).count()
            self._say(quiet, f"plan comptable ({count} comptes)", True)
        else:
            self._say(quiet, f"plan comptable ({count} comptes)", False)
        return count

    def _fiscal(self, company, quiet):
        year = date.today().year
        fy, created = FiscalYear.objects.get_or_create(
            company=company, name=str(year),
            defaults={
                'start_date': date(year, 1, 1),
                'end_date': date(year, 12, 31),
                'is_current': True,
            },
        )
        self._say(quiet, f"exercice {fy.name}", created)

        tva, created = TaxRate.objects.get_or_create(
            company=company, tax_type='vat', name='TVA 19%',
            defaults={'rate': Decimal('0.19'), 'effective_from': date(year, 1, 1)},
        )
        self._say(quiet, "taux de TVA 19 %", created)
        return {"id": fy.id, "name": fy.name, "tax_rate_id": tva.id}

    # ---------------------------------------------------------------- comptes

    def _users(self, company, password, quiet):
        admin = self._user(
            company, ADMIN_EMAIL, "Recette", "Admin", password,
            role='company_admin', modules=None, quiet=quiet,
        )
        limited = self._user(
            company, LIMITED_EMAIL, "Recette", "Restreint", password,
            role='user', modules=LIMITED_MODULES, quiet=quiet,
        )
        self._limited_user = limited
        return {
            "admin": {"id": admin.id, "email": ADMIN_EMAIL},
            "limited": {"id": limited.id, "email": LIMITED_EMAIL,
                        "allowed_modules": LIMITED_MODULES},
        }

    def _user(self, company, email, first, last, password, role, modules, quiet):
        user, created = User.objects.get_or_create(
            username=email,
            defaults={'email': email, 'first_name': first, 'last_name': last,
                      'is_active': True},
        )
        # Le mot de passe est réaffirmé à chaque exécution : un test qui échoue
        # à se connecter doit venir de l'application, jamais d'un mot de passe
        # que quelqu'un aurait changé à la main sur cette base.
        user.email = email
        user.set_password(password)
        user.default_company = company
        user.save()

        # Les droits fins (voir tous les contacts, gérer les utilisateurs…) ne
        # sont pas passés ici : ``UserCompanyRole.save()`` les recalcule depuis
        # le rôle à chaque enregistrement. Les fixer donnerait l'illusion d'un
        # paramétrage que la base écrase aussitôt.
        UserCompanyRole.objects.update_or_create(
            user=user, company=company,
            defaults={'role': role, 'is_active': True, 'allowed_modules': modules},
        )
        self._say(quiet, f"compte {email} ({role})", created)
        return user

    # ---------------------------------------------------------------- données

    def _contacts(self, company, quiet):
        created_map = {}
        for spec in CONTACTS:
            spec = dict(spec)
            code = spec.pop('customer_code')
            contact, created = Contact.objects.get_or_create(
                company=company, customer_code=code,
                defaults={**spec, 'is_customer': True, 'status': 'customer',
                          'active': True},
            )
            if not created:
                # Réaligner : un test précédent a pu modifier la fiche.
                for field, value in spec.items():
                    setattr(contact, field, value)
                contact.is_customer = True
                contact.active = True
                contact.save()
            self._say(quiet, f"client {code} — {contact.name}", created)
            created_map[code] = contact
        return created_map

    def _assign_first_contact(self, contacts, limited_user, quiet):
        """Rattache un seul client au compte restreint.

        Le rôle « user » ne voit que les fiches qui lui sont assignées. Sans
        cette assignation il ne voit rien du tout, et le test de cloisonnement
        ne distingue plus « il ne voit que le sien » de « l'écran est cassé ».
        """
        contact = contacts["E2E-C1"]
        if contact.assigned_user_id != limited_user.id:
            contact.assigned_user = limited_user
            contact.save(update_fields=['assigned_user'])
        self._say(quiet, f"client {contact.customer_code} assigné au compte restreint", False)
        return contact

    def _catalog(self, company, quiet):
        unit, _ = Unit.objects.get_or_create(
            company=company, name='Unité',
            defaults={'category': 'Quantité', 'type': 'reference'},
        )
        category, _ = Category.objects.get_or_create(
            company=company, name='Recette automatisée',
        )
        articles = {}
        for spec in ARTICLES:
            spec = dict(spec)
            code = spec.pop('code')
            article, created = Article.objects.get_or_create(
                company=company, code=code,
                defaults={**spec, 'category': category, 'unit_of_measure': unit,
                          'is_active': True, 'can_be_sold': True,
                          'can_be_purchased': True},
            )
            if not created:
                for field, value in spec.items():
                    setattr(article, field, value)
                article.is_active = True
                article.save()
            self._say(quiet, f"article {code} — {article.sale_price}", created)
            articles[code] = article
        return articles

    def _site(self, company, contact, quiet):
        site, created = Site.objects.get_or_create(
            company=company, code='E2E-S1',
            defaults={
                'designation': 'Site de recette',
                'street': '12 avenue Habib Bourguiba',
                'city': 'Tunis',
                'zip_code': '1000',
                'latitude': Decimal('36.80000000'),
                'longitude': Decimal('10.18000000'),
                'geo_source': 'manual',
                'status': 'active',
                'unit_price_per_passage_per_month': Decimal('50.00'),
            },
        )
        site.contacts.add(contact)
        self._say(quiet, f"site {site.code}", created)
        return site

    def _warehouse(self, company, quiet):
        """Un dépôt : sans lui, aucun mouvement de stock n'est possible."""
        warehouse, created = Warehouse.objects.get_or_create(
            company=company, name='Dépôt de recette',
            defaults={'code': 'E2E-W1', 'is_active': True},
        )
        self._say(quiet, f"dépôt {warehouse.name}", created)
        return warehouse

    def _say(self, quiet, label, created):
        if quiet:
            return
        mark = self.style.SUCCESS('créé  ') if created else self.style.WARNING('existe')
        self.stdout.write(f"  {mark} {label}")
