"""
Liens entre sections : ce qu'une page lit dans un référentiel qui n'est pas le sien.

Le cloisonnement par section (``HasModuleAccess``) refusait la liste des
clients à qui n'avait que la facturation : la facture ne pouvait plus désigner
son client. Chaque test ici reproduit un écran réel avec un compte restreint à
la seule section de cet écran, et vérifie deux choses à la fois :

  - la lecture dont l'écran a besoin passe ;
  - l'écriture dans le référentiel d'autrui reste refusée.

La seconde moitié compte autant que la première : ouvrir la lecture ne doit
jamais ouvrir la gestion.
"""
from datetime import date
from decimal import Decimal

from apps.articles.models import Article
from apps.contacts.models import Contact
from apps.core.tests.crud_base import CompanyAPITestCase
from apps.users.models import User, UserCompanyRole


class ModuleLinkTestCase(CompanyAPITestCase):

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        # Offre la plus large : on teste les sections, pas l'abonnement.
        cls.company.plan = 'enterprise'
        cls.company.save(update_fields=['plan'])
        cls.entreprise = Contact.objects.create(
            company=cls.company, name='Clinique El Amen', is_company=True)
        cls.particulier = Contact.objects.create(
            company=cls.company, name='Mme Trabelsi', is_company=False)
        cls.article = Article.objects.create(
            company=cls.company, name='Désinsectisation', sale_price=Decimal('80.000'))

    # « manager » voit tout le portefeuille (can_see_all_contacts) : la
    # visibilité par assignation est une règle de rôle, hors de ce fichier.
    def restreint(self, modules, role='manager', username='restreint'):
        user = User.objects.create_user(
            username=username, email=f'{username}@example.com', password='pw',
            default_company=self.company)
        UserCompanyRole.objects.create(
            user=user, company=self.company, role=role, is_active=True,
            allowed_modules=modules)
        self.client.force_authenticate(user)
        self.client.credentials(HTTP_X_COMPANY_ID=str(self.company.id))
        return user

    def ids(self, response):
        return {row['id'] for row in self._results(response.data)}


class ReferentielsPartagesTests(ModuleLinkTestCase):
    """Listes de choix : client, article, site, dépôt."""

    def test_la_facturation_choisit_client_et_article_sans_gerer_le_repertoire(self):
        self.restreint(['billing'])

        reponse = self.client.get('/api/v1/contacts/')
        self.assertEqual(reponse.status_code, 200, reponse.content)
        self.assertEqual(
            self.ids(reponse), {self.entreprise.id, self.particulier.id},
            'Une facture peut viser une entreprise comme un particulier.')
        self.assertEqual(
            self.client.get(f'/api/v1/contacts/{self.particulier.id}/').status_code, 200)
        self.assertEqual(self.client.get('/api/v1/articles/articles/').status_code, 200)

        self.assertEqual(self.client.post(
            '/api/v1/contacts/', {'name': 'Intrus', 'is_company': True},
            format='json').status_code, 403)
        self.assertEqual(self.client.patch(
            f'/api/v1/articles/articles/{self.article.id}/', {'name': 'Renommé'},
            format='json').status_code, 403)
        self.assertEqual(
            self.client.get('/api/v1/contacts/documents/').status_code, 403,
            "Lire la liste des clients n'ouvre pas leurs pièces jointes.")

    def test_un_passage_choisit_ses_produits_dans_le_catalogue(self):
        self.restreint(['passages', 'scan'])
        self.assertEqual(self.client.get('/api/v1/articles/articles/').status_code, 200)
        self.assertEqual(self.client.post(
            '/api/v1/articles/articles/', {'name': 'Intrus'},
            format='json').status_code, 403)

    def test_le_planning_lit_les_sites_sans_drapeau_de_gestion(self):
        from apps.sites.models import Site

        site = Site.objects.create(company=self.company, code='S-1', designation='Bloc A')
        # Rôle sans can_manage_sites : la lecture était refusée, même à qui
        # avait la section Sites.
        self.restreint(['planning'], role='accountant')

        reponse = self.client.get('/api/v1/sites/')
        self.assertEqual(reponse.status_code, 200, reponse.content)
        self.assertIn(site.id, self.ids(reponse))
        self.assertEqual(self.client.post(
            '/api/v1/sites/', {'code': 'S-2', 'designation': 'Intrus'},
            format='json').status_code, 403)

    def test_la_caisse_choisit_son_depot(self):
        from apps.inventory.models import Warehouse

        depot = Warehouse.objects.create(company=self.company, name='Dépôt central')
        self.restreint(['pos'])

        reponse = self.client.get('/api/v1/inventory/warehouses/')
        self.assertEqual(reponse.status_code, 200, reponse.content)
        self.assertIn(depot.id, self.ids(reponse))
        self.assertEqual(self.client.post(
            '/api/v1/inventory/warehouses/', {'name': 'Intrus'},
            format='json').status_code, 403)
        self.assertEqual(
            self.client.get('/api/v1/inventory/moves/').status_code, 403,
            'Choisir un dépôt ne donne pas accès aux mouvements de stock.')


class EntreprisesTests(ModuleLinkTestCase):
    """« Entreprises » et « Contacts » : deux sections sur la même table."""

    def test_entreprises_ne_voit_que_les_personnes_morales(self):
        self.restreint(['companies'])

        reponse = self.client.get('/api/v1/contacts/')
        self.assertEqual(reponse.status_code, 200, reponse.content)
        self.assertEqual(self.ids(reponse), {self.entreprise.id})
        self.assertEqual(
            self.client.get(f'/api/v1/contacts/{self.particulier.id}/').status_code, 404)

    def test_entreprises_cree_une_entreprise_mais_pas_un_particulier(self):
        self.restreint(['companies'])

        ok = self.client.post('/api/v1/contacts/', {
            'name': 'Hôtel Exemple', 'is_company': True}, format='json')
        self.assertEqual(ok.status_code, 201, ok.content)

        refus = self.client.post('/api/v1/contacts/', {
            'name': 'M. Ben Ali', 'is_company': False}, format='json')
        self.assertEqual(refus.status_code, 400, refus.content)

        bascule = self.client.patch(f'/api/v1/contacts/{self.entreprise.id}/', {
            'is_company': False}, format='json')
        self.assertEqual(
            bascule.status_code, 400,
            "Basculer une entreprise en particulier la ferait sortir de la "
            "section par la porte de derrière.")

    def test_contacts_couvre_tout_le_portefeuille(self):
        self.restreint(['contacts'])
        reponse = self.client.get('/api/v1/contacts/')
        self.assertEqual(self.ids(reponse), {self.entreprise.id, self.particulier.id})

    def test_entreprises_ne_modifie_pas_la_societe_du_compte(self):
        self.restreint(['companies'])
        reponse = self.client.patch(
            f'/api/v1/companies/{self.company.id}/', {'name': 'Piratée'}, format='json')
        self.assertEqual(
            reponse.status_code, 403,
            "L'annuaire des clients n'a rien à voir avec la fiche légale de la "
            'société qui utilise le logiciel.')

    def test_entreprises_lit_le_catalogue_des_conventions_et_les_contrats(self):
        # Rôle sans can_manage_contracts : le drapeau garde l'écriture seule.
        self.restreint(['companies'], role='user')
        self.assertEqual(self.client.get('/api/v1/articles/articles/').status_code, 200)
        self.assertEqual(self.client.get('/api/v1/contracts/').status_code, 200)

    def test_entreprises_discute_sur_une_entreprise_pas_sur_un_particulier(self):
        self.restreint(['companies'])
        base = '/api/v1/comments/contacts.contact'
        self.assertEqual(
            self.client.get(f'{base}/{self.entreprise.id}/').status_code, 200)
        self.assertEqual(
            self.client.get(f'{base}/{self.particulier.id}/').status_code, 404)


class AnnuaireTests(ModuleLinkTestCase):
    """Désigner un collègue (messagerie, CRM) sans la section Utilisateurs."""

    def test_l_annuaire_est_ouvert_et_minimal(self):
        self.restreint(['messaging'])

        reponse = self.client.get('/api/v1/auth/users/directory/')
        self.assertEqual(reponse.status_code, 200, reponse.content)
        self.assertIn(self.user.id, {u['id'] for u in reponse.data})
        self.assertNotIn(
            self.other_user.id, {u['id'] for u in reponse.data},
            "L'annuaire ne liste que la société courante.")
        for champ in ('email', 'company_roles', 'last_login', 'is_staff'):
            self.assertNotIn(champ, reponse.data[0])

        self.assertEqual(
            self.client.get('/api/v1/auth/users/').status_code, 403,
            'La gestion des comptes reste à la section Utilisateurs.')

    def test_le_profil_distingue_admin_et_compte_non_restreint(self):
        reponse = self.client.get('/api/v1/auth/users/profile/')
        self.assertTrue(reponse.data['is_company_admin'])

        self.restreint(None, username='libre')
        reponse = self.client.get('/api/v1/auth/users/profile/')
        self.assertTrue(reponse.data['is_module_admin'])
        self.assertFalse(
            reponse.data['is_company_admin'],
            "Un compte non restreint voit toutes les sections, pas le paramétrage.")


class FacturationPassagesTests(ModuleLinkTestCase):
    """Le comptable facture les passages réalisés sans accéder au terrain."""

    def test_la_facturation_liste_les_passages_et_leurs_statistiques(self):
        from apps.scheduling.models import Appointment

        Appointment.objects.create(
            company=self.company, client=self.entreprise, agent=self.user,
            date=date.today(), start_time='09:00', end_time='10:00', status='done')
        self.restreint(['billing'])

        reponse = self.client.get('/api/v1/scheduling/appointments/', {'status': 'done'})
        self.assertEqual(reponse.status_code, 200, reponse.content)
        self.assertEqual(len(self._results(reponse.data)), 1)
        self.assertEqual(self.client.get('/api/v1/scheduling/stats/').status_code, 200)

        self.assertEqual(self.client.post('/api/v1/scheduling/appointments/', {
            'client': self.entreprise.id, 'agent': self.user.id,
            'date': str(date.today()), 'start_time': '14:00', 'end_time': '15:00',
        }, format='json').status_code, 403, 'Planifier reste au terrain.')
        self.assertEqual(self.client.get('/api/v1/scheduling/agents/').status_code, 403)


class AutresLiensTests(ModuleLinkTestCase):

    def test_l_espace_cabinet_lit_la_rentabilite_client(self):
        self.restreint(['accounting'])
        reponse = self.client.get('/api/v1/projects/client-profitability/')
        self.assertEqual(reponse.status_code, 200, reponse.content)
        self.assertEqual(self.client.get('/api/v1/projects/projects/').status_code, 403)

    def test_un_ouvrier_sans_section_choisit_son_type_de_conge(self):
        from apps.hr.leave import seed_leave_types
        from apps.hr.models import Employee

        seed_leave_types(self.company)
        ouvrier = self.restreint([], role='agent', username='ouvrier')
        Employee.objects.create(
            company=self.company, matricule='E9', first_name='Sami', last_name='Ouvrier',
            hire_date=date(2024, 1, 1), base_salary=Decimal('900.000'), user=ouvrier)

        reponse = self.client.get('/api/v1/hr/me/leave-types/')
        self.assertEqual(reponse.status_code, 200, reponse.content)
        self.assertTrue(reponse.data, 'Le formulaire de congé a besoin de types.')
        self.assertEqual(set(reponse.data[0]), {'id', 'code', 'name', 'requires_certificate'})
        self.assertEqual(self.client.get('/api/v1/hr/leave-types/').status_code, 403)
