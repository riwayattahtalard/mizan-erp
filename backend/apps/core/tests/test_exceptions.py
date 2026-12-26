"""Une suppression refusée répond 409 avec une issue, jamais 500."""
from django.db.models import ProtectedError

from apps.contacts.models import Contact
from apps.core.exceptions import custom_exception_handler
from apps.core.retention import ProtectedRecord
from apps.core.tests.crud_base import CompanyAPITestCase


class DeletionRefusalTests(CompanyAPITestCase):

    def test_piece_conservee(self):
        response = custom_exception_handler(ProtectedRecord('Émettez un avoir.'), {})
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.data['code'], 'protected_record')

    def test_objet_encore_reference(self):
        contact = Contact.objects.create(company=self.company, name='Client')
        response = custom_exception_handler(ProtectedError('protégé', {contact}), {})
        self.assertEqual(response.status_code, 409)
        self.assertIn('Archivez-le', response.data['error'])

    def test_autres_erreurs_au_format_drf(self):
        # Le format standard est conservé : l'écran lit ``detail`` et les champs.
        response = self.client.post('/api/v1/contacts/', {}, format='json')
        self.assertEqual(response.status_code, 400)
        self.assertIn('name', response.data)
