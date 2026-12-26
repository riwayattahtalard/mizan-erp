# backend/apps/companies/secrets.py
"""
Masquage des secrets stockés dans les réglages JSON d'une société.

``Company.email_settings`` / ``payment_settings`` / ``sms_settings`` contiennent
des identifiants : mot de passe SMTP, clé API Konnect/Paymee, URL de passerelle
SMS porteuse d'une clé. Ils ne doivent jamais ressortir de l'API — un secret
lisible par tout salarié de la société n'en est plus un, et le chiffrement en
base n'y changerait rien puisque le serializer déchiffre avant d'envoyer.

Règle appliquée, celle des champs mot de passe :

* en lecture, la valeur renseignée est remplacée par ``MASK`` et accompagnée
  d'un drapeau ``<clé>_set`` qui dit seulement si elle existe ;
* en écriture, recevoir ``MASK`` (ou ne rien recevoir) signifie « ne change
  pas » : la valeur stockée est conservée. Envoyer une chaîne vide efface.

Sans cette seconde moitié, le formulaire société relirait le masque et
l'enregistrerait à la place du vrai secret au premier « Enregistrer ».
"""

# Caractères d'affichage, jamais une valeur légitime.
MASK = '••••••••'

# Blob JSON de Company -> clés à ne jamais renvoyer.
SECRET_KEYS = {
    'email_settings': ('smtp_password',),
    'payment_settings': ('api_key',),
    # L'URL SMS est un gabarit du type https://api.exemple.tn/send?key=XXX&...
    # La clé de la passerelle y est incluse : l'URL entière est un secret.
    'sms_settings': ('url',),
}

def mask_blob(stored, keys):
    """Copie de ``stored`` où chaque clé de ``keys`` est masquée."""
    data = dict(stored) if isinstance(stored, dict) else {}
    for key in keys:
        value = data.get(key)
        data[f'{key}_set'] = bool(value)
        if value:
            data[key] = MASK
    return data


def restore_blob(incoming, stored, keys):
    """Réinjecte les secrets stockés dans le blob reçu du client.

    Une clé absente ou égale au masque garde sa valeur en base ; une chaîne
    vide explicite efface (c'est ainsi qu'on retire une configuration).
    """
    if not isinstance(incoming, dict):
        return incoming
    stored = stored if isinstance(stored, dict) else {}
    data = dict(incoming)
    for key in keys:
        data.pop(f'{key}_set', None)          # drapeau d'affichage, jamais stocké
        value = data.get(key)
        if key not in data or value is None or value == MASK:
            if stored.get(key):
                data[key] = stored[key]
            else:
                data.pop(key, None)
    return data


def mask_settings(payload):
    """Masque tous les blobs secrets présents dans un dict représenté."""
    for field, keys in SECRET_KEYS.items():
        if field in payload:
            payload[field] = mask_blob(payload[field], keys)
    return payload


def restore_settings(incoming, company):
    """Version de ``incoming`` où les secrets masqués reprennent leur valeur."""
    data = dict(incoming)
    for field, keys in SECRET_KEYS.items():
        if field in data:
            data[field] = restore_blob(data[field], getattr(company, field, None), keys)
    return data
