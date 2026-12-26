# backend/apps/comments/tests.py
"""Tests des fils de discussion.

Le test central est ``test_pas_de_fil_sans_acces_a_la_section`` : tout le
module repose sur l'idée que **commenter, c'est lire**. Si ce contrôle cède,
une mention devient un canal de fuite — la notification porte le libellé du
document dans son message.
"""
from datetime import date, timedelta
from decimal import Decimal

from apps.billing.models import Invoice
from apps.comments.models import Comment
from apps.contacts.models import Contact
from apps.core.money import get_tnd_currency
from apps.core.tests.crud_base import CompanyAPITestCase
from apps.notifications.models import Notification
from apps.users.models import User, UserCompanyRole


def _membre(company, username, role='manager', modules=None):
    user = User.objects.create_user(
        username=username, email=f'{username}@example.com', password='pw',
        default_company=company)
    UserCompanyRole.objects.create(
        user=user, company=company, role=role, is_active=True,
        allowed_modules=modules)
    return user


class CommentTestCase(CompanyAPITestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.contact = Contact.objects.create(
            company=cls.company, name='Client Fil', is_customer=True)
        cls.facture = Invoice.objects.create(
            company=cls.company, contact=cls.contact, currency=get_tnd_currency(),
            invoice_date=date.today(), due_date=date.today() + timedelta(days=30))

    def url(self, suffixe='', facture=None):
        return f'/api/v1/comments/billing.invoice/{(facture or self.facture).pk}/{suffixe}'

    def poster(self, texte='Le client rappelle vendredi', mentions=None):
        return self.client.post(
            self.url(), {'body': texte, 'mentions': mentions or []}, format='json')


# --------------------------------------------------------------------------
# Cycle de vie
# --------------------------------------------------------------------------
class FilTests(CommentTestCase):

    def test_poster_et_relire(self):
        reponse = self.poster()
        self.assertEqual(reponse.status_code, 201, reponse.content)

        liste = self.client.get(self.url())
        self.assertEqual(liste.status_code, 200)
        self.assertEqual(len(liste.data), 1)
        self.assertEqual(liste.data[0]['body'], 'Le client rappelle vendredi')
        self.assertEqual(liste.data[0]['author'], self.user.id)

    def test_visibilite_interne_par_defaut(self):
        """Publier vers le client doit être un geste conscient, pas un oubli."""
        cree = self.poster()
        self.assertTrue(Comment.objects.get(pk=cree.data['id']).is_internal)
        self.assertTrue(cree.data['is_internal'])

    def test_message_partage_avec_le_client(self):
        reponse = self.client.post(
            self.url(), {'body': 'Technicien envoyé demain', 'is_internal': False},
            format='json')
        self.assertEqual(reponse.status_code, 201, reponse.content)
        self.assertFalse(reponse.data['is_internal'])
        self.assertFalse(reponse.data['is_from_client'])

    def test_message_vide_refuse(self):
        self.assertEqual(self.poster('   ').status_code, 400)

    def test_ordre_chronologique(self):
        self.poster('premier')
        self.poster('deuxième')
        self.poster('troisième')
        corps = [c['body'] for c in self.client.get(self.url()).data]
        self.assertEqual(corps, ['premier', 'deuxième', 'troisième'])

    def test_modification_signalee(self):
        """Un message réécrit en douce vaut moins qu'un message assumé."""
        cree = self.poster('erreur de frappe')
        reponse = self.client.patch(
            self.url(f"{cree.data['id']}/"), {'body': 'corrigé'}, format='json')
        self.assertEqual(reponse.status_code, 200, reponse.content)
        self.assertEqual(reponse.data['body'], 'corrigé')
        self.assertIsNotNone(reponse.data['edited_at'])

    def test_suppression_logique(self):
        """La place reste : sans elle, les réponses qui y renvoient deviennent illisibles."""
        cree = self.poster('à retirer')
        reponse = self.client.delete(self.url(f"{cree.data['id']}/"))
        self.assertEqual(reponse.status_code, 204)

        message = Comment.objects.get(pk=cree.data['id'])
        self.assertTrue(message.is_deleted)

        liste = self.client.get(self.url())
        self.assertEqual(len(liste.data), 1)
        self.assertEqual(liste.data[0]['body'], '')

    def test_on_ne_modifie_pas_le_message_d_un_autre(self):
        autre = _membre(self.company, 'collegue')
        cree = self.poster('mon message')

        self.client.force_authenticate(autre)
        self.client.credentials(HTTP_X_COMPANY_ID=str(self.company.id))
        reponse = self.client.patch(
            self.url(f"{cree.data['id']}/"), {'body': 'détourné'}, format='json')
        self.assertEqual(reponse.status_code, 403)

    def test_l_administration_peut_moderer(self):
        auteur = _membre(self.company, 'auteur_fil', role='user')
        self.client.force_authenticate(auteur)
        self.client.credentials(HTTP_X_COMPANY_ID=str(self.company.id))
        cree = self.poster('message déplacé')

        self.client.force_authenticate(self.user)   # company_admin
        self.client.credentials(HTTP_X_COMPANY_ID=str(self.company.id))
        self.assertEqual(
            self.client.delete(self.url(f"{cree.data['id']}/")).status_code, 204)


# --------------------------------------------------------------------------
# Accès
# --------------------------------------------------------------------------
class AccesTests(CommentTestCase):

    def test_pas_de_fil_sans_acces_a_la_section(self):
        """Commenter, c'est lire : le contrôle qui porte tout le module."""
        agent = _membre(self.company, 'agent_terrain', role='user', modules=['passages'])
        self.client.force_authenticate(agent)
        self.client.credentials(HTTP_X_COMPANY_ID=str(self.company.id))

        self.assertEqual(self.client.get(self.url()).status_code, 403)
        self.assertEqual(self.poster().status_code, 403)

    def test_acces_accorde_avec_le_module(self):
        comptable = _membre(self.company, 'comptable_fil', role='user',
                            modules=['billing'])
        self.client.force_authenticate(comptable)
        self.client.credentials(HTTP_X_COMPANY_ID=str(self.company.id))
        self.assertEqual(self.client.get(self.url()).status_code, 200)

    def test_objet_d_une_autre_societe_introuvable(self):
        """« Introuvable » et non « interdit » : sinon on teste l'existence chez le voisin."""
        etrangere = Invoice.objects.create(
            company=self.other_company,
            contact=Contact.objects.create(company=self.other_company, name='Voisin'),
            currency=get_tnd_currency(), invoice_date=date.today(),
            due_date=date.today() + timedelta(days=30))
        reponse = self.client.get(self.url(facture=etrangere))
        self.assertEqual(reponse.status_code, 404)

    def test_fiche_non_declaree_refusee(self):
        reponse = self.client.get('/api/v1/comments/hr.payslip/1/')
        self.assertEqual(reponse.status_code, 404)

    def test_enregistrement_inexistant(self):
        reponse = self.client.get('/api/v1/comments/billing.invoice/999999/')
        self.assertEqual(reponse.status_code, 404)


# --------------------------------------------------------------------------
# Mentions
# --------------------------------------------------------------------------
class MentionTests(CommentTestCase):

    @staticmethod
    def _mentions_recues(user):
        """Notifications de mention seulement.

        Compter toutes les notifications d'un compte rendrait le test faux :
        la création d'un rôle en émet déjà une (invitation), et l'assertion
        passerait au vert sans qu'aucune mention n'ait été envoyée.
        """
        return Notification.objects.filter(
            recipient=user, title__icontains='mentionné')

    def test_mention_notifie(self):
        collegue = _membre(self.company, 'mentionne')
        reponse = self.poster('@collègue peux-tu vérifier ?', mentions=[collegue.id])
        self.assertEqual(reponse.status_code, 201, reponse.content)

        recues = self._mentions_recues(collegue)
        self.assertEqual(recues.count(), 1)
        self.assertIn('Facture', recues.first().message)

    def test_l_auteur_ne_se_notifie_pas_lui_meme(self):
        reponse = self.poster('note pour moi', mentions=[self.user.id])
        self.assertEqual(reponse.status_code, 201)
        self.assertFalse(self._mentions_recues(self.user).exists())

    def test_mention_d_un_utilisateur_sans_acces_ignoree(self):
        """La notification porte le libellé du document : c'est une fuite si elle part."""
        agent = _membre(self.company, 'agent_sans_billing', role='user',
                        modules=['passages'])
        reponse = self.poster('regarde ça', mentions=[agent.id])
        self.assertEqual(reponse.status_code, 201, reponse.content)

        self.assertEqual(reponse.data['mention_names'], [])
        self.assertFalse(self._mentions_recues(agent).exists())

    def test_mention_d_une_autre_societe_ignoree(self):
        reponse = self.poster('bonjour', mentions=[self.other_user.id])
        self.assertEqual(reponse.status_code, 201)
        self.assertEqual(reponse.data['mention_names'], [])

    def test_liste_des_mentionnables(self):
        _membre(self.company, 'joignable', role='manager')
        _membre(self.company, 'non_joignable', role='user', modules=['passages'])

        reponse = self.client.get(self.url('mentionable/'))
        self.assertEqual(reponse.status_code, 200)
        noms = {u['name'] for u in reponse.data}
        self.assertNotIn('non_joignable', noms)
