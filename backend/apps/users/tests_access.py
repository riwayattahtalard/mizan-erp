"""
Connexion et attribution des rôles : les deux portes d'entrée du produit.

Le reste de l'application suppose ces règles acquises. Si elles cèdent, aucun
filtre en aval ne rattrape : un utilisateur entré dans la mauvaise société y
est légitime aux yeux de toutes les autres vues.

Trois choses verrouillées :
  - on n'entre pas dans une société dont on n'est pas membre ;
  - on n'entre pas depuis une application que la société n'a pas souscrite ;
  - on ne s'attribue pas un rôle plus élevé que le sien.
"""
from apps.companies.models import Company
from apps.core.tests.crud_base import CompanyAPITestCase, make_company
from apps.users.models import User, UserCompanyRole

LOGIN = '/api/v1/auth/login/'
ROLES = '/api/v1/auth/roles/'


class LoginCompanySelectionTests(CompanyAPITestCase):
    """Le choix de société à la connexion est validé côté serveur."""

    def test_on_ne_peut_pas_selectionner_une_societe_dont_on_n_est_pas_membre(self):
        response = self.client.post(LOGIN, {
            'username': self.user.username,
            'password': 'pw',
            'company_id': self.other_company.id,
        }, format='json')

        self.assertEqual(
            response.status_code, 400,
            "Choisir la société d'autrui à la connexion doit être refusé au "
            "moment du jeton — après, plus rien ne distingue l'intrus d'un membre.",
        )

    def test_la_connexion_ne_liste_que_les_societes_dont_on_est_membre(self):
        response = self.client.post(LOGIN, {
            'username': self.user.username, 'password': 'pw',
        }, format='json')

        self.assertEqual(response.status_code, 200, response.content)
        listees = {c['id'] for c in response.data.get('available_companies', [])}
        self.assertIn(self.company.id, listees)
        self.assertNotIn(
            self.other_company.id, listees,
            'La liste de sociétés renvoyée à la connexion révèle des noms : '
            'elle ne doit contenir que les sociétés de l\'utilisateur.',
        )

    def test_un_role_desactive_ne_donne_plus_acces_a_la_societe(self):
        UserCompanyRole.objects.filter(
            user=self.user, company=self.company).update(is_active=False)

        response = self.client.post(LOGIN, {
            'username': self.user.username, 'password': 'pw',
        }, format='json')

        if response.status_code == 200:
            listees = {c['id'] for c in response.data.get('available_companies', [])}
            self.assertNotIn(
                self.company.id, listees,
                'Désactiver un rôle doit retirer la société de la liste : '
                "c'est le geste par lequel on révoque un départ.",
            )


class AppSubscriptionTests(CompanyAPITestCase):
    """
    Les deux applications mobiles sont vendues séparément : le refus doit tomber
    à la connexion, côté serveur. Un contrôle qui ne vivrait que dans l'app
    installée se contourne en installant l'autre app.
    """

    def test_une_societe_non_abonnee_a_l_app_est_refusee_a_la_connexion(self):
        from apps.companies.entitlements import CLIENT_APPS

        autre_app = next(app for app in CLIENT_APPS if app != 'agent')
        Company.objects.filter(pk=self.company.pk).update(enabled_apps=[autre_app])

        response = self.client.post(LOGIN, {
            'username': self.user.username, 'password': 'pw',
            'company_id': self.company.id,
        }, format='json', HTTP_X_APP_ID='agent')

        self.assertEqual(
            response.status_code, 400,
            "Une société non abonnée à l'application qui se connecte doit être "
            'refusée : c\'est la seule barrière entre deux produits facturés '
            'séparément.',
        )


class RoleEscalationTests(CompanyAPITestCase):
    """On ne s'attribue pas, ni à autrui, un rôle plus élevé que le sien."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.cible = User.objects.create_user(
            username='cible', email='cible@example.com', password='pw',
            default_company=cls.company,
        )

    def test_un_admin_de_societe_ne_cree_pas_de_super_admin(self):
        response = self.client.post(ROLES, {
            'user': self.cible.id,
            'role': 'super_admin',
            'is_active': True,
        }, format='json')

        self.assertEqual(
            response.status_code, 403,
            "Un company_admin qui peut fabriquer un super_admin peut franchir "
            'la frontière entre sociétés — le cloisonnement entier repose sur '
            'ce refus.',
        )
        self.assertFalse(
            UserCompanyRole.objects.filter(
                user=self.cible, role='super_admin').exists())

    def test_un_role_est_toujours_cree_dans_la_societe_de_la_requete(self):
        """Le corps de la requête ne choisit pas la société : l'en-tête validé le fait."""
        response = self.client.post(ROLES, {
            'user': self.cible.id,
            'role': 'user',
            'company': self.other_company.id,   # tentative d'injection
            'is_active': True,
        }, format='json')

        self.assertEqual(response.status_code, 201, response.content)
        role = UserCompanyRole.objects.get(pk=response.data['id'])
        self.assertEqual(
            role.company_id, self.company.id,
            'La société vient du contexte validé, jamais du corps de la requête.',
        )

    def test_un_utilisateur_sans_droit_de_gestion_ne_cree_aucun_role(self):
        simple = User.objects.create_user(
            username='simple', email='simple@example.com', password='pw',
            default_company=self.company,
        )
        UserCompanyRole.objects.create(
            user=simple, company=self.company, role='user', is_active=True,
            can_manage_users=False, allowed_modules=['users'],
        )
        self.client.force_authenticate(simple)

        response = self.client.post(ROLES, {
            'user': self.cible.id, 'role': 'company_admin', 'is_active': True,
        }, format='json')

        self.assertEqual(response.status_code, 403, response.content)


class OrphanCompanyTests(CompanyAPITestCase):
    """Un compte sans rôle actif ne doit rien voir, pas même une liste vide utile."""

    def test_un_compte_sans_societe_n_atteint_aucune_donnee(self):
        orphelin = User.objects.create_user(
            username='orphelin', email='orphelin@example.com', password='pw')
        self.client.force_authenticate(orphelin)
        self.client.credentials(HTTP_X_COMPANY_ID=str(self.company.id))

        response = self.client.get('/api/v1/contacts/')

        self.assertNotEqual(
            response.status_code, 200,
            "Un compte sans rôle qui force l'en-tête X-Company-ID ne doit rien "
            'obtenir : c\'est le scénario du compte révoqué qui garde son jeton.',
        )

    def test_une_societe_sans_membre_ne_fuit_pas_par_la_liste_des_societes(self):
        isolee = make_company('Isolee')
        response = self.client.get('/api/v1/companies/')

        self.assertEqual(response.status_code, 200, response.content)
        rows = response.data['results'] if isinstance(response.data, dict) and 'results' in response.data else response.data
        self.assertNotIn(isolee.id, [row['id'] for row in rows])
