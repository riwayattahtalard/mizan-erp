# backend/apps/accounting/services/import_balance.py
"""
Reprise d'un dossier : import d'une balance d'ouverture.

C'est l'objection qui décide de tout : « je ne vais pas ressaisir quarante
dossiers ». Tant qu'elle tient, aucun argument de prix ne fait bouger un
cabinet.

Le principe est modeste et c'est ce qui le rend sûr : on ne reprend pas
l'historique des écritures, on reprend **les soldes**. Une seule écriture d'à-
nouveaux, datée du premier jour de l'exercice, qui pose le dossier dans l'état
où l'ancien logiciel l'a laissé. L'historique détaillé reste chez l'ancien
éditeur, où il est de toute façon plus fiable que ce qu'une reprise
reconstruirait.

Trois refus qui évitent des dossiers faux :

* **une balance déséquilibrée n'est jamais importée.** Elle donnerait un bilan
  faux dès le premier jour, et l'écart se promènerait ensuite d'exercice en
  exercice sans que personne ne sache d'où il vient ;
* **un compte inconnu n'est pas créé en silence** — il est signalé, et
  l'utilisateur décide de le créer ou de corriger son fichier ;
* **on n'importe pas deux fois.** Une reprise déjà passée bloque, sinon les
  soldes doublent.
"""
import csv
import io
from decimal import Decimal, InvalidOperation

from django.db import transaction

from apps.accounting.models import JournalEntry, JournalEntryLine, LedgerAccount
from apps.accounting.services import posting

ZERO = Decimal('0.000')
TOLERANCE = Decimal('0.010')

# En-têtes acceptés, insensibles à la casse et aux accents. Chaque logiciel
# nomme ses colonnes autrement ; refuser un fichier pour un intitulé serait le
# meilleur moyen de perdre l'utilisateur sur la première étape.
ALIAS = {
    'compte': 'code', 'code': 'code', 'numero': 'code', 'n compte': 'code',
    'comptenum': 'code', 'compte general': 'code',
    'libelle': 'label', 'intitule': 'label', 'nom': 'label', 'comptelib': 'label',
    'debit': 'debit', 'solde debiteur': 'debit', 'soldedebit': 'debit',
    'credit': 'credit', 'solde crediteur': 'credit', 'soldecredit': 'credit',
    'solde': 'balance',
}


class BalanceImportError(Exception):
    """Reprise impossible en l'état."""

    def __init__(self, errors):
        self.errors = errors if isinstance(errors, list) else [errors]
        super().__init__(' ; '.join(self.errors))


def _normaliser(texte):
    import unicodedata

    sans_accent = ''.join(
        c for c in unicodedata.normalize('NFD', str(texte or ''))
        if unicodedata.category(c) != 'Mn')
    return sans_accent.lower().strip().replace('_', ' ').replace('-', ' ')


def _montant(valeur):
    """Décimal tolérant : virgule décimale, espaces, séparateurs de milliers."""
    if valeur in (None, ''):
        return ZERO
    texte = str(valeur).strip().replace(' ', '').replace(' ', '')
    texte = texte.replace(',', '.')
    # Un point de milliers suivi de trois chiffres et d'un autre point : on ne
    # garde que le dernier comme séparateur décimal.
    if texte.count('.') > 1:
        entier, _, decimale = texte.rpartition('.')
        texte = entier.replace('.', '') + '.' + decimale
    try:
        return Decimal(texte)
    except InvalidOperation:
        raise ValueError(f'montant illisible : {valeur!r}')


def parse(contenu):
    """Lit un CSV (ou un XLSX) et rend les lignes normalisées.

    Le XLSX est converti en amont par l'appelant : ce module ne veut connaître
    qu'un format, sinon les cas particuliers se multiplient dans les deux.
    """
    if isinstance(contenu, bytes):
        for encodage in ('utf-8-sig', 'utf-8', 'cp1252', 'latin-1'):
            try:
                contenu = contenu.decode(encodage)
                break
            except UnicodeDecodeError:
                continue
        else:
            raise BalanceImportError("Encodage du fichier non reconnu.")

    # Le séparateur varie : point-virgule en export tunisien, virgule ailleurs.
    echantillon = contenu[:4000]
    try:
        dialecte = csv.Sniffer().sniff(echantillon, delimiters=';,\t|')
    except csv.Error:
        dialecte = csv.excel
        dialecte.delimiter = ';'

    lecteur = csv.DictReader(io.StringIO(contenu), dialect=dialecte)
    if not lecteur.fieldnames:
        raise BalanceImportError("Fichier vide ou illisible.")

    colonnes = {}
    for brut in lecteur.fieldnames:
        cible = ALIAS.get(_normaliser(brut))
        if cible and cible not in colonnes:
            colonnes[cible] = brut

    if 'code' not in colonnes:
        raise BalanceImportError(
            "Colonne du numéro de compte introuvable. Attendu : « Compte », "
            "« Code » ou « CompteNum ».")
    if 'debit' not in colonnes and 'credit' not in colonnes and 'balance' not in colonnes:
        raise BalanceImportError(
            "Aucune colonne de montant. Attendu : « Débit » et « Crédit », "
            "ou une colonne « Solde ».")

    lignes, erreurs = [], []
    for index, brut in enumerate(lecteur, start=2):
        code = str(brut.get(colonnes['code']) or '').strip()
        if not code:
            continue
        try:
            if 'balance' in colonnes and 'debit' not in colonnes:
                solde = _montant(brut.get(colonnes['balance']))
                debit, credit = (solde, ZERO) if solde >= 0 else (ZERO, -solde)
            else:
                debit = _montant(brut.get(colonnes.get('debit')))
                credit = _montant(brut.get(colonnes.get('credit')))
        except ValueError as exc:
            erreurs.append(f'Ligne {index} : {exc}')
            continue

        if not debit and not credit:
            continue
        lignes.append({
            'code': code,
            'label': str(brut.get(colonnes.get('label')) or '').strip(),
            'debit': debit,
            'credit': credit,
        })

    if erreurs:
        raise BalanceImportError(erreurs)
    if not lignes:
        raise BalanceImportError("Aucune ligne exploitable dans le fichier.")
    return lignes


def preview(company, lignes):
    """Ce que l'import ferait, avant de le faire.

    Un import qui s'exécute d'abord et se raconte ensuite est un import qu'on
    n'ose pas relancer.
    """
    codes = {l['code'] for l in lignes}
    connus = set(LedgerAccount.objects
                 .filter(company=company, code__in=codes)
                 .values_list('code', flat=True))

    total_debit = sum((l['debit'] for l in lignes), ZERO)
    total_credit = sum((l['credit'] for l in lignes), ZERO)
    ecart = total_debit - total_credit

    return {
        'lines': len(lignes),
        'total_debit': str(total_debit),
        'total_credit': str(total_credit),
        'difference': str(ecart),
        'balanced': abs(ecart) <= TOLERANCE,
        'unknown_accounts': sorted(codes - connus),
        'known_accounts': len(connus),
    }


@transaction.atomic
def apply(company, lignes, opening_date, user=None, create_missing=True):
    """Écrit l'écriture d'à-nouveaux.

    ``create_missing`` crée les comptes absents du plan comptable. Par défaut
    oui — refuser bloquerait la reprise sur un dossier dont le plan diffère du
    nôtre, ce qui est le cas général — mais les comptes créés sont retournés,
    parce qu'un plan comptable qui grossit à l'insu de son propriétaire finit
    par ne plus rien vouloir dire.
    """
    apercu = preview(company, lignes)
    if not apercu['balanced']:
        raise BalanceImportError(
            f"Balance déséquilibrée de {apercu['difference']} : "
            "l'importer donnerait un bilan faux dès le premier jour.")

    if JournalEntry.objects.filter(
            company=company, date=opening_date, journal='AN').exists():
        raise BalanceImportError(
            "Une reprise a déjà été passée à cette date. La supprimer avant "
            "d'en importer une autre, sinon les soldes doublent.")

    if apercu['unknown_accounts'] and not create_missing:
        raise BalanceImportError(
            "Comptes absents du plan comptable : "
            + ', '.join(apercu['unknown_accounts'][:10]))

    comptes = {a.code: a for a in LedgerAccount.objects.filter(
        company=company, code__in={l['code'] for l in lignes})}
    crees = []
    for ligne in lignes:
        if ligne['code'] not in comptes:
            compte = LedgerAccount.objects.create(
                company=company, code=ligne['code'],
                name=ligne['label'] or f"Compte {ligne['code']}")
            comptes[ligne['code']] = compte
            crees.append(ligne['code'])

    entree = posting.create_entry(
        company, 'AN', opening_date,
        journal_name='À-nouveaux',
        label=f"Reprise de balance au {opening_date.strftime('%d/%m/%Y')}",
        reference='REPRISE', is_posted=True)

    JournalEntryLine.objects.bulk_create([
        JournalEntryLine(
            entry=entree, account=comptes[ligne['code']],
            label=ligne['label'] or 'À-nouveau',
            debit=ligne['debit'], credit=ligne['credit'])
        for ligne in lignes
    ])

    return {
        'entry_id': entree.pk,
        'lines': len(lignes),
        'created_accounts': crees,
        'total_debit': apercu['total_debit'],
        'total_credit': apercu['total_credit'],
    }
