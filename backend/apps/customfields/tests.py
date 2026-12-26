# backend/apps/customfields/tests.py
"""Tests des champs personnalisés.

Le point le plus important n'est pas qu'on puisse ajouter un champ, c'est que la
colonne JSON **reste propre** : une valeur qui n'a pas de définition, un nombre
écrit en toutes lettres ou une date au format américain doivent être refusés à
l'écriture. Une fois entrés, on ne les distingue plus des vraies données.
"""
from apps.core.tests.crud_base import CompanyAPITestCase
from apps.contacts.models import Contact
from apps.customfields import registry
from apps.customfields.models import CustomFieldDefinition
from apps.sites.models import Site


def _champ(company, *, target='contacts.contact', key='dossier', label='N° de dossier',
           field_type='text', choices=None, required=False, active=True, position=0):
    return CustomFieldDefinition.objects.create(
        company=company, target=target, key=key, label=label,
        field_type=field_type, choices=choices or [], is_required=required,
        is_active=active, position=position)


class CustomFieldsTestCase(CompanyAPITestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.company.plan = 'enterprise'
        cls.company.save(update_fields=['plan'])


# --------------------------------------------------------------------------
# Définition
# --------------------------------------------------------------------------
class DefinitionTests(CustomFieldsTestCase):
    BASE = '/api/v1/custom-fields/definitions/'

    def test_definition_crud_lifecycle(self):
        self.assert_crud_lifecycle(
            self.BASE,
            create_payload={
                'target': 'contacts.contact', 'key': 'num_dossier',
                'label': 'N° de dossier', 'field_type': 'text',
            },
            update_payload={'label': 'Numéro de dossier'})

    def test_fiche_inconnue_refusee(self):
        response = self.client.post(self.BASE, {
            'target': 'inexistant.chose', 'key': 'x', 'label': 'X',
        }, format='json')
        self.assertEqual(response.status_code, 400)

    def test_liste_de_choix_sans_options_refusee(self):
        response = self.client.post(self.BASE, {
            'target': 'contacts.contact', 'key': 'segment', 'label': 'Segment',
            'field_type': 'choice', 'choices': [],
        }, format='json')
        self.assertEqual(response.status_code, 400)

    def test_options_sur_un_champ_sans_liste_refusees(self):
        response = self.client.post(self.BASE, {
            'target': 'contacts.contact', 'key': 'note', 'label': 'Note',
            'field_type': 'text', 'choices': ['a', 'b'],
        }, format='json')
        self.assertEqual(response.status_code, 400)

    def test_cle_immuable(self):
        """Renommer la clé orphelinerait toutes les valeurs déjà saisies."""
        champ = _champ(self.company)
        response = self.client.patch(
            f'{self.BASE}{champ.id}/', {'key': 'autre_cle'}, format='json')
        self.assertEqual(response.status_code, 400)

    def test_cle_unique_par_fiche_seulement(self):
        """La même clé peut servir sur deux fiches différentes."""
        _champ(self.company, target='contacts.contact', key='reference')
        _champ(self.company, target='sites.site', key='reference')
        self.assertEqual(CustomFieldDefinition.objects.filter(key='reference').count(), 2)

    def test_champ_inactif_ne_peut_etre_obligatoire(self):
        response = self.client.post(self.BASE, {
            'target': 'contacts.contact', 'key': 'zombie', 'label': 'Zombie',
            'is_required': True, 'is_active': False,
        }, format='json')
        self.assertEqual(response.status_code, 400)

    def test_reserve_a_l_administration(self):
        from apps.users.models import User, UserCompanyRole

        simple = User.objects.create_user(
            username='simple_cf', email='simple_cf@example.com', password='pw',
            default_company=self.company)
        UserCompanyRole.objects.create(
            user=simple, company=self.company, role='user', is_active=True)
        self.client.force_authenticate(simple)
        self.assertEqual(self.client.get(self.BASE).status_code, 403)

    def test_definition_d_une_autre_societe_invisible(self):
        etranger = _champ(self.other_company, key='secret')
        self.assert_tenant_isolated(self.BASE, etranger.id)

    def test_fiches_extensibles_exposees(self):
        _champ(self.company, key='dossier')
        response = self.client.get(f'{self.BASE}targets/')
        self.assertEqual(response.status_code, 200)
        par_cle = {t['key']: t for t in response.data}
        self.assertIn('contacts.contact', par_cle)
        self.assertIn('sites.site', par_cle)
        self.assertEqual(par_cle['contacts.contact']['field_count'], 1)

    def test_toutes_les_fiches_declarees_existent(self):
        """Une cible du registre doit pointer sur un modèle porteur de custom_data."""
        for target in registry.all_targets():
            modele = target.model
            self.assertTrue(
                any(f.name == 'custom_data' for f in modele._meta.get_fields()),
                f'{target.key} : le modèle {target.model_label} n\'a pas de custom_data')


# --------------------------------------------------------------------------
# Valeurs
# --------------------------------------------------------------------------
class ValeurTests(CustomFieldsTestCase):
    CONTACTS = '/api/v1/contacts/'

    def _creer_contact(self, custom_data):
        return self.client.post(self.CONTACTS, {
            'name': 'Client Test', 'custom_data': custom_data,
        }, format='json')

    def test_valeur_enregistree_et_relue(self):
        _champ(self.company, key='dossier', field_type='text')
        response = self._creer_contact({'dossier': 'D-2026-118'})
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(response.data['custom_data'], {'dossier': 'D-2026-118'})

        contact = Contact.objects.get(id=response.data['id'])
        self.assertEqual(contact.custom_data['dossier'], 'D-2026-118')

    def test_cle_sans_definition_refusee(self):
        """C'est ce refus qui empêche la colonne JSON de devenir un dépotoir."""
        response = self._creer_contact({'inconnu': 'valeur'})
        self.assertEqual(response.status_code, 400)
        self.assertIn('inconnu', str(response.content, 'utf-8'))

    def test_nombre_converti(self):
        _champ(self.company, key='surface', field_type='number')
        response = self._creer_contact({'surface': '250.5'})
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(response.data['custom_data']['surface'], 250.5)

    def test_nombre_invalide_refuse(self):
        _champ(self.company, key='surface', field_type='number')
        self.assertEqual(self._creer_contact({'surface': 'beaucoup'}).status_code, 400)

    def test_date_normalisee(self):
        _champ(self.company, key='echeance', field_type='date')
        response = self._creer_contact({'echeance': '2026-11-30'})
        self.assertEqual(response.data['custom_data']['echeance'], '2026-11-30')
        self.assertEqual(self._creer_contact({'echeance': '11/30/2026'}).status_code, 400)

    def test_booleen_tolere_les_ecritures_courantes(self):
        _champ(self.company, key='vip', field_type='boolean')
        for saisi in (True, 'true', '1', 'oui'):
            response = self._creer_contact({'vip': saisi})
            self.assertEqual(response.status_code, 201, response.content)
            self.assertIs(response.data['custom_data']['vip'], True)

    def test_choix_hors_liste_refuse(self):
        _champ(self.company, key='segment', field_type='choice',
               choices=['Bureau', 'Usine'])
        self.assertEqual(self._creer_contact({'segment': 'Bureau'}).status_code, 201)
        self.assertEqual(self._creer_contact({'segment': 'Château'}).status_code, 400)

    def test_choix_multiples(self):
        _champ(self.company, key='services', field_type='multichoice',
               choices=['Nettoyage', 'Jardinage', 'Sécurité'])
        response = self._creer_contact({'services': ['Nettoyage', 'Sécurité']})
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(response.data['custom_data']['services'], ['Nettoyage', 'Sécurité'])
        self.assertEqual(self._creer_contact({'services': 'Nettoyage'}).status_code, 400)

    def test_champ_obligatoire_exige_a_la_saisie(self):
        _champ(self.company, key='dossier', required=True)
        self.assertEqual(self._creer_contact({}).status_code, 400)
        self.assertEqual(self._creer_contact({'dossier': 'D-1'}).status_code, 201)

    def test_modification_partielle_n_exige_pas_les_champs_obligatoires(self):
        """Changer un téléphone par l'API ne doit pas buter sur un champ Studio."""
        _champ(self.company, key='dossier', required=True)
        creation = self._creer_contact({'dossier': 'D-1'})
        contact_id = creation.data['id']

        response = self.client.patch(
            f'{self.CONTACTS}{contact_id}/', {'phone': '20 000 000'}, format='json')
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.data['custom_data']['dossier'], 'D-1')

    def test_valeur_vidée_disparait_de_la_colonne(self):
        _champ(self.company, key='dossier')
        creation = self._creer_contact({'dossier': 'D-1'})
        response = self.client.patch(
            f'{self.CONTACTS}{creation.data["id"]}/',
            {'custom_data': {'dossier': ''}}, format='json')
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.data['custom_data'], {})

    def test_definition_d_une_autre_societe_inapplicable(self):
        """Un champ défini chez le voisin ne doit pas s'écrire chez nous."""
        _champ(self.other_company, key='espion')
        self.assertEqual(self._creer_contact({'espion': 'x'}).status_code, 400)

    def test_champ_desactive_garde_ses_valeurs(self):
        champ = _champ(self.company, key='ancien')
        creation = self._creer_contact({'ancien': 'valeur historique'})
        champ.is_active = False
        champ.save(update_fields=['is_active'])

        response = self.client.get(f'{self.CONTACTS}{creation.data["id"]}/')
        self.assertEqual(response.data['custom_data']['ancien'], 'valeur historique')

    def test_meme_mecanisme_sur_une_autre_fiche(self):
        _champ(self.company, target='sites.site', key='lot', label='N° de lot')
        contact = Contact.objects.create(company=self.company, name='Syndic')
        response = self.client.post('/api/v1/sites/', {
            'code': 'S-OLIV', 'designation': 'Résidence Les Oliviers',
            'city': 'Tunis', 'contact': contact.id,
            'custom_data': {'lot': 'A-12'},
        }, format='json')
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(
            Site.objects.get(id=response.data['id']).custom_data, {'lot': 'A-12'})
