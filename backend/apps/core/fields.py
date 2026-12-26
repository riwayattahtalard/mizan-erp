# backend/apps/core/fields.py
"""
Champs de modèle chiffrés (voir ``apps.core.crypto`` et CHIFFREMENT_DONNEES.md).

Usage :

    from apps.core.fields import EncryptedCharField, BlindIndexField

    class Employee(models.Model):
        cin = EncryptedCharField(max_length=20, blank=True)
        cin_bidx = BlindIndexField(source='cin')

Ce qu'il faut avoir en tête avant d'utiliser ces champs :

* la colonne SQL devient du ``text`` — un CIN de 8 caractères occupe une
  soixantaine d'octets une fois chiffré ;
* **plus aucun filtre SQL** n'est possible dessus : ni ``icontains``, ni ``gt``,
  ni ``Sum()``, ni tri. Pour l'égalité exacte, ajouter un ``BlindIndexField`` ;
* une valeur en clair reste lisible (``decrypt`` la renvoie telle quelle), ce
  qui permet de migrer une table sans interruption de service.
"""
import json

from django.db import models

from apps.core import crypto


class EncryptedFieldMixin:
    """Chiffre à l'écriture, déchiffre à la lecture.

    L'AAD est ``table.colonne`` : elle est résolue tardivement, car le champ ne
    connaît sa table qu'une fois attaché au modèle.
    """

    def _aad(self):
        model = getattr(self, 'model', None)
        table = model._meta.db_table if model is not None else 'unknown'
        return f'{table}.{self.name}'

    def get_prep_value(self, value):
        value = super().get_prep_value(value)
        if value is None or value == '':
            return value
        if crypto.is_encrypted(value):
            return value          # déjà chiffré (backfill relancé, copie d'objet)
        return crypto.encrypt(value, self._aad())

    def from_db_value(self, value, expression, connection):
        if value is None:
            return value
        return crypto.decrypt(value, self._aad())

    def to_python(self, value):
        if isinstance(value, str) and crypto.is_encrypted(value):
            value = crypto.decrypt(value, self._aad())
        return super().to_python(value)


class EncryptedTextField(EncryptedFieldMixin, models.TextField):
    """Texte long chiffré (adresse, notes, contenu de message)."""


class EncryptedCharField(EncryptedFieldMixin, models.TextField):
    """Texte court chiffré.

    Hérite de ``TextField`` et non de ``CharField`` : le chiffré dépasse
    toujours le ``max_length`` d'origine. ``max_length`` est accepté et sert
    uniquement à la validation de la valeur en clair (formulaires, admin).
    """

    def __init__(self, *args, max_length=None, **kwargs):
        self.plaintext_max_length = max_length
        super().__init__(*args, **kwargs)

    def deconstruct(self):
        name, path, args, kwargs = super().deconstruct()
        if self.plaintext_max_length is not None:
            kwargs['max_length'] = self.plaintext_max_length
        return name, path, args, kwargs

    def formfield(self, **kwargs):
        kwargs.setdefault('max_length', self.plaintext_max_length)
        return super().formfield(**kwargs)


class EncryptedJSONField(EncryptedFieldMixin, models.JSONField):
    """JSON chiffré : le document entier est sérialisé puis chiffré.

    Conséquence assumée : les requêtes par clé JSON (``field__cle``) ne
    fonctionnent plus. Réservé aux blobs de configuration qu'on lit en entier.
    """

    def get_prep_value(self, value):
        if value is None:
            return None
        if isinstance(value, str) and crypto.is_encrypted(value):
            return value
        # Sérialisation explicite : depuis Django 5, JSONField ne sérialise plus
        # dans get_prep_value() mais dans get_db_prep_value(), que l'on
        # court-circuite ici.
        encoded = json.dumps(value, cls=self.encoder)
        return crypto.encrypt(encoded, self._aad())

    def from_db_value(self, value, expression, connection):
        if value is None:
            return None
        decrypted = crypto.decrypt(value, self._aad())
        return models.JSONField.from_db_value(self, decrypted, expression, connection)

    def get_internal_type(self):
        # Le chiffré est du texte opaque. Sans cela, la base traiterait encore
        # la colonne comme du JSON : jsonb côté PostgreSQL, et une contrainte
        # CHECK (JSON_VALID(...)) côté SQLite que le chiffré ne satisfait pas.
        return 'TextField'

    def db_type(self, connection):
        return 'text'

    def db_check(self, connection):
        return None

    def get_db_prep_value(self, value, connection, prepared=False):
        # Court-circuite l'adaptation jsonb de JSONField : la colonne est du
        # texte, y envoyer un Jsonb ferait échouer l'insertion.
        if not prepared:
            value = self.get_prep_value(value)
        return value

    def to_python(self, value):
        if isinstance(value, str) and crypto.is_encrypted(value):
            value = crypto.decrypt(value, self._aad())
        return value


class BlindIndexField(models.CharField):
    """Empreinte HMAC d'un champ chiffré, pour la recherche par égalité exacte.

    Recalculée automatiquement à chaque sauvegarde à partir de ``source``.
    Ne jamais l'exposer par l'API : combinée à un domaine étroit (un CIN à huit
    chiffres), elle se force en quelques minutes si le poivre fuit.
    """

    def __init__(self, *args, source=None, **kwargs):
        self.source = source
        kwargs.setdefault('max_length', 32)
        kwargs.setdefault('blank', True)
        # Nullable : l'absence de valeur devient NULL, ce qui laisse un
        # ``unique=True`` cohabiter avec des milliers de lignes sans jeton.
        kwargs.setdefault('default', None if kwargs.get('null') else '')
        # unique=True crée déjà l'index : en ajouter un second serait redondant,
        # et sous PostgreSQL le passage db_index -> unique fait entrer en
        # collision les index « _like » (varchar_pattern_ops) des deux états.
        kwargs.setdefault('db_index', not kwargs.get('unique', False))
        kwargs.setdefault('editable', False)
        super().__init__(*args, **kwargs)

    def deconstruct(self):
        name, path, args, kwargs = super().deconstruct()
        kwargs['source'] = self.source
        # db_index doit être explicite, y compris à False : Field.deconstruct()
        # l'omet dans ce cas, et le rechargement d'état repasserait alors par le
        # défaut ci-dessus. PostgreSQL verrait « ajouter un index » en plus de
        # « ajouter l'unicité » et créerait deux fois le même index _like.
        kwargs['db_index'] = self.db_index
        return name, path, args, kwargs

    def pre_save(self, model_instance, add):
        value = getattr(model_instance, self.source, None) if self.source else None
        index = crypto.blind_index(value)
        if not index and self.null:
            index = None
        setattr(model_instance, self.attname, index)
        return index


def lookup(queryset, field, value):
    """Filtre un queryset sur un champ chiffré via son blind index.

    ``lookup(Contact.objects, 'cin_number', '12345678')`` remplace
    ``Contact.objects.filter(cin_number='12345678')``, qui ne peut plus marcher.
    """
    return queryset.filter(**{f'{field}_bidx': crypto.blind_index(value)})
